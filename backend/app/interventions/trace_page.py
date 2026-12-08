"""The session trace as a page someone can read aloud (RS-4).

Plain sentences, no jargon: a researcher watching a demo should be able to narrate it without
reading code or logs. Everything shown comes from the trace dict (app/interventions/trace.py);
every value is escaped, because words come from what a child read.
"""
from html import escape
from typing import Any

from app.interventions.trace import (
    NOT_ACTED_NO_SLOT,
    NOT_ACTED_PAUSED,
    NOT_ACTED_UNSURE,
    OUTCOME_NOT_RECORDED,
    error_label,
)

BANNER = (
    "For researchers and demos. Children never see this page. It only reads what was stored "
    "and changes nothing."
)

_STYLE = """
body{font:17px/1.5 system-ui,sans-serif;max-width:54rem;margin:1.5rem auto;padding:0 1rem;
color:#1d2433;background:#f6f7fb}
h1{font-size:1.6rem;margin:.2rem 0}h2{font-size:1.15rem;margin:0 0 .5rem}
.banner{background:#fff6d6;border:1px solid #e3c766;border-radius:8px;padding:.6rem .9rem}
.card{background:#fff;border:1px solid #d7dbe7;border-left:6px solid #98a2c3;border-radius:8px;
padding:.8rem 1rem;margin:1rem 0}
.act{border-top:1px dashed #c9cfe2;margin-top:.7rem;padding-top:.6rem}
.worked{border-left-color:#2e8b57}.again{border-left-color:#c0572b}
.muted{color:#566078}.pill{display:inline-block;border-radius:999px;padding:0 .6rem;
font-size:.85rem;border:1px solid #98a2c3;background:#eef0f8}
table{border-collapse:collapse;margin:.4rem 0}td,th{padding:.15rem .8rem .15rem 0;text-align:left}
tr.chosen td{font-weight:700}details{margin:.8rem 0}a{color:#2747b8}
"""

_RELIABILITY_WORDS = {"high": "high", "medium": "medium", "low": "low", "candidate": "unconfirmed"}
_POLICY_WORDS = {"adaptive": "adaptive", "fixed": "fixed baseline"}


def _e(value: Any) -> str:
    return escape("" if value is None else str(value))


def _pct(value: float | None) -> str:
    return "?" if value is None else f"{round(value * 100)}%"


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _segment_no(position: int | None) -> str:
    return "a later segment" if position is None else f"segment {position + 1}"


def _page(title: str, body: str) -> str:
    return (
        "<!doctype html><html lang=en><head><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        "<meta name=robots content='noindex,nofollow'>"
        f"<title>{_e(title)}</title><style>{_STYLE}</style></head><body>"
        f"<p class=banner>{_e(BANNER)}</p>{body}</body></html>"
    )


def _noticed_line(item: dict[str, Any]) -> str:
    said = f"“{_e(item['word'])}”" if item.get("word") else "a word"
    detail = []
    if item.get("expected") and item.get("heard"):
        detail.append(f"expected “{_e(item['expected'])}”, heard “{_e(item['heard'])}”")
    elif item.get("heard"):
        detail.append(f"heard “{_e(item['heard'])}”")
    level = _RELIABILITY_WORDS.get(item.get("reliability") or "", "unknown")
    detail.append(f"confidence: {level}")
    return f"<li><b>{_e(error_label(item['error_type']))}</b>: {said} ({'; '.join(detail)})</li>"


def _why(action: dict[str, Any], explore_share: float) -> str:
    best = action["best_known"]
    if action["mode"] == "fixed":
        return (
            "Why: the fixed baseline. It always gives the help ranked first in the published "
            "evidence for this pattern, whatever happened before."
        )
    if action["mode"] == "exploit":
        only = len(action["options"]) == 1
        reason = "the only help available for this pattern" if only else (
            "the best-known choice: it has the highest estimated success for this child"
        )
        return f"Why: {reason} ({_pct(action['estimate'])})."
    if action["mode"] == "explore":
        same = best is not None and best["intervention_id"] == action["intervention_id"]
        tail = (
            " It happened to be the best-known one too."
            if same
            else f" The best-known choice was “{best['label']}” at {_pct(best['estimate'])}."
            if best
            else ""
        )
        return (
            "Why: a deliberate try of something new. About "
            f"{_pct(explore_share)} of the time Eris picks at random, so it can keep learning "
            f"what helps. This one was estimated at {_pct(action['estimate'])}.{tail}"
        )
    return "Why: not recorded for this session."


def _result(action: dict[str, Any]) -> tuple[str, str]:
    """(css class, sentence) for how this help turned out."""
    where = _segment_no(action["settled_in_position"])
    moved = (
        f" Estimate for this option: {_pct(action['q_before'])} → {_pct(action['q_after'])}."
        if action["q_after"] is not None else ""
    )
    outcome = action["outcome"]
    if outcome == "recovered":
        return "worked", (
            "Result: it seemed to work. The same kind of mistake did not come back in "
            f"{where}.{moved}"
        )
    if outcome == "recurred":
        return "again", (
            f"Result: not this time. The same kind of mistake came back in {where}.{moved}"
        )
    if outcome == "inconclusive":
        return "", (
            f"Result: unclear. The same pattern showed up again in {where}, but too faintly to "
            "count either way, so Eris did not learn from it."
        )
    if outcome == "session_ended":
        return "", "Result: unknown. The session ended before Eris could check."
    if outcome == OUTCOME_NOT_RECORDED:
        return "", "Result: not recorded (this session ran before results were kept)."
    return "", "Result: waiting for the next segment."


def _action_block(action: dict[str, Any], explore_share: float) -> tuple[str, str]:
    css, result = _result(action)
    word = f" for “{_e(action['word'])}”" if action.get("word") else ""
    rows = "".join(
        f"<tr class='{'chosen' if o['intervention_id'] == action['intervention_id'] else ''}'>"
        f"<td>{_e(o['label'])}</td><td>{_pct(o['estimate'])}</td>"
        f"<td>{'← chosen' if o['intervention_id'] == action['intervention_id'] else ''}</td></tr>"
        for o in action["options"]
    )
    options = (
        "<details><summary>Options Eris compared</summary><table>"
        "<tr><th>Help</th><th>Estimated success</th><th></th></tr>" + rows + "</table></details>"
        if rows else ""
    )
    html = (
        "<div class=act>"
        f"<p><b>Eris chose “{_e(action['intervention_label'])}”</b>{word} "
        f"<span class=pill>{_e(action['error_label'])}</span></p>"
        f"<p>{_e(_why(action, explore_share))}</p>{options}<p>{_e(result)}</p></div>"
    )
    return css, html


_NOT_ACTED = {
    NOT_ACTED_PAUSED: "noticed, no help given: help for this pattern is switched off for now.",
    NOT_ACTED_UNSURE: "noticed, but not clear enough to act on.",
    NOT_ACTED_NO_SLOT: (
        "noticed, no help given this time (another pattern went first, or nothing suitable)."
    ),
}


def _segment_block(segment: dict[str, Any], explore_share: float) -> str:
    noticed = "".join(_noticed_line(n) for n in segment["noticed"])
    head = f"<h2>Segment {segment['position'] + 1}</h2>"
    if not noticed:
        return f"<section class=card>{head}<p class=muted>Nothing noticed.</p></section>"
    blocks = [_action_block(a, explore_share) for a in segment["actions"]]
    css = " ".join(sorted({c for c, _ in blocks if c}))
    left = "".join(
        f"<li><b>{_e(n['label'])}</b>: {_e(_NOT_ACTED[n['reason']])}</li>"
        for n in segment["not_acted"]
    )
    return (
        f"<section class='card {css}'>{head}<p class=muted>What Eris noticed</p>"
        f"<ul>{noticed}</ul>{''.join(h for _, h in blocks)}"
        + (f"<ul class=muted>{left}</ul>" if left else "")
        + "</section>"
    )


def _summary_sentence(s: dict[str, int]) -> str:
    if not s["interventions"]:
        return (
            f"In {_n(s['segments'], 'segment')}, Eris noticed "
            f"{_n(s['errors_noticed'], 'reading pattern')} and gave no help."
        )
    parts = [f"{s['recovered']} seemed to work", f"{s['recurred']} did not"]
    how = (
        "all from the fixed baseline" if s.get("fixed_baseline") else
        f"{s['best_known']} best-known, {s['tried_something_new']} a deliberate try of something "
        "new"
    )
    for key, text in (("unclear", "unclear"), ("ended_before_known", "unknown"),
                      ("waiting", "still waiting")):
        if s[key]:
            parts.append(f"{s[key]} {text}")
    return (
        f"In {_n(s['segments'], 'segment')}, Eris noticed "
        f"{_n(s['errors_noticed'], 'reading pattern')} and chose help "
        f"{_n(s['interventions'], 'time')}: {how}. Results: "
        + ", ".join(parts) + "."
    )


_LEGEND = (
    "<details><summary>How to read this page</summary><ul>"
    "<li><b>What Eris noticed</b>: patterns found in what the child read aloud in one segment "
    "(a sentence or two). They describe that reading, not the child.</li>"
    "<li><b>Estimated success</b>: how well Eris currently expects a kind of help to work for "
    "this child, learned from earlier results. It starts from published evidence and moves "
    "with each result.</li>"
    "<li><b>Best-known or deliberate try</b>: most of the time Eris uses its best-known help. "
    "Sometimes it deliberately tries another, so it keeps learning.</li>"
    "<li><b>Result</b>: after giving help, Eris checks {window}. If the same "
    "kind of mistake does not come back, the help is counted as having worked. This is a rough "
    "signal about one moment, not a measure of reading progress.</li></ul></details>"
)


_FIXED_NOTE = (
    "<p class=banner><b>Fixed baseline session.</b> This one is the comparison run: it does not "
    "explore and does not learn. Each pattern always gets the same help, so there are no "
    "estimates to show.</p>"
)


def render_trace(trace: dict[str, Any]) -> str:
    session, settings = trace["session"], trace["settings"]
    facts = (
        f"Child #{session['child_id']} · {_e(session['status'].replace('_', ' '))} · "
        f"policy: {_e(_POLICY_WORDS.get(settings['policy'], settings['policy']))} · "
        f"started {_e(session['started_at'])}"
        + (f" · story {_e(session['passage_id'])}" if session.get("passage_id") else "")
    )
    note = (
        "<p class=banner>This session ran before decisions were recorded, so the page shows "
        "what was chosen but not why or how it turned out.</p>"
        if trace["recorded_before_trace"] else ""
    )
    segments = "".join(_segment_block(s, settings["explore_share"]) for s in trace["segments"])
    body = (
        f"<h1>Reading session {session['id']}: how Eris chose</h1>"
        f"<p class=muted>{facts}</p>{note}"
        + (_FIXED_NOTE if settings["policy"] == "fixed" else "")
        +
        f"<p>{_e(_summary_sentence(trace['summary']))}</p>"
        + _LEGEND.format(
            window="the next segment" if settings["recovery_window_segments"] == 1
            else f"the next {settings['recovery_window_segments']} segments"
        )
        + (segments or "<p class=muted>No segments have been read yet.</p>")
        + "<p><a href='/admin/reading-sessions'>All sessions</a></p>"
    )
    return _page(f"Reading session {session['id']}: trace", body)


def render_session_list(sessions: list[dict[str, Any]]) -> str:
    rows = "".join(
        f"<tr><td><a href='/admin/reading-sessions/{s['id']}/trace'>Session {s['id']}</a></td>"
        f"<td>Child #{s['child_id']}</td><td>{_e(s['status'].replace('_', ' '))}</td>"
        f"<td>{_e(_POLICY_WORDS.get(s['policy'], s['policy']))}</td>"
        f"<td>{_e(s['started_at'])}</td><td>{s['segments']}</td><td>{s['interventions']}</td></tr>"
        for s in sessions
    )
    table = (
        "<table><tr><th>Session</th><th>Child</th><th>Status</th><th>Policy</th><th>Started</th>"
        f"<th>Segments</th><th>Help given</th></tr>{rows}</table>"
        if rows else "<p class=muted>No reading sessions yet.</p>"
    )
    return _page("Reading sessions", f"<h1>Reading sessions</h1>{table}")
