"""The speech pipeline the audio endpoint calls (D3-1), running on an ASR backend (D3-2).

`ASRSpeechPipeline` sends a prepared clip to the configured backend (app.speech.asr: FakeASR or
RealASR, chosen by ASR_BACKEND), moves the timestamps from the trimmed clip back to recording
time, and hands the words to the endpoint, which scores them with the D2-1 functions. Tests can
override `get_speech_pipeline` to script other answers.

Passage reading: words_correct here is a provisional count (aligned words the model is sure of,
or matching words); the word-by-word comparison with the text is D3-3.
"""
from collections.abc import Mapping
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Protocol

from fastapi import Request

from app.assessment.scoring import SpeechWord
from app.config import get_config
from app.speech.asr import (
    ASRBackend,
    ASRMode,
    FakeASR,
    judged_for_scoring,
    normalise,
    to_speech_words,
)
from app.speech.audio import PreparedAudio


@dataclass(frozen=True)
class WordHeard:
    words: list[SpeechWord]
    self_corrected: bool = False
    error_events: list[dict[str, Any]] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)  # stored in asr_json


@dataclass(frozen=True)
class PassageHeard:
    words_total: int
    words_correct: int
    self_correction_count: int = 0
    error_events: list[dict[str, Any]] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


class SpeechPipeline(Protocol):
    asr_model: str
    pipeline_version: str

    def hear_word(self, audio: PreparedAudio, expected: str) -> WordHeard: ...

    def hear_passage(self, audio: PreparedAudio, text: str) -> PassageHeard: ...


class ASRSpeechPipeline:
    def __init__(self, backend: ASRBackend, config: Mapping[str, Any]) -> None:
        self.backend = backend
        self.config = config

    @property
    def asr_model(self) -> str:
        return self.backend.model_name

    @property
    def pipeline_version(self) -> str:
        return self.backend.pipeline_version()

    def hear_word(self, audio: PreparedAudio, expected: str) -> WordHeard:
        result = self.backend.transcribe(audio, ASRMode.WORD, expected)
        result = result.shifted(audio.trim_offset_ms)
        judged = judged_for_scoring(result, self.config["asr_backend"]["word_fit"])
        return WordHeard(to_speech_words(judged), details=result.details())

    def hear_passage(self, audio: PreparedAudio, text: str) -> PassageHeard:
        result = self.backend.transcribe(audio, ASRMode.PASSAGE, text)
        result = result.shifted(audio.trim_offset_ms)
        ref = normalise(text).split()
        if result.alignment:
            sure = float(self.config["asr"]["min_confidence"])
            correct = sum(1 for w in result.alignment if w.confidence >= sure)
        else:
            heard = normalise(result.transcript).split()
            correct = sum(b.size for b in SequenceMatcher(a=ref, b=heard).get_matching_blocks())
        return PassageHeard(words_total=len(ref), words_correct=min(correct, len(ref)),
                            details=result.details())


class FakeSpeechPipeline(ASRSpeechPipeline):
    """FakeASR that hears exactly what was expected (tests subclass it to script answers)."""

    def __init__(self) -> None:
        super().__init__(FakeASR.echo(), get_config())


def get_speech_pipeline(request: Request) -> SpeechPipeline:
    """FastAPI dependency: the backend built at startup (app.main), on the current config."""
    return ASRSpeechPipeline(request.app.state.asr_backend, get_config())
