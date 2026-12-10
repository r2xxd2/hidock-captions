"""Loopback server for live English captions and Russian translation."""

import argparse
import asyncio
import json
import logging
import platform
import re
import subprocess
import tempfile
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

import soniox
from recording import Recording
from soniox_keychain import KeychainError, SonioxKeychain

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
ENGINE_SOURCE = ROOT / "apple_speech.swift"
ENGINE = ROOT / ".build" / "apple-speech"
LOG = logging.getLogger("hidock-captions")
ALLOWED_HOSTS = ("127.0.0.1", "localhost")
MAX_AUDIO_BYTES = 16_000  # 500 ms of mono PCM16LE
SONIOX_KEYCHAIN = SonioxKeychain()


class SessionError(Exception):
    pass


class RevalidatedStaticFiles(StaticFiles):
    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers["Cache-Control"] = "no-cache"
        return response


def build_engine():
    macos = platform.mac_ver()[0]
    if platform.machine() != "arm64" or not macos or int(macos.split(".")[0]) < 26:
        raise SessionError("Apple Speech requires Apple Silicon and macOS 26 or later. You can select Soniox in Settings.")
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
            raise SessionError("Could not build Apple Speech. Install up-to-date Xcode Command Line Tools (xcode-select --install).") from error
        executable.replace(ENGINE)


@asynccontextmanager
async def lifespan(app):
    app.state.session = asyncio.Lock()
    app.state.recording = None
    try:
        yield
    finally:
        if app.state.recording is not None:
            app.state.recording.close()


async def index(request):
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


def is_local_origin(connection):
    return connection.headers.get("origin") in {
        f"http://{host}:{connection.app.state.port}" for host in ALLOWED_HOSTS
    }


async def soniox_key(request: Request):
    def reply(body, status_code=200):
        return JSONResponse(body, status_code=status_code, headers={"Cache-Control": "no-store"})

    state = request.app.state
    if request.headers.get("host") not in {f"{host}:{state.port}" for host in ALLOWED_HOSTS}:
        return reply({"message": "Use the local HiDock Captions page."}, 403)
    if request.method in ("PUT", "DELETE") and not is_local_origin(request):
        return reply({"message": "Use the local HiDock Captions page."}, 403)
    if request.method == "PUT":
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 512:
                return reply({"message": "Enter a valid Soniox API key."}, 400)
            body.extend(chunk)
        key = bytes(body).strip().decode("ascii", errors="replace")
        if not re.fullmatch(r"[!-~]+", key):
            return reply({"message": "Enter a valid Soniox API key."}, 400)
    try:
        if request.method == "PUT":
            await asyncio.to_thread(SONIOX_KEYCHAIN.save, key)
            configured = True
        elif request.method == "DELETE":
            await asyncio.to_thread(SONIOX_KEYCHAIN.delete)
            configured = False
        else:
            configured = await asyncio.to_thread(SONIOX_KEYCHAIN.exists)
    except KeychainError as error:
        return reply({"message": str(error)}, 503)
    return reply({"configured": configured})


async def recording_mp3(request: Request):
    state = request.app.state
    if not is_local_origin(request) or request.headers.get("host") not in {
        f"{host}:{state.port}" for host in ALLOWED_HOSTS
    }:
        return JSONResponse({"message": "Use the local HiDock Captions page."}, status_code=403)
    recording = state.recording
    if recording is None or recording.id != request.path_params["recording_id"]:
        return JSONResponse({"message": "This audio session is no longer available."}, status_code=404)
    if not recording.size:
        return JSONResponse({"message": "The session has no audio yet."}, status_code=409)
    return recording.mp3_response()


async def captions(socket: WebSocket):
    if not is_local_origin(socket):
        await socket.close(code=1008)
        return

    await socket.accept()
    state = socket.app.state
    if state.session.locked():
        await socket.send_json({"type": "error", "message": "A live session is already open in another tab."})
        await socket.close()
        return

    async with state.session:
        try:
            provider = socket.query_params.get("provider", "apple")
            if provider == "apple":
                finished = await run_apple(socket)
            elif provider == "soniox":
                api_key = await asyncio.to_thread(SONIOX_KEYCHAIN.read)
                if not api_key:
                    raise SessionError("Save your Soniox API key in Settings first.")
                finished = await run_soniox(socket, api_key)
            else:
                raise SessionError("Choose Apple or Soniox in Settings.")
            if finished:
                await socket.send_json({"type": "done"})
                await socket.close()
        except (OSError, WebSocketDisconnect):
            pass
        except Exception as error:
            if isinstance(error, (SessionError, soniox.SonioxError, KeychainError)):
                message = str(error)
                LOG.warning("%s", message)
            else:
                # Don't log credentials or raw provider responses, even on a parsing failure.
                LOG.error("Live session failed (%s)", type(error).__name__)
                message = "Caption processing failed. See the server output in Terminal."
            with suppress(OSError, WebSocketDisconnect):
                await socket.send_json({"type": "error", "message": message})
                await socket.close(code=1011)


async def receive_audio(socket, write, finish, recording):
    while True:
        packet = await socket.receive()
        if packet["type"] == "websocket.disconnect":
            return False
        try:
            if packet.get("text") == "stop":
                await finish()
                return True
            pcm = packet.get("bytes")
            if not pcm or len(pcm) > MAX_AUDIO_BYTES or len(pcm) % 2:
                raise SessionError("Invalid audio. Expected 16 kHz mono PCM.")
            try:
                recording.write(pcm)
            except OSError as error:
                raise SessionError("Could not buffer the audio recording. Check the available disk space.") from error
            await write(pcm)
        except (ConnectionError, ConnectionClosed):
            # The event reader can still receive a provider error already in flight.
            return True


async def relay(socket, write, finish, events):
    state = socket.app.state
    recording = Recording()

    async def forward():
        async for event in events:
            if event["type"] == "ready":
                await socket.send_json({**event, "recordingId": recording.id})
                if state.recording is not None:
                    state.recording.close()
                state.recording = recording
            else:
                await socket.send_json(event)

    receiver = asyncio.create_task(receive_audio(socket, write, finish, recording))
    sender = asyncio.create_task(forward())
    try:
        done, _ = await asyncio.wait([receiver, sender], return_when=asyncio.FIRST_COMPLETED)
        if receiver in done and not receiver.result():
            return False
        await asyncio.wait_for(sender, timeout=18)
        return True
    finally:
        receiver.cancel()
        sender.cancel()
        await asyncio.gather(receiver, sender, return_exceptions=True)
        if state.recording is not recording:
            recording.close()


async def apple_events(stdout):
    while line := await stdout.readline():
        event = json.loads(line)
        if event["type"] == "error":
            raise SessionError(event["message"])
        if event["type"] == "done":
            return
        yield event
    raise SessionError("Apple Speech stopped unexpectedly. See the server output in Terminal.")


async def run_apple(socket):
    await socket.send_json({"type": "loading", "message": "Starting Apple Speech"})
    await asyncio.to_thread(build_engine)
    process = await asyncio.create_subprocess_exec(
        ENGINE, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )

    async def write(pcm):
        process.stdin.write(pcm)
        await process.stdin.drain()

    async def finish():
        process.stdin.close()

    try:
        finished = await relay(socket, write, finish, apple_events(process.stdout))
        if finished:
            await asyncio.wait_for(process.wait(), timeout=3)
        return finished
    finally:
        process.stdin.close()
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()


async def run_soniox(socket, api_key):
    await socket.send_json({"type": "loading", "message": "Connecting to Soniox"})
    try:
        async with soniox.open_stream(api_key) as stream:
            await stream.send(json.dumps(soniox.CONFIG))
            async def events():
                yield {"type": "ready", "translationAvailable": True}
                async for event in soniox.events(stream):
                    yield event

            async def finish():
                await stream.send("")

            return await relay(socket, stream.send, finish, events())
    except InvalidStatus as error:
        raise soniox.error_for_status(error.response.status_code) from None
    except (OSError, TimeoutError, WebSocketException):
        raise soniox.SonioxError("The connection to Soniox was interrupted. Check your network and try again.") from None


app = Starlette(
    routes=[
        Route("/", index),
        Route("/settings/soniox-key", soniox_key, methods=["GET", "PUT", "DELETE"]),
        WebSocketRoute("/live", captions),
        Route("/recordings/{recording_id}/mp3", recording_mp3, methods=["POST"]),
        Mount("/static", RevalidatedStaticFiles(directory=STATIC)),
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
    if args.prepare:
        try:
            build_engine()
        except SessionError as error:
            raise SystemExit(str(error)) from None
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
