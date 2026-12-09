"""Loopback-only server for live audio and bilingual captions."""

import argparse
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from engine import LiveSpeech, Models, SPEECH_MODEL, TRANSLATION_MODEL, model_path

STATIC = Path(__file__).resolve().parent / "static"
LOG = logging.getLogger("hidock-captions")
ALLOWED_HOSTS = ("127.0.0.1", "localhost")
MAX_AUDIO_BYTES = 16_000  # 500 ms of mono PCM16LE


@asynccontextmanager
async def lifespan(app):
    app.state.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mlx")
    app.state.models = None
    app.state.session = asyncio.Lock()
    try:
        yield
    finally:
        app.state.worker.shutdown(wait=True, cancel_futures=True)


async def index(request: Request):
    return FileResponse(STATIC / "index.html")


async def captions(socket: WebSocket):
    if socket.headers.get("origin") not in {
        f"http://{host}:{socket.app.state.port}" for host in ALLOWED_HOSTS
    }:
        await socket.close(code=1008)
        return

    await socket.accept()
    state = socket.app.state
    if state.session.locked():
        await socket.send_json({"type": "error", "message": "A live session is already open in another tab."})
        await socket.close()
        return

    async with state.session:
        await run_session(socket)


async def run_session(socket: WebSocket):
    state = socket.app.state
    loop = asyncio.get_running_loop()
    translations = asyncio.Queue(maxsize=24)
    worker = state.worker
    speech = None
    translation_task = None
    next_id = 1

    async def translate_pending():
        while (item := await translations.get()) is not None:
            caption_id, original = item
            try:
                translated = await loop.run_in_executor(worker, state.models.translate, original)
                if not translated:
                    raise ValueError("The translation was empty")
                await socket.send_json({"type": "translation", "id": caption_id, "text": translated})
            except (OSError, WebSocketDisconnect):
                raise
            except Exception:
                LOG.exception("Translation failed")
                await socket.send_json({"type": "translation_error", "id": caption_id})

    async def publish(sentences):
        nonlocal next_id
        for original in sentences:
            await socket.send_json({"type": "original", "id": next_id, "text": original})
            translations.put_nowait((next_id, original))
            next_id += 1

    try:
        await socket.send_json({"type": "loading" if state.models is None else "ready"})
        if state.models is None:
            state.models = await loop.run_in_executor(worker, Models)
            await socket.send_json({"type": "ready"})

        speech = LiveSpeech(state.models)
        translation_task = asyncio.create_task(translate_pending())
        while True:
            packet = await socket.receive()
            if packet["type"] == "websocket.disconnect":
                break
            if packet.get("text") == "stop":
                await publish(await loop.run_in_executor(worker, speech.finish))
                await translations.put(None)
                await translation_task
                await socket.send_json({"type": "done"})
                await socket.close()
                break

            pcm = packet.get("bytes")
            if not pcm or len(pcm) > MAX_AUDIO_BYTES or len(pcm) % 2:
                await socket.send_json({"type": "error", "message": "Invalid audio. Expected 16 kHz mono PCM."})
                await socket.close(code=1003)
                break
            await publish(await loop.run_in_executor(worker, speech.accept, pcm))
    except (OSError, WebSocketDisconnect):
        pass
    except Exception as error:
        from huggingface_hub.errors import LocalEntryNotFoundError

        LOG.exception("Live session failed")
        if isinstance(error, LocalEntryNotFoundError):
            message = "Download the models first with uv run --locked server.py --download-models."
        elif isinstance(error, asyncio.QueueFull):
            message = "Translation fell behind the audio. Try closing GPU-intensive applications."
        else:
            message = "Local processing failed. See the server output in Terminal."
        with suppress(OSError, WebSocketDisconnect):
            await socket.send_json({"type": "error", "message": message})
            await socket.close(code=1011)
    finally:
        if translation_task is not None and not translation_task.done():
            translation_task.cancel()
            with suppress(asyncio.CancelledError):
                await translation_task
        if speech is not None:
            # Dispose of the active stream on the same thread that owns MLX.
            await loop.run_in_executor(worker, setattr, speech, "stream", None)


app = Starlette(
    routes=[
        Route("/", index),
        WebSocketRoute("/live", captions),
        Mount("/static", StaticFiles(directory=STATIC)),
    ],
    lifespan=lifespan,
)
app.state.port = 7310


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=7310)
    parser.add_argument("--download-models", action="store_true")
    args = parser.parse_args()
    if args.download_models:
        for model in (SPEECH_MODEL, TRANSLATION_MODEL):
            print(f"Downloading {model}", flush=True)
            print(model_path(model, download=True))
        return

    app.state.port = args.port
    uvicorn.run(
        app, host="127.0.0.1", port=args.port,
        ws_max_size=MAX_AUDIO_BYTES, ws_max_queue=64, access_log=False,
    )


if __name__ == "__main__":
    main()
