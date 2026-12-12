"""The sound each letter or letter group is expected to make (1C, letter-sound knowledge).

Its own module, with no imports, so the backend can check its 1C items against it without
loading the speech models (eris_assessment.scorers does, at import). A 1C item whose letters are
not here cannot be scored: the scorer raises, so seed validation refuses such an item.
"""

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
