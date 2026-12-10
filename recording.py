"""Temporary PCM storage and bounded MP3 snapshots for a caption session."""

import os
import tempfile
import uuid

import lameenc
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse

SAMPLE_RATE = 16_000
ENCODE_CHUNK = 128_000


class Recording:
    def __init__(self):
        self.id = uuid.uuid4().hex
        self.audio = tempfile.TemporaryFile(mode="w+b", buffering=0)
        self.size = 0

    def write(self, pcm):
        written = self.audio.write(pcm)
        self.size += written
        if written != len(pcm):
            raise OSError("The recording could not be written in full.")

    def close(self):
        self.audio.close()

    def mp3_response(self):
        # pread leaves the shared file position alone while the live session writes.
        snapshot = os.fdopen(os.dup(self.audio.fileno()), "rb", buffering=0)
        return StreamingResponse(
            encode_mp3(snapshot, self.size),
            media_type="audio/mpeg",
            headers={"Cache-Control": "no-store"},
            background=BackgroundTask(snapshot.close),
        )


def encode_mp3(source, size):
    with source:
        encoder = lameenc.Encoder()
        encoder.set_in_sample_rate(SAMPLE_RATE)
        encoder.set_channels(1)
        encoder.set_bit_rate(64)
        encoder.set_quality(3)

        offset = 0
        while offset < size:
            pcm = os.pread(source.fileno(), min(ENCODE_CHUNK, size - offset), offset)
            if not pcm:
                raise IOError("The audio recording ended before the snapshot was read.")
            offset += len(pcm)
            encoded = encoder.encode(pcm)
            if encoded:
                yield bytes(encoded)
        tail = encoder.flush()
        if tail:
            yield bytes(tail)
