# HiDock Captions

A local browser app for live English captions with a Russian translation under each sentence. Use a HiDock H1E over USB or the Mac’s default microphone.

## Run on Apple Silicon

You need an Apple Silicon Mac with macOS 14 or later, [uv](https://docs.astral.sh/uv/getting-started/installation/), and Chrome or Edge for WebUSB. An M3 Pro meets the hardware requirement. The project uses arm64 wheels and Apple's MLX framework. It runs from Terminal without installing a macOS app bundle.

From the checkout, run the setup once. This needs internet access and roughly 4 GB of disk space for public model weights, plus space for the Python environment.

```sh
uv sync --locked --python 3.12
uv run --locked server.py --download-models
```

Then start the server:

```sh
uv run --locked server.py
```

Open [localhost:7310](http://localhost:7310). The server listens only on the loopback interface. After setup, the browser, server and local models can run offline. No HiNotes account, credits or API key are required. The app keeps the transcript in the tab and does not save audio. Use **Copy text** to retain a transcript. Press Ctrl+C in Terminal to stop the server.

## Start a session

1. Connect the H1E by USB and close HiNotes or other apps that use its Jensen interface.
2. Choose **HiDock H1E · USB**, click **Start captions**, and select the dock in Chrome's USB dialog. Use a separate Chrome window to keep the captions visible during a call.
3. Speak a sentence and play a spoken sentence from the meeting or Mac. Check that both appear in the feed with their own Russian translation.
4. Use **Stop captions** before closing the tab so the dock can acknowledge stop and the server can finish the last phrase.

The USB transport follows the community-documented H1E live protocol, including the 6.3.0 stock firmware branch. This app mixes the two live PCM channels. It does not identify individual speakers. The sources available through the dock depend on its audio routing and operating mode. The default microphone option captures only the selected macOS input.

The recognizer streams while you speak. Sentence punctuation, a pause, or the end of the session finalizes the current segment. Each finalized original is translated independently and the result goes back to that sentence's row.

If the model download is incomplete, run the download command again. If USB access is busy, close the other HiDock tab or app and retry. If a previous client closed without stopping the dock and it stops answering, reconnect its USB cable. **View sample** previews the layout even when there is no audio device or model download.

## Development checks

The USB path was exercised in Chrome on an Apple Silicon Mac with a physical H1E on firmware 6.3.0. A separate offline test streamed a three-sentence audio fixture and verified that each recognized sentence received its own Russian translation. Performance and USB permissions on an M3 Pro have not been measured here.

Run the sentence and USB framing tests with:

```sh
uv run --locked python -m unittest discover -s tests
node --test tests/hidock.test.mjs  # Node.js 22 or later
```

## Implementation

- [HiDock Next 2.0 protocol notes](https://github.com/sgeraldes/hidock-next-2/blob/main/docs/devices/protocol.md#realtime) for USB version gates and audio framing.
- [Voxtral Realtime](https://huggingface.co/mlx-community/Voxtral-Mini-4B-Realtime-2602-4bit) for on-device speech recognition.
- [HY-MT 1.5](https://huggingface.co/mlx-community/HY-MT1.5-1.8B-4bit) for on-device English-to-Russian translation.
