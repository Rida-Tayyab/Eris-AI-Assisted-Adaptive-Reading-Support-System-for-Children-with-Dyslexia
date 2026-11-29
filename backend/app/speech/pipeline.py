"""The speech pipeline the audio endpoint calls (D3-1), behind a small interface.

Until the real models are wired in (D3-2 / D3-5), `FakeSpeechPipeline` stands in: it "hears"
the expected word, or reads every passage word correctly, timed from the VAD segments. The
endpoint scores its output with the D2-1 functions, so swapping in the real pipeline changes
nothing else. Tests override `get_speech_pipeline` to script other answers.
"""
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.assessment.scoring import SpeechWord
from app.speech.audio import PreparedAudio


@dataclass(frozen=True)
class WordHeard:
    words: list[SpeechWord]
    self_corrected: bool = False
    error_events: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class PassageHeard:
    words_total: int
    words_correct: int
    self_correction_count: int = 0
    error_events: list[dict[str, Any]] = field(default_factory=list)


class SpeechPipeline(Protocol):
    asr_model: str
    pipeline_version: str

    def hear_word(self, audio: PreparedAudio, expected: str) -> WordHeard: ...

    def hear_passage(self, audio: PreparedAudio, text: str) -> PassageHeard: ...


class FakeSpeechPipeline:
    asr_model = "fake"
    pipeline_version = "d3-1-fake"
    confidence = 0.9

    def hear_word(self, audio: PreparedAudio, expected: str) -> WordHeard:
        start = (audio.time_to_first_speech_ms or 0) / 1000
        end = start + audio.speech_duration_ms / 1000
        return WordHeard([SpeechWord(expected, start, end, self.confidence)])

    def hear_passage(self, audio: PreparedAudio, text: str) -> PassageHeard:
        n = len(text.split())
        return PassageHeard(words_total=n, words_correct=n)


def get_speech_pipeline() -> SpeechPipeline:
    """FastAPI dependency."""
    return FakeSpeechPipeline()
