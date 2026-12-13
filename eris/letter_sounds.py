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


def said_only_the_sound(heard: list[str], sound: list[str], vowels_after: set[str] | frozenset[str],
                        max_vowels_after: int) -> bool:
    """Whether the child said the letter's sound and nothing else: the sound first, then at most
    max_vowels_after of the short vowels in vowels_after ("tuh" for t). A letter name ("em",
    "tee", "ess") or a word ("moon") has other sounds before or after it, so it is not the sound.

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
    if collapsed[:n] != sound:
        return False
    rest = collapsed[n:]
    while rest[:n] == sound:   # the whole sound again: "sh sh"
        rest = rest[n:]
    return len(rest) <= max_vowels_after and all(phone in vowels_after for phone in rest)
