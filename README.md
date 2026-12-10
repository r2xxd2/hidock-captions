# HiDock Captions

A local browser app for live English captions with a Russian translation under each sentence. Use a HiDock H1E over USB or the Mac’s default microphone.

## Run on Apple Silicon

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) and Chrome or Edge for WebUSB. The Apple provider requires macOS 26 or later and up-to-date Xcode Command Line Tools. If the Command Line Tools are missing, install them with `xcode-select --install`. Soniox needs internet access and a project API key.

From the checkout, run:

```sh
uv run --locked --python 3.12 server.py
```

Open [localhost:7310](http://localhost:7310). The server listens on the loopback interface. It builds the Swift helper the first time you start an Apple session. Press Ctrl+C in Terminal to stop it.

## Choose an AI model

HiDock Captions supports two providers for English speech and Russian translation. Choose **Apple · on this Mac** or **Soniox v6 · cloud** under **Settings → AI model** before you click **Start**.

### Apple

On the first Apple session, macOS downloads the English speech asset if needed. To prepare it before a call, run `uv run --locked --python 3.12 server.py --prepare`.

For translation, download **English** and **Russian** under **System Settings → General → Language & Region → Translation Languages** if they are missing. Restart the caption session after the download. English captions work while the translation languages are unavailable. [Apple’s instructions for language downloads](https://support.apple.com/guide/mac-help/mchldd8b3c15/mac).

Once those system assets are installed, recognition and translation run on the Mac and can work offline. No HiNotes account, API key, or separately distributed model weights are required. The app keeps the transcript in the tab. Use **Copy text** to copy the bilingual transcript.

### Soniox

1. Create a project API key in the [Soniox Console](https://console.soniox.com/).
2. Select **Soniox v6 · cloud** in Settings, paste the key into **Soniox API key**, and click **Save key**.
3. Click **Start**. The local server streams audio to Soniox for transcription and Russian translation. Soniox may bill the project for the stream.

The key is saved in macOS Keychain and is reused after a server restart. Use the trash button beside the masked key in Settings to delete it. Soniox supplies translation in speech segments, so a row can cover more than one sentence.

## Start a session

1. Connect the H1E by USB and close HiNotes or other apps that use its Jensen interface.
2. In **Settings**, choose **HiDock H1E · USB**. Click **Start**. If Chrome opens the USB dialog, select the dock. A single connected dock with existing permission is reused automatically. Use a separate Chrome window to keep the captions visible during a call.
3. New captions appear at the bottom, with the Russian translation under the English text. The English draft updates while you speak.
4. Click **Stop** before closing the tab so the dock can acknowledge stop and the server can finish the last phrase.

The USB transport follows the community-documented H1E live protocol, including the 6.3.0 stock firmware branch. The app mixes the two live PCM channels. The sources available through the dock depend on its audio routing and operating mode. The default microphone option captures only the selected macOS input.

If USB access is busy, close the other HiDock tab or app and retry. If a previous client closed without stopping the dock and it stops answering, reconnect its USB cable. **View sample** previews the layout without an audio device.

## Save a session

1. Click **Save** in the header. Enter an optional prefix.
2. Click **Choose folder** to pick a destination in Chrome or Edge. The browser remembers the selected folder for this site. Use **Edit** to change it.
3. Click **Save TXT + MP3**. The app creates a folder such as `Team sync_2026-12-09_14-05-32` with `Team sync_2026-12-09.txt` and `Team sync_2026-12-09.mp3`.

Save after **Stop** to include the full session and its final translations. Saving during the session exports the audio and text available at that point. The server keeps a temporary recording for the latest session and clears it on server shutdown or when a new session starts.

## Development checks

Run the Soniox caption, MP3 export, and USB tests:

```sh
uv run --locked --python 3.12 python -m unittest discover -s tests
node --test tests/hidock.test.mjs  # Node.js 22 or later
```

The USB transport was exercised in Chrome with a physical H1E on firmware 6.3.0. For a recognition and translation smoke test, stream English audio through **Default microphone**, then click **Stop** and check that the final English sentence and its Russian translation appear.

## Implementation

- [HiDock Next 2.0 protocol notes](https://github.com/sgeraldes/hidock-next-2/blob/main/docs/devices/protocol.md#realtime) for USB version gates and audio framing.
- [Apple SpeechAnalyzer and SpeechTranscriber](https://developer.apple.com/videos/play/wwdc2025/277/) for English speech recognition.
- [Apple TranslationSession](https://developer.apple.com/documentation/translation/translationsession) for English-to-Russian translation.
- [Soniox WebSocket API](https://docs.soniox.com/api-reference/stt/websocket-api) for cloud speech recognition and Russian translation.
