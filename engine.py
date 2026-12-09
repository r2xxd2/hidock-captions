"""Local streaming recognition and English-to-Russian translation."""

import os
import re
from pathlib import Path

# Model downloads are explicit. A live session works from the cache only.
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"

SPEECH_MODEL = "mlx-community/Voxtral-Mini-4B-Realtime-2602-4bit"
TRANSLATION_MODEL = "mlx-community/HY-MT1.5-1.8B-4bit"
MODEL_REVISIONS = {
    SPEECH_MODEL: "fdebf7b2af834a1db4b8a3c99ab7480b333adf9e",
    TRANSLATION_MODEL: "f6911967a04cfbeb2246a164fe1af5da2cc093ad",
}
MODEL_FILES = ("*.json", "*.safetensors", "*.model", "*.txt", "*.jinja")
SAMPLE_RATE = 16_000
BOUNDARY = re.compile(r"""[.!?…]+["”’)\]]*(?=\s|$)""")
ABBREVIATION = re.compile(
    r"(?:\b(?:mr|mrs|ms|dr|prof|st|vs|e\.g|i\.e|a\.m|p\.m)|"
    r"(?<!\w)[a-z](?:\.[a-z])*)\.$", re.IGNORECASE
)


def model_path(model: str, *, download: bool = False) -> Path:
    from huggingface_hub import snapshot_download

    return Path(snapshot_download(
        model, revision=MODEL_REVISIONS[model], allow_patterns=MODEL_FILES,
        local_files_only=not download,
    ))


class Sentences:
    """Keep incomplete trailing text until a boundary or the end of a turn."""

    def __init__(self):
        self.pending = ""

    def push(self, text: str, *, end: bool = False) -> list[str]:
        self.pending += text
        complete = []
        start = 0
        for match in BOUNDARY.finditer(self.pending):
            candidate = self.pending[start:match.end()].strip()
            if not candidate or ABBREVIATION.search(candidate):
                continue
            # Check trailing periods on the next delta so a decimal or domain
            # can continue without being split. A pause also flushes the buffer.
            if match.group() == "." and match.end() == len(self.pending) and not end:
                break
            complete.append(candidate)
            start = match.end()
        self.pending = self.pending[start:]
        if end and self.pending.strip():
            complete.append(self.pending.strip())
            self.pending = ""
        return complete


class Models:
    def __init__(self):
        from huggingface_hub.errors import LocalEntryNotFoundError
        from mlx_audio.stt.utils import load_model
        from mlx_lm import load

        speech = model_path(SPEECH_MODEL)
        translation = model_path(TRANSLATION_MODEL)
        if not (translation / "chat_template.jinja").is_file():
            raise LocalEntryNotFoundError("The translation tokenizer download is incomplete.")
        self.speech = load_model(speech)
        self.translator, self.tokenizer = load(str(translation))

    def translate(self, text: str) -> str:
        from mlx_lm import generate
        from mlx_lm.sample_utils import make_sampler

        prompt = self.tokenizer.apply_chat_template(
            [{
                "role": "user",
                "content": f"Translate the following segment into Russian, without additional explanation.\n\n{text}",
            }],
            tokenize=False,
            add_generation_prompt=True,
        )
        return generate(
            self.translator, self.tokenizer, prompt=prompt,
            max_tokens=384, sampler=make_sampler(temp=0), verbose=False,
        ).strip()


class LiveSpeech:
    """Keep GPU state on the worker thread for the duration of each speech turn."""

    def __init__(self, models: Models):
        self.models = models
        self.sentences = Sentences()
        self.stream = None
        self.turn_samples = 0
        self.quiet_samples = 0
        self.preroll = b""

    def accept(self, pcm: bytes) -> list[str]:
        import numpy as np

        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        speaking = np.mean(samples * samples) > 0.0016 ** 2
        if self.stream is None:
            if not speaking:
                self.preroll = (self.preroll + pcm)[-SAMPLE_RATE // 2:]
                return []
            self.stream = self.models.speech.create_streaming_session(
                transcription_delay_ms=480, max_tokens=4096
            )
            if self.preroll:
                self.stream.feed(np.frombuffer(self.preroll, dtype="<i2").astype(np.float32) / 32768)
                self.preroll = b""

        self.turn_samples += samples.size
        self.quiet_samples = 0 if speaking else self.quiet_samples + samples.size
        self.stream.feed(samples)
        if self.quiet_samples >= SAMPLE_RATE * 0.9 or self.turn_samples >= SAMPLE_RATE * 90:
            return self.finish()
        text = "".join(self.stream.step(max_decode_tokens=24))
        if self.stream.done:
            return self.finish(text)
        return self.sentences.push(text)

    def finish(self, text: str = "") -> list[str]:
        if self.stream is not None:
            self.stream.close()
            while not self.stream.done:
                text += "".join(self.stream.step(max_decode_tokens=32))
        self.stream = None
        self.turn_samples = 0
        self.quiet_samples = 0
        return self.sentences.push(text, end=True)
