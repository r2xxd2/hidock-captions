import unittest

from recording import Recording


async def read_mp3(response):
    chunks = []

    async def send(message):
        if message["type"] == "http.response.body":
            chunks.append(message["body"])

    async def receive():
        raise AssertionError("This response should only send data")

    await response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send)
    return b"".join(chunks)


class RecordingTests(unittest.IsolatedAsyncioTestCase):
    async def test_snapshot_streams_bytes_and_keeps_its_original_duration(self):
        recording = Recording()
        self.addCleanup(recording.close)
        recording.write(bytes(32_000))
        short = recording.mp3_response()
        same_length = recording.mp3_response()
        recording.write(bytes(32_000))
        long = recording.mp3_response()

        # Exports already in progress survive starting another recording.
        recording.close()
        short_data = await read_mp3(short)
        self.assertEqual(await read_mp3(same_length), short_data)
        self.assertGreater(len(short_data), 512)
        self.assertGreater(len(await read_mp3(long)), len(short_data))
