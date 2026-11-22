"""Checks on the seed content. Shared by the loader and the tests; no database access.

Every count and rule that comes from the assessment design is read from assessment_config.json
(item counts, words per level, nonword counts, question types, reversal groups). Nothing about
pass marks or thresholds lives here.

Run on its own with:  python -m app.seed.validate
"""
import json
import re
from collections import Counter, defaultdict
from collections.abc import Collection
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "content"

# D1-4 ticket: "at least 3 passages per level for Levels 1-4".
MIN_PASSAGES_PER_LEVEL = 3

WORD_PATTERN = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")

# Words that sound like another word. Items scored by speech must not use them, because the
# speech recogniser may return the other spelling. A short list, not exhaustive: extend as needed.
_HOMOPHONE_PAIRS = [
    ("sun", "son"), ("which", "witch"), ("be", "bee"), ("to", "too"), ("to", "two"), ("too", "two"),
    ("write", "right"), ("see", "sea"), ("their", "there"), ("here", "hear"), ("new", "knew"),
    ("no", "know"), ("one", "won"), ("would", "wood"), ("by", "buy"), ("for", "four"),
    ("red", "read"), ("blue", "blew"), ("ate", "eight"), ("tail", "tale"), ("meet", "meat"),
    ("flour", "flower"), ("pair", "pear"), ("plain", "plane"), ("sail", "sale"), ("hole", "whole"),
    ("bare", "bear"), ("dear", "deer"), ("hair", "hare"), ("made", "maid"), ("mail", "male"),
    ("pale", "pail"), ("peace", "piece"), ("road", "rode"), ("steal", "steel"), ("wait", "weight"),
    ("weak", "week"), ("wear", "where"), ("night", "knight"), ("our", "hour"), ("some", "sum"),
    ("tow", "toe"), ("fair", "fare"), ("bored", "board"), ("great", "grate"), ("mane", "main"),
]
HOMOPHONES = {w for pair in _HOMOPHONE_PAIRS for w in pair}

# No diagnostic wording anywhere in child-facing text (CLAUDE.md).
DIAGNOSTIC_WORDS = re.compile(
    r"diagnos|disorder|dyslex|disabilit|deficit|impair|clinical|patient|syndrome", re.IGNORECASE
)

# Prompt fields that hold what the child is shown or hears, in order of preference.
SHOWN_FIELDS = ("word", "nonword", "grapheme", "spoken_letter", "sounds")

# Task codes whose prompts must carry an audio reference (text-to-speech text or a file name).
AUDIO_TASKS = {"MIC", "1A", "1E"}


def load_seed_data(data_dir: Path = DATA_DIR) -> tuple[list[dict], list[dict]]:
    items = json.loads((data_dir / "items.json").read_text(encoding="utf-8"))["items"]
    passages = json.loads((data_dir / "passages.json").read_text(encoding="utf-8"))["passages"]
    return items, passages


def count_words(text: str) -> int:
    return len(WORD_PATTERN.findall(text))


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def _is_word_item(item: dict) -> bool:
    """Real-word reading items scored by speech (not nonwords, not the microphone check)."""
    return item["prompt_json"].get("response_type") == "speech" and "word" in item["prompt_json"]


def level_tasks(config: dict) -> dict[int, str]:
    """Stage 2 task code per level: 2A for the first level, 2B for the second, and so on."""
    return {lvl: f"2{chr(ord('A') + i)}" for i, lvl in enumerate(config["stage2"]["levels"])}


def nonword_task(config: dict) -> str:
    return f"2{chr(ord('A') + len(config['stage2']['levels']))}"


def _check_unique_keys(items, passages) -> list[str]:
    problems = []
    for label, rows in (("item", items), ("passage", passages)):
        for key, n in Counter(r["seed_key"] for r in rows).items():
            if n > 1:
                problems.append(f"duplicate {label} seed_key {key!r}")
    question_keys = [q["seed_key"] for p in passages for q in p["questions"]]
    for key, n in Counter(question_keys).items():
        if n > 1:
            problems.append(f"duplicate question seed_key {key!r}")
    for row in [*items, *passages, *[q for p in passages for q in p["questions"]]]:
        if len(row["seed_key"]) > 32:
            problems.append(f"seed_key {row['seed_key']!r} is longer than 32 characters")
    return problems


def _check_item_counts(items, config) -> list[str]:
    problems = []
    s1, s2 = config["stage1"], config["stage2"]
    # Only active items count: "active": false in the seed switches an item off.
    items = [i for i in items if i.get("active", True)]
    by_task_pool = Counter((i["task_code"], i["pool"]) for i in items)

    for task, expected in s1["item_counts"].items():
        got = by_task_pool[(task, "core")]
        if got != expected:
            problems.append(f"Stage 1 task {task}: {got} core items, config wants {expected}")
    reserve = sum(n for (task, pool), n in by_task_pool.items() if pool == "reserve")
    if reserve < s1["extra_items_on_borderline"]:
        problems.append(
            f"Stage 1 has {reserve} reserve items, needs at least {s1['extra_items_on_borderline']}"
        )
    for task in s1["task_order"]:
        if by_task_pool[(task, "reserve")] < 1:
            problems.append(f"Stage 1 task {task} has no reserve item")
    for pool in s1["preamble"]:
        wanted = {"mic_check": "mic_check", "practice": "practice"}[pool]
        got = sum(n for (_, p), n in by_task_pool.items() if p == wanted)
        if got != 1:
            problems.append(f"Stage 1 needs exactly 1 {pool} item, found {got}")

    for level, task in level_tasks(config).items():
        ladder = sum(1 for i in items if i["task_code"] == task and i["level"] == level
                     and i["pool"] == "ladder")
        spare = sum(1 for i in items if i["task_code"] == task and i["level"] == level
                    and i["pool"] == "spare")
        if ladder != s2["words_per_level"]:
            problems.append(f"Level {level} ({task}): {ladder} ladder words, "
                            f"config wants {s2['words_per_level']}")
        if spare < s2["spare_words_per_level"]:
            problems.append(f"Level {level} ({task}): {spare} spare words, "
                            f"config wants at least {s2['spare_words_per_level']}")
    nw = nonword_task(config)
    nonwords = by_task_pool[(nw, "nonword")]
    spare_nw = by_task_pool[(nw, "spare")]
    if nonwords != s2["nonword_items"]:
        problems.append(f"{nw}: {nonwords} nonwords, config wants {s2['nonword_items']}")
    if spare_nw < s2["spare_nonword_items"]:
        problems.append(f"{nw}: {spare_nw} spare nonwords, "
                        f"config wants at least {s2['spare_nonword_items']}")

    known = {*s1["task_order"], "MIC", *level_tasks(config).values(), nw}
    for item in items:
        if item["task_code"] not in known:
            problems.append(f"item {item['seed_key']}: unknown task_code {item['task_code']!r}")
    return problems


def _check_item_fields(items, config) -> list[str]:
    problems = []
    response_types = config["stage1"]["task_response_type"]
    reversal_groups = [set(g) for g in config["error_signals"]["reversal_groups"]]
    for item in items:
        key, task = item["seed_key"], item["task_code"]
        prompt, expected = item["prompt_json"], item["expected_json"]
        if not isinstance(item.get("active"), bool):
            problems.append(f"item {key}: active must be true or false")
        if not prompt.get("instruction") and "tts_text" not in prompt:
            problems.append(f"item {key}: prompt has no instruction")
        if task in response_types and prompt.get("response_type") != response_types[task]:
            problems.append(f"item {key}: response_type {prompt.get('response_type')!r} does not "
                            f"match config ({response_types[task]!r})")
        if task in AUDIO_TASKS and not (prompt.get("tts_text") or prompt.get("audio_file")):
            problems.append(f"item {key}: {task} needs tts_text or audio_file in prompt_json")
        if "answer" not in expected:
            problems.append(f"item {key}: expected_json has no answer")
        if prompt.get("response_type") == "speech":
            variants = expected.get("accepted_variants")
            if not variants or str(expected.get("answer")) not in variants:
                problems.append(f"item {key}: accepted_variants must list the answer")
        if task == "1B":
            sounds = expected.get("sounds", [])
            if expected.get("answer") != len(sounds) or not sounds:
                problems.append(f"item {key}: answer must equal the number of sounds")
        if task == "1C":
            opts, answer = prompt.get("options", []), expected.get("answer")
            if answer not in opts:
                problems.append(f"item {key}: answer is not among the options")
            if sorted(expected.get("distractors", [])) != sorted(o for o in opts if o != answer):
                problems.append(f"item {key}: distractors must be the options minus the answer")
            if len(opts) < 3:
                problems.append(f"item {key}: needs at least 2 distractors")
        if task == "1E":
            opts, answer = prompt.get("options", []), expected.get("answer")
            pairs = expected.get("confusion_pairs")
            if answer not in opts:
                problems.append(f"item {key}: answer is not among the options")
            if not pairs:
                problems.append(f"item {key}: 1E needs confusion_pairs in expected_json")
            for pair in pairs or []:
                if answer not in pair or len(pair) != 2:
                    problems.append(f"item {key}: confusion pair {pair} must contain the answer")
                if not any(set(pair) <= group for group in reversal_groups):
                    problems.append(f"item {key}: confusion pair {pair} is not inside a "
                                    f"config reversal group")
    return problems


def _check_duplicates_and_words(items, passages, config, real_words) -> list[str]:
    problems = []
    seen_prompt: dict[str, str] = {}
    seen_shown: dict[tuple, str] = {}
    for item in items:
        key = item["seed_key"]
        fingerprint = f"{item['task_code']}|{json.dumps(item['prompt_json'], sort_keys=True)}"
        if fingerprint in seen_prompt:
            problems.append(f"item {key} duplicates {seen_prompt[fingerprint]} (same prompt)")
        seen_prompt[fingerprint] = key
        # What the child is shown (word, nonword, letter, spoken letter or sounds) must be unique
        # within a task and level. Answers may repeat: two words can both have 3 sounds.
        shown = next(
            (json.dumps(item["prompt_json"][f]) for f in SHOWN_FIELDS if f in item["prompt_json"]),
            None,
        )
        if shown is not None:
            shown_key = (item["task_code"], item["level"], shown)
            if shown_key in seen_shown:
                problems.append(f"item {key} duplicates {seen_shown[shown_key]} (same content)")
            seen_shown[shown_key] = key

    word_items = [i for i in items if _is_word_item(i)]
    by_word = defaultdict(list)
    for item in word_items:
        by_word[item["prompt_json"]["word"].lower()].append(item["seed_key"])
    for word, keys in by_word.items():
        if len(keys) > 1:
            problems.append(f"word {word!r} is used by several items: {keys}")
        if word in HOMOPHONES:
            problems.append(f"item {keys[0]}: {word!r} has a homophone; speech may be "
                            f"transcribed as the other spelling")

    content_words = set(by_word)
    for passage in passages:
        content_words |= {w.lower() for w in WORD_PATTERN.findall(passage["text"])}
    nw = nonword_task(config)
    for item in items:
        if item["task_code"] != nw:
            continue
        word = item["prompt_json"].get("nonword", "").lower()
        if not word.isalpha():
            problems.append(f"item {item['seed_key']}: nonword {word!r} must be letters only")
        if word in content_words:
            problems.append(f"item {item['seed_key']}: nonword {word!r} is a real word used "
                            f"elsewhere in the content")
        if real_words is not None and word in real_words:
            problems.append(f"item {item['seed_key']}: nonword {word!r} is a real word")
    return problems


def _check_passages(passages, config) -> list[str]:
    problems = []
    levels = config["stage2"]["levels"]
    per_level = Counter(p["level"] for p in passages if p.get("active", True))
    for level in levels:
        if per_level[level] < MIN_PASSAGES_PER_LEVEL:
            problems.append(f"Level {level}: {per_level[level]} passages, "
                            f"need at least {MIN_PASSAGES_PER_LEVEL}")
    for passage in passages:
        key = passage["seed_key"]
        if passage["level"] not in levels:
            problems.append(f"passage {key}: level {passage['level']} is not a configured level")
        actual = count_words(passage["text"])
        if passage["word_count"] != actual:
            problems.append(f"passage {key}: word_count {passage['word_count']} but the text "
                            f"has {actual} words")
        if not passage["title"].strip():
            problems.append(f"passage {key}: empty title")
        if not isinstance(passage.get("active"), bool):
            problems.append(f"passage {key}: active must be true or false")
    for field in ("title", "text"):
        for value, n in Counter(p[field] for p in passages).items():
            if n > 1:
                problems.append(f"several passages share the same {field}: {value[:40]!r}")

    # Text should get longer as the level goes up (a coarse difficulty check).
    averages = []
    for level in levels:
        counts = [p["word_count"] for p in passages if p["level"] == level]
        if counts:
            averages.append((level, sum(counts) / len(counts)))
    for (lo, avg_lo), (hi, avg_hi) in zip(averages, averages[1:], strict=False):
        if avg_hi < avg_lo:
            problems.append(f"average passage length falls from level {lo} ({avg_lo:.0f} words) "
                            f"to level {hi} ({avg_hi:.0f} words)")
    return problems


def _check_questions(passages, config) -> list[str]:
    problems = []
    s5 = config["stage5"]
    # "vocabulary_or_main_idea" means one question of either kind.
    slots = [set(t.split("_or_")) for t in s5["question_types"]]
    for passage in passages:
        questions = passage["questions"]
        pkey = passage["seed_key"]
        if len(questions) != s5["questions"]:
            problems.append(f"passage {pkey}: {len(questions)} questions, config wants "
                            f"{s5['questions']}")
        for slot in slots:
            got = sum(1 for q in questions if q["type"] in slot)
            if got != 1:
                problems.append(f"passage {pkey}: needs exactly 1 question of type "
                                f"{'/'.join(sorted(slot))}, found {got}")
        covered = set().union(*slots)
        for q in questions:
            if q["type"] not in covered:
                problems.append(f"question {q['seed_key']}: unknown type {q['type']!r}")
            options = q["options"]
            ids = [o["id"] for o in options]
            texts = [o["text"].strip().lower() for o in options]
            if len(options) < 2:
                problems.append(f"question {q['seed_key']}: needs at least 2 options")
            if len(set(ids)) != len(ids):
                problems.append(f"question {q['seed_key']}: duplicate option ids")
            if len(set(texts)) != len(texts):
                problems.append(f"question {q['seed_key']}: duplicate option texts")
            if sum(1 for i in ids if i == q["correct_option"]) != 1:
                problems.append(f"question {q['seed_key']}: correct_option "
                                f"{q['correct_option']!r} must match exactly one option")
            if not q["question"].strip():
                problems.append(f"question {q['seed_key']}: empty question text")
    return problems


def _check_wording(items, passages) -> list[str]:
    problems = []
    for label, rows in (("item", items), ("passage", passages)):
        for row in rows:
            for text in _strings(row):
                match = DIAGNOSTIC_WORDS.search(text)
                if match:
                    problems.append(f"{label} {row['seed_key']}: diagnostic wording "
                                    f"({match.group(0)!r}) in {text[:40]!r}")
    return problems


def validate_seed(
    items: list[dict], passages: list[dict], config: dict, *,
    real_words: Collection[str] | None = None,
) -> list[str]:
    """Return a list of problems (empty means the seed content is valid).

    `real_words` is an optional lower-case English word list; when given, nonwords are also
    checked against it. The tests pass one in; the loader does not need it.
    """
    return [
        *_check_unique_keys(items, passages),
        *_check_item_counts(items, config),
        *_check_item_fields(items, config),
        *_check_duplicates_and_words(items, passages, config, real_words),
        *_check_passages(passages, config),
        *_check_questions(passages, config),
        *_check_wording(items, passages),
    ]


def main() -> int:
    from app.config import get_config

    items, passages = load_seed_data()
    problems = validate_seed(items, passages, get_config())
    if problems:
        print(f"{len(problems)} problem(s) in the seed content:")
        for problem in problems:
            print(f" - {problem}")
        return 1
    questions = sum(len(p["questions"]) for p in passages)
    print(f"Seed content is valid: {len(items)} items, {len(passages)} passages, "
          f"{questions} questions.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
