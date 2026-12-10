# HiDock Captions

A local browser app for live English captions with a Russian translation under each sentence. Use a HiDock H1E over USB or the Mac’s default microphone.

## Run on Apple Silicon

Use macOS 26 or later, up-to-date Xcode Command Line Tools, [uv](https://docs.astral.sh/uv/getting-started/installation/), and Chrome or Edge for WebUSB. An M3 Pro running macOS 26 meets the hardware and OS requirements. If the Command Line Tools are missing, install them with `xcode-select --install`.

From the checkout, run:

```sh
uv run --locked --python 3.12 server.py
```

Open [localhost:7310](http://localhost:7310). The server builds the Swift helper on first launch and listens on the loopback interface. Press Ctrl+C in Terminal to stop it.

On the first live session, macOS downloads the English speech asset if needed. To prepare it before a call, run `uv run --locked --python 3.12 server.py --prepare`.

For translation, download **English** and **Russian** under **System Settings → General → Language & Region → Translation Languages** if they are missing. Restart the caption session after the download. English captions work while the translation languages are unavailable. [Apple’s instructions for language downloads](https://support.apple.com/guide/mac-help/mchldd8b3c15/mac).

Once those system assets are installed, recognition and translation run on the Mac and can work offline. No HiNotes account, API key, or separately distributed model weights are required. The app keeps the transcript in the tab and does not save audio. Use **Copy text** to retain a transcript.

## Start a session

1. Connect the H1E by USB and close HiNotes or other apps that use its Jensen interface.
2. In **Settings**, choose **HiDock H1E · USB**. Click **Start** and select the dock in Chrome's USB dialog. Use a separate Chrome window to keep the captions visible during a call.
3. The English draft updates while you speak. Each finalized sentence gets its own Russian translation.
4. Click **Stop** before closing the tab so the dock can acknowledge stop and the server can finish the last phrase.

The USB transport follows the community-documented H1E live protocol, including the 6.3.0 stock firmware branch. The app mixes the two live PCM channels. The sources available through the dock depend on its audio routing and operating mode. The default microphone option captures only the selected macOS input.

If USB access is busy, close the other HiDock tab or app and retry. If a previous client closed without stopping the dock and it stops answering, reconnect its USB cable. **View sample** previews the layout without an audio device.

## Development checks

Run the USB framing tests with:

```sh
node --test tests/hidock.test.mjs  # Node.js 22 or later
```

The USB transport was exercised in Chrome with a physical H1E on firmware 6.3.0. For a recognition and translation smoke test, stream English audio through **Default microphone**, then click **Stop** and check that the final English sentence and its Russian translation appear.

## Implementation

- [HiDock Next 2.0 protocol notes](https://github.com/sgeraldes/hidock-next-2/blob/main/docs/devices/protocol.md#realtime) for USB version gates and audio framing.
- [Apple SpeechAnalyzer and SpeechTranscriber](https://developer.apple.com/videos/play/wwdc2025/277/) for English speech recognition.
- [Apple TranslationSession](https://developer.apple.com/documentation/translation/translationsession) for English-to-Russian translation.
