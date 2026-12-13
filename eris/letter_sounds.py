"""The sound each letter or letter group is expected to make (1C, letter-sound knowledge).

Its own module, with no imports, so the backend can check its 1C items against it without
loading the speech models (eris_assessment.scorers does, at import). A 1C item whose letters are
not here cannot be scored: the scorer raises, so seed validation refuses such an item.
"""
from __future__ import annotations  # modern annotations stay valid on setup.py's Python 3.8+

LETTER_SOUNDS = {
    # Single letters - common sounds
    "a": "æ", "b": "b", "c": "k", "d": "d", "e": "ɛ", "f": "f", "g": "g", "h": "h",
    "i": "ɪ", "j": "dʒ", "k": "k", "l": "l", "m": "m", "n": "n", "o": "ɑ", "p": "p",
    "q": "k", "r": "r", "s": "s", "t": "t", "u": "ʌ", "v": "v", "w": "w", "x": "ks",
    "y": "j", "z": "z",

    # Common digraphs
    "sh": "ʃ", "ch": "ʧ", "th": "θ", "ph": "f", "wh": "w",
    "ng": "ŋ", "ck": "k", "qu": "kw",

    # Vowel combinations
    "ee": "i", "oo": "u", "ai": "eɪ", "ay": "eɪ", "ea": "i",
    "oa": "oʊ", "ow": "aʊ", "ou": "aʊ", "oi": "ɔɪ", "oy": "ɔɪ",
    "ar": "ɑr", "er": "ər", "ir": "ɜr", "or": "ɔr", "ur": "ɜr",

    # Other common patterns
    "tion": "ʃən", "sion": "ʒən", "ture": "ʧər",
}


def heard_the_sound(heard: list[str], sound: list[str], vowels: set[str] | frozenset[str],
                    max_vowels_before: int, max_vowels_after: int) -> bool:
    """Whether the child said the letter's sound: the sound, with at most max_vowels_before
    vowels before it and max_vowels_after after it, and no other consonant.

    A vowel around the sound is accepted: children (and accents) add one, and a letter name keeps
    the sound ("em" for m, "tee" or "tuh" for t, "ess" for s). Another consonant makes it a word
    ("moon", "mat" for m) or a different sound ("ch" for sh), so it is wrong.

    heard: every phone the model heard, in order. sound: the letter's phones (both canonical).
    Saying the sound twice in a row ("m m") counts as saying it once.
    """
    if not sound:
        return False
    collapsed: list[str] = []
    for phone in heard:
        if not collapsed or collapsed[-1] != phone:
            collapsed.append(phone)
    n = len(sound)
    at = next((i for i in range(len(collapsed) - n + 1) if collapsed[i:i + n] == sound), None)
    if at is None:
        return False
    before, after = collapsed[:at], collapsed[at + n:]
    while after[:n] == sound:   # the whole sound again: "sh sh"
        after = after[n:]
    return (len(before) <= max_vowels_before and len(after) <= max_vowels_after
            and all(phone in vowels for phone in before + after))
