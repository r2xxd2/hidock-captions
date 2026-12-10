"""Loopback server for live English captions and Apple Translation."""

import argparse
import asyncio
import json
import logging
import platform
import subprocess
import tempfile
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.responses import FileResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
ENGINE_SOURCE = ROOT / "apple_speech.swift"
ENGINE = ROOT / ".build" / "apple-speech"
LOG = logging.getLogger("hidock-captions")
ALLOWED_HOSTS = ("127.0.0.1", "localhost")
MAX_AUDIO_BYTES = 16_000  # 500 ms of mono PCM16LE


class SessionError(Exception):
    pass


def build_engine():
    macos = platform.mac_ver()[0]
    if platform.machine() != "arm64" or not macos or int(macos.split(".")[0]) < 26:
        raise SystemExit("HiDock Captions requires Apple Silicon and macOS 26 or later.")
    if ENGINE.is_file() and ENGINE.stat().st_mtime_ns >= ENGINE_SOURCE.stat().st_mtime_ns:
        return

    ENGINE.parent.mkdir(exist_ok=True)
    print("Building the Apple Speech helper…", flush=True)
    with tempfile.TemporaryDirectory(dir=ENGINE.parent) as work:
        executable = Path(work) / ENGINE.name
        try:
            subprocess.run(
                [
                    "xcrun", "--sdk", "macosx", "swiftc", "-swift-version", "6",
                    "-target", "arm64-apple-macosx26.0", "-O",
                    "-module-cache-path", str(ENGINE.parent / "module-cache"),
                    str(ENGINE_SOURCE), "-o", str(executable),
                ],
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            raise SystemExit("Could not build Apple Speech. Install up-to-date Xcode Command Line Tools (xcode-select --install).") from error
        executable.replace(ENGINE)


@asynccontextmanager
async def lifespan(app):
    app.state.session = asyncio.Lock()
    yield


async def index(request):
    return FileResponse(STATIC / "index.html")


async def captions(socket: WebSocket):
    if socket.headers.get("origin") not in {
        f"http://{host}:{socket.app.state.port}" for host in ALLOWED_HOSTS
    }:
        await socket.close(code=1008)
        return

    await socket.accept()
    lock = socket.app.state.session
    if lock.locked():
        await socket.send_json({"type": "error", "message": "A live session is already open in another tab."})
        await socket.close()
        return

    async with lock:
        await run_session(socket)


async def receive_audio(socket, stdin):
    while True:
        packet = await socket.receive()
        if packet["type"] == "websocket.disconnect":
            return False
        if packet.get("text") == "stop":
            stdin.close()
            return True

        pcm = packet.get("bytes")
        if not pcm or len(pcm) > MAX_AUDIO_BYTES or len(pcm) % 2:
            raise SessionError("Invalid audio. Expected 16 kHz mono PCM.")
        try:
            stdin.write(pcm)
            await stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            # The helper reports processing errors on stdout.
            return True


async def forward_events(socket, stdout):
    while line := await stdout.readline():
        event = json.loads(line)
        if event["type"] == "error":
            raise SessionError(event["message"])
        if event["type"] == "done":
            return
        await socket.send_json(event)
    raise SessionError("Apple Speech stopped unexpectedly. See the server output in Terminal.")


async def run_session(socket):
    process = None
    tasks = []
    try:
        await socket.send_json({"type": "loading", "message": "Starting Apple Speech"})
        process = await asyncio.create_subprocess_exec(
            ENGINE, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        )
        receiver = asyncio.create_task(receive_audio(socket, process.stdin))
        sender = asyncio.create_task(forward_events(socket, process.stdout))
        tasks = [receiver, sender]
        finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if receiver in finished and not receiver.result():
            return
        await asyncio.wait_for(sender, timeout=20)
        await asyncio.wait_for(process.wait(), timeout=3)
        await socket.send_json({"type": "done"})
        await socket.close()
    except (OSError, WebSocketDisconnect):
        pass
    except Exception as error:
        LOG.exception("Live session failed")
        message = str(error) if isinstance(error, SessionError) else "Apple speech processing failed. See the server output in Terminal."
        with suppress(OSError, WebSocketDisconnect):
            await socket.send_json({"type": "error", "message": message})
            await socket.close(code=1011)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if process is not None:
            process.stdin.close()
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()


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
    parser.add_argument("--prepare", "--download-models", action="store_true",
                        help="Check Apple language assets and install the English speech asset if needed.")
    args = parser.parse_args()
    build_engine()
    if args.prepare:
        with subprocess.Popen([ENGINE, "--prepare"], stdout=subprocess.PIPE, text=True) as process:
            for line in process.stdout:
                event = json.loads(line)
                if event["type"] == "ready":
                    print("Apple Speech is ready.")
                if event.get("message"):
                    print(event["message"], flush=True)
            raise SystemExit(process.wait())

    app.state.port = args.port
    uvicorn.run(
        app, host="127.0.0.1", port=args.port,
        ws_max_size=MAX_AUDIO_BYTES, ws_max_queue=64, access_log=False,
    )


if __name__ == "__main__":
    main()
