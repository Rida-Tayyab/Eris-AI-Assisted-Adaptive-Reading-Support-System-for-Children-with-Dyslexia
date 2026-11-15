"""eris_assessment/types.py - shared schema every task result is forced into, so the
profile builder doesn't need to know which of 9 different scoring functions produced a row."""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from collections import Counter


@dataclass
class TaskResult:
    task_id: str              # "1A","1B","1C","1E","1D","2A".."2E","S3","S5" (per the skill table)
    skill: str                # "blending","segmenting","letter_sound","letter_id","sight_word",
                               # "nonword_decoding","connected_text","fluency","comprehension"
    item: str                 # the prompt (word / nonword / letter / passage id)
    correct: Optional[bool] = None
    response_time_ms: Optional[float] = None
    signals: Dict[str, Any] = field(default_factory=dict)     # skill-specific extras (level, wpm, ...)
    evidence: Dict[str, Any] = field(default_factory=dict)     # raw transcript/phones, for audit/review
    scoring_source: str = "unknown"   # "ui_event" | "phone_branch" | "word_branch" | "fused" | "app_quiz"


@dataclass
class SkillProfile:
    results: List[TaskResult] = field(default_factory=list)

    def add(self, result: TaskResult):
        self.results.append(result)

    def by_skill(self, skill: str) -> List[TaskResult]:
        return [r for r in self.results if r.skill == skill]

    def summary(self) -> Dict[str, Any]:
        out = {}
        for skill in {r.skill for r in self.results}:
            rows = self.by_skill(skill)
            out[skill] = _SUMMARIZERS.get(skill, _default_summary)(rows)
        return out


def _rt_stats(rows):
    rts = [r.response_time_ms for r in rows if r.response_time_ms is not None]
    return {"mean_response_time_ms": round(sum(rts) / len(rts), 1) if rts else None}


def _default_summary(rows):
    n = len(rows)
    correct = [r for r in rows if r.correct]
    out = {"n_items": n, "n_correct": len(correct),
           "pct_correct": round(100 * len(correct) / n, 1) if n else None}
    out.update(_rt_stats(rows))
    return out


def _sight_word_summary(rows):
    out = _default_summary(rows)
    levels = {}
    for r in rows:
        lvl = r.signals.get("level")
        if lvl is None:
            continue
        levels.setdefault(lvl, []).append(r)
    per_level = {lvl: _default_summary(lrows) for lvl, lrows in levels.items()}
    passed = sorted([lvl for lvl, s in per_level.items() if (s["pct_correct"] or 0) >= 80])
    out["per_level"] = per_level
    out["highest_level_passed"] = passed[-1] if passed else None
    out["self_corrections"] = sum(r.signals.get("self_corrections", 0) for r in rows)
    return out


def _nonword_summary(rows):
    out = _default_summary(rows)
    err_types = Counter()
    for r in rows:
        err_types.update(r.signals.get("errors_by_type", {}))
    out["errors_by_type"] = dict(err_types)
    out["mean_time_per_word_ms"] = out.pop("mean_response_time_ms")
    return out


def _connected_text_summary(rows):
    accs = [r.signals.get("accuracy_pct") for r in rows if r.signals.get("accuracy_pct") is not None]
    return {"n_passages": len(rows),
            "mean_accuracy_pct": round(sum(accs) / len(accs), 1) if accs else None,
            "words_read": sum(r.signals.get("words_read", 0) for r in rows)}


def _fluency_summary(rows):
    wpms = [r.signals.get("wpm") for r in rows if r.signals.get("wpm") is not None]
    return {"n_passages": len(rows),
            "mean_wpm": round(sum(wpms) / len(wpms), 1) if wpms else None,
            "mean_wpm_vs_benchmark": round(
                sum(r.signals.get("wpm_vs_benchmark", 0) for r in rows) / len(rows), 1) if rows else None,
            "total_long_pauses": sum(r.signals.get("long_pause_count", 0) for r in rows)}


def _letter_id_summary(rows):
    out = _default_summary(rows)
    confusions = Counter()
    for r in rows:
        if not r.correct:
            confusions[(r.item, r.signals.get("letter_tapped"))] += 1
    out["confusion_pairs"] = dict(confusions)
    return out


def _comprehension_summary(rows):
    by_type = {}
    for r in rows:
        qtype = r.signals.get("question_type", "unknown")
        by_type.setdefault(qtype, []).append(r)
    out = {"score": sum(1 for r in rows if r.correct), "total": len(rows)}
    out["by_question_type"] = {qt: _default_summary(rs) for qt, rs in by_type.items()}
    return out


_SUMMARIZERS = {
    "sight_word": _sight_word_summary,
    "nonword_decoding": _nonword_summary,
    "connected_text": _connected_text_summary,
    "fluency": _fluency_summary,
    "letter_id": _letter_id_summary,
    "comprehension": _comprehension_summary,
}
