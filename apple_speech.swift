import AVFoundation
import CoreMedia
import Foundation
import NaturalLanguage
import Speech
import Translation

private let english = Locale.Language(identifier: "en-US")
private let russian = Locale.Language(identifier: "ru")

private struct CaptionError: LocalizedError {
    let message: String
    var errorDescription: String? { message }

    init(_ message: String) {
        self.message = message
    }
}

private struct Event: Encodable {
    let type: String
    var id: Int? = nil
    var text: String? = nil
    var message: String? = nil
    var translationAvailable: Bool? = nil
}

private actor Events {
    func send(_ event: Event) throws {
        var line = try JSONEncoder().encode(event)
        line.append(0x0A)
        try FileHandle.standardOutput.write(contentsOf: line)
    }
}

private func makeTranscriber(events: Events) async throws -> SpeechTranscriber {
    guard SpeechTranscriber.isAvailable,
          let locale = await SpeechTranscriber.supportedLocale(equivalentTo: Locale(identifier: "en-US")) else {
        throw CaptionError("Apple Speech is unavailable on this Mac.")
    }
    let transcriber = SpeechTranscriber(locale: locale, preset: .progressiveTranscription)
    if let request = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
        try await events.send(Event(type: "loading", message: "Downloading Apple English speech"))
        do {
            try await request.downloadAndInstall()
        } catch {
            throw CaptionError("Could not download the Apple English speech model. Check your internet connection and retry. \(error.localizedDescription)")
        }
    }
    guard await AssetInventory.status(forModules: [transcriber]) == .installed else {
        throw CaptionError("The Apple English speech model is still unavailable. Retry after the download completes.")
    }
    return transcriber
}

private func audioInputs(firstChunk: Data, format: AVAudioFormat) -> AsyncThrowingStream<AnalyzerInput, Error> {
    let (stream, input) = AsyncThrowingStream<AnalyzerInput, Error>.makeStream(
        bufferingPolicy: .bufferingOldest(128)
    )
    DispatchQueue.global(qos: .userInitiated).async {
        let pcm = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000, channels: 1, interleaved: true)!
        let converter = pcm == format ? nil : AVAudioConverter(from: pcm, to: format)
        do {
            if pcm != format && converter == nil {
                throw CaptionError("Could not convert incoming PCM for Apple Speech.")
            }
            var remainder = Data()
            var initial: Data? = firstChunk
            while true {
                let chunk = initial ?? FileHandle.standardInput.availableData
                initial = nil
                if chunk.isEmpty { break }
                remainder.append(chunk)
                let length = remainder.count & ~1
                if length == 0 { continue }
                let frames = AVAudioFrameCount(length / 2)
                guard let buffer = AVAudioPCMBuffer(pcmFormat: pcm, frameCapacity: frames),
                      let samples = buffer.int16ChannelData?[0] else {
                    throw CaptionError("Could not allocate a PCM buffer.")
                }
                buffer.frameLength = frames
                _ = remainder.copyBytes(to: UnsafeMutableBufferPointer(start: samples, count: Int(frames)))
                remainder.removeFirst(length)

                let ready: AVAudioPCMBuffer
                if let converter {
                    let capacity = AVAudioFrameCount(ceil(Double(frames) * format.sampleRate / pcm.sampleRate)) + 16
                    guard let output = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else {
                        throw CaptionError("Could not allocate a converted audio buffer.")
                    }
                    var consumed = false
                    var error: NSError?
                    let status = converter.convert(to: output, error: &error) { _, inputStatus in
                        if consumed {
                            inputStatus.pointee = .noDataNow
                            return nil
                        }
                        consumed = true
                        inputStatus.pointee = .haveData
                        return buffer
                    }
                    if status == .error {
                        throw CaptionError(error?.localizedDescription ?? "Audio conversion failed.")
                    }
                    ready = output
                } else {
                    ready = buffer
                }
                if ready.frameLength == 0 { continue }
                switch input.yield(AnalyzerInput(buffer: ready)) {
                case .enqueued:
                    break
                case .dropped:
                    throw CaptionError("Apple Speech fell behind the audio stream.")
                case .terminated:
                    return
                @unknown default:
                    return
                }
            }
            if !remainder.isEmpty {
                throw CaptionError("The PCM stream ended in the middle of a sample.")
            }
            input.finish()
        } catch {
            input.finish(throwing: error)
        }
    }
    return stream
}

private struct TranslationRequest: Sendable {
    let id: Int
    let text: String
}

private func translate(
    _ requests: AsyncStream<TranslationRequest>, events: Events
) async throws {
    let session = TranslationSession(installedSource: english, target: russian)
    for await request in requests {
        let translated: String
        do {
            translated = try await session.translate(request.text).targetText
                .trimmingCharacters(in: .whitespacesAndNewlines)
        } catch {
            let message = "Apple Translation: \(error.localizedDescription)\n"
            try FileHandle.standardError.write(contentsOf: Data(message.utf8))
            try await events.send(Event(type: "translation_error", id: request.id))
            continue
        }
        try await events.send(translated.isEmpty
            ? Event(type: "translation_error", id: request.id)
            : Event(type: "translation", id: request.id, text: translated))
    }
}

private func publish(
    _ transcriber: SpeechTranscriber,
    translations: AsyncStream<TranslationRequest>.Continuation?,
    events: Events
) async throws {
    defer { translations?.finish() }
    let tokenizer = NLTokenizer(unit: .sentence)
    tokenizer.setLanguage(.english)
    var drafts: [(range: CMTimeRange, text: String)] = []
    var draftText = ""
    var id = 0
    for try await result in transcriber.results {
        let text = String(result.text.characters).trimmingCharacters(in: .whitespacesAndNewlines)
        drafts.removeAll {
            CMTimeRangeGetIntersection($0.range, otherRange: result.range).duration > .zero
                || $0.range.start == result.range.start
        }
        if result.isFinal {
            tokenizer.string = text
            for range in tokenizer.tokens(for: text.startIndex..<text.endIndex) {
                let sentence = text[range].trimmingCharacters(in: .whitespacesAndNewlines)
                if sentence.isEmpty { continue }
                id += 1
                try await events.send(Event(type: "original", id: id, text: sentence))
                if case .dropped? = translations?.yield(TranslationRequest(id: id, text: sentence)) {
                    try await events.send(Event(type: "translation_error", id: id))
                }
            }
        } else if !text.isEmpty {
            drafts.append((result.range, text))
            drafts.sort { $0.range.start < $1.range.start }
        }
        let updated = drafts.map(\.text).joined(separator: " ")
        if draftText != updated {
            draftText = updated
            try await events.send(Event(type: "partial", text: updated))
        }
    }
}

private func run(events: Events) async throws {
    let transcriber = try await makeTranscriber(events: events)
    let translationStatus = await LanguageAvailability().status(from: english, to: russian)
    let canTranslate = translationStatus == .installed
    let translationMessage: String?
    switch translationStatus {
    case .installed:
        translationMessage = nil
    case .supported:
        let displayLocale = Locale(identifier: "en")
        let languages = [english, russian].compactMap { $0.languageCode?.identifier }
            .map { displayLocale.localizedString(forLanguageCode: $0) ?? $0 }.joined(separator: " and ")
        translationMessage = "To finish setting up Apple notes, download \(languages) in macOS System Settings → General → Language & Region → Translation Languages, then restart the session."
    default:
        translationMessage = "Some Apple language features are unavailable on this Mac."
    }

    let naturalFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000, channels: 1, interleaved: true)
    guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber], considering: naturalFormat) else {
        throw CaptionError("Could not find a compatible format for Apple Speech.")
    }
    let analyzer = SpeechAnalyzer(modules: [transcriber])
    try await analyzer.prepareToAnalyze(in: format)
    try await events.send(Event(type: "ready", message: translationMessage, translationAvailable: canTranslate))
    if CommandLine.arguments.dropFirst().first == "--prepare" { return }

    let firstChunk = await withCheckedContinuation { continuation in
        DispatchQueue.global(qos: .userInitiated).async {
            continuation.resume(returning: FileHandle.standardInput.availableData)
        }
    }
    if firstChunk.isEmpty {
        try await events.send(Event(type: "done"))
        return
    }
    let (requests, continuation) = AsyncStream<TranslationRequest>.makeStream(
        bufferingPolicy: .bufferingOldest(128)
    )
    try await withThrowingDiscardingTaskGroup { group in
        group.addTask {
            try await publish(transcriber, translations: canTranslate ? continuation : nil, events: events)
        }
        if canTranslate {
            group.addTask { try await translate(requests, events: events) }
        }
        group.addTask {
            do {
                if let end = try await analyzer.analyzeSequence(audioInputs(firstChunk: firstChunk, format: format)) {
                    try await analyzer.finalizeAndFinish(through: end)
                } else {
                    await analyzer.cancelAndFinishNow()
                }
            } catch {
                await analyzer.cancelAndFinishNow()
                throw error
            }
        }
    }
    try await events.send(Event(type: "done"))
}

private let events = Events()
do {
    try await run(events: events)
} catch {
    try? await events.send(Event(type: "error", message: error.localizedDescription))
    exit(1)
}
