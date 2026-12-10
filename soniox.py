"""Soniox real-time speech and English-to-Russian translation."""

import json

from websockets.asyncio.client import connect

URL = "wss://stt-rt.soniox.com/transcribe-websocket"
CONFIG = {
    "model": "stt-rt-v6",
    "audio_format": "pcm_s16le",
    "sample_rate": 16_000,
    "num_channels": 1,
    "language_hints": ["en"],
    "enable_endpoint_detection": True,
    "max_endpoint_delay_ms": 1000,
    "translation": {"type": "one_way", "target_language": "ru"},
}
BOUNDARIES = {"<end>", "<fin>"}
ERRORS = {
    400: "Soniox rejected the session settings.",
    401: "Soniox rejected the API key. Replace it in Settings.",
    402: "Soniox reports that the balance or usage limit has been reached.",
    403: "This Soniox key does not have access to real-time speech, or its session expired.",
    429: "Soniox has reached a connection or rate limit. Try again in a moment.",
}


class SonioxError(Exception):
    pass


def error_for_status(status):
    # Use our own messages. Provider responses can contain user text or credentials.
    return SonioxError(ERRORS.get(status, "Soniox could not process the session. Try again."))


def open_stream(api_key):
    return connect(
        URL,
        additional_headers={"Authorization": f"Bearer {api_key}"},
        open_timeout=8,
        close_timeout=2,
    )


class Captions:
    def __init__(self):
        self.original = []
        self.translation = []
        self.draft = ""
        self.caption_id = 0

    def flush(self):
        original = "".join(self.original).strip()
        translated = "".join(self.translation).strip()
        self.original.clear()
        self.translation.clear()
        if not original:
            return
        self.caption_id += 1
        yield {"type": "original", "id": self.caption_id, "text": original}
        if translated:
            yield {"type": "translation", "id": self.caption_id, "text": translated}
        else:
            yield {"type": "translation_error", "id": self.caption_id}

    def consume(self, tokens, *, finished=False):
        provisional = []
        for token in tokens:
            text = token["text"]
            is_final = token["is_final"]
            translated = token.get("translation_status") == "translation"
            if text in BOUNDARIES:
                # Soniox can emit an endpoint before its translated tokens arrive.
                # Retain the source until both sides have reached a boundary.
                if is_final and self.translation:
                    yield from self.flush()
                continue
            if is_final:
                (self.translation if translated else self.original).append(text)
            elif not translated:
                provisional.append(text)
        if finished:
            yield from self.flush()
            provisional.clear()
        draft = "".join(self.original + provisional).strip()
        if draft != self.draft:
            self.draft = draft
            yield {"type": "partial", "text": draft}


async def events(stream):
    captions = Captions()
    async for frame in stream:
        response = json.loads(frame)
        if any(response.get(field) for field in ("error_code", "error_type", "error_message")):
            raise error_for_status(response.get("error_code"))
        finished = response.get("finished", False)
        for event in captions.consume(response.get("tokens", []), finished=finished):
            yield event
        if finished:
            return
    raise SonioxError("Soniox closed the connection before finishing the captions.")
