# HiDock Notes

Take live voice notes in your browser on a Mac. Capture a session with a HiDock H1E or the Mac’s microphone, then save your text notes and MP3 audio together.

## Run on Apple Silicon

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) and Chrome or Edge to connect to the dock and choose a save folder. The Apple mode requires macOS 26 or later and current Xcode Command Line Tools. Install the tools with `xcode-select --install` if needed.

From the checkout, run:

```sh
uv run --locked --python 3.12 server.py
```

Open [127.0.0.1:7310](http://127.0.0.1:7310). Press Ctrl+C in Terminal to stop the server.

## Capture notes

1. In **Settings**, choose **HiDock H1E · USB** or **Default microphone**. If Chrome opens a USB dialog on **Start**, select the dock.
2. Choose **Apple · on this Mac** or **Soniox v6 · cloud** under **AI model**.
3. Click **Start**. New notes appear at the bottom as you speak. Click **Stop** when you’re done, or use **Copy text** to copy the notes directly.

### Apple · on this Mac

The first Apple session builds the Swift helper and downloads any required Apple speech assets. You can prepare them ahead of time with:

```sh
uv run --locked --python 3.12 server.py --prepare
```

Once the system assets are installed, you can capture notes offline.

### Soniox v6 · cloud

Create a project API key in the [Soniox Console](https://console.soniox.com/). Paste it into **Settings → Soniox API key** and click **Save key**. The key stays in macOS Keychain across server restarts. Use the trash button beside the masked key to remove it.

In this mode, the local server sends session audio to Soniox over the internet. Usage may be billed to your Soniox project.

## Save notes and audio

1. Click **Save** in the header and enter an optional file prefix.
2. Click **Choose folder**. The browser remembers the selected folder for this site. Use **Edit** to change it.
3. Click **Save TXT + MP3**. A folder such as `Team sync_2026-12-09_14-05-32` contains `Team sync_2026-12-09.txt` and `Team sync_2026-12-09.mp3`.

Save after **Stop** to include the full session. Saving during a session writes a snapshot. The server holds the latest audio temporarily, until a new session begins or the server stops.

## HiDock H1E

Connect the dock over USB and close HiNotes or other apps using the dock. Chrome can reuse permission for a connected dock. If the dock stops answering after a tab closes, reconnect the USB cable. **View sample** previews the notes layout without audio hardware.

The USB path has been exercised on H1E firmware 6.3.0. The app combines the two live PCM channels into one audio track. The channels available to the app depend on the dock’s audio routing and mode.

## Development checks

```sh
uv run --locked --python 3.12 python -m unittest discover -s tests
node --test tests/hidock.test.mjs  # Node.js 22 or later
```

For a quick check, start a session using **Default microphone**, speak a few lines, then stop and save. Check the TXT and MP3 in the selected folder.

- [HiDock Next 2.0 protocol notes](https://github.com/sgeraldes/hidock-next-2/blob/main/docs/devices/protocol.md#realtime)
- [Apple SpeechAnalyzer](https://developer.apple.com/videos/play/wwdc2025/277/)
- [Soniox WebSocket API](https://docs.soniox.com/api-reference/stt/websocket-api)
