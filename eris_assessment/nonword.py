"""eris_assessment/nonword.py - Nonword decoding (Task 2E).

CRITICAL CONSTRAINT: do not score nonwords through the word branch (Nemotron).
Nemotron's RNNT decoder is language-model-biased toward real dictionary words, so it will
silently "correct" an invented nonword (e.g. 'zib' decoded as 'sib' or whatever real word is
closest) - exactly the failure mode this task exists to catch. Scoring here goes through the
phone branch ONLY (Pasketti + eSpeak + forced alignment), which has no lexicon and just predicts
phonemes frame by frame against the nonword's own letter-to-sound phonemization.

This is enforced structurally, not just by convention: score_nonword() takes no word_asr /
transcript argument at all, so there is nothing to accidentally wire a word-level ASR into later.
"""
from collections import Counter

from eris import models, phone_branch

from .types import TaskResult


def score_nonword(audio_16k, nonword_text: str, item_id: str, response_time_ms: float = None) -> TaskResult:
    """Score a single nonword-decoding trial.

    audio_16k: mono float32 array at 16kHz of the child's spoken attempt.
    nonword_text: the invented letter string shown to the child (eSpeak will phonemize this
        with ordinary letter-to-sound rules - that works fine on non-words).
    """
    pasketti = models.load_pasketti()
    report = phone_branch.run_pasketti_eris(
        audio_16k,
        nonword_text,
        item_id,
        **pasketti,
        save_report=False,
        verbose=False,
    )

    events = report["phone_events"]
    errors = [e for e in events if e["category"] == "error_candidate"]

    error_types = Counter()
    for e in errors:
        if e.get("predicted_phone") in (None, "<blank>"):
            error_types["omission"] += 1
        else:
            error_types["substitution"] += 1

    correct = len(errors) == 0

    return TaskResult(
        task_id="2E",
        skill="nonword_decoding",
        item=nonword_text,
        correct=correct,
        response_time_ms=response_time_ms,
        signals={
            "error_count": len(errors),
            "errors_by_type": dict(error_types),
            "phone_count": len(events),
        },
        evidence={
            "phone_events": events,
            # deliberately never populated from Nemotron or any lexicon-aware ASR -
            # the nonword's transcript must stay exactly what was spoken, uncorrected.
            "word_level_transcript": None,
            "note": "scored from phone branch only; word-branch ASR is never used for nonwords",
        },
        scoring_source="phone_branch",
    )
