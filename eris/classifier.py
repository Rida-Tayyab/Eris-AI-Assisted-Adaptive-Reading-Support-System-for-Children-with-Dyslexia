"""
pasketti_classifier.py — confidence-aware error classification for Pasketti + eSpeak.

Fixes the exact issue you hit: raw eSpeak citation IPA used as ground truth makes every
normal connected-speech reduction (a->ə, to->tə, d-deletion, flapping, cot-caught) look
like a near-zero-confidence "error", which is useless for ERIS.

Implements BOTH recommendations, combined:
  (a) STATIC_REDUCTIONS / VOWEL_MERGERS  - known, dialect-general reductions are
      reclassified before scoring ever runs. Deterministic, auditable, extend freely.
  (b) confidence-based fallback - for anything NOT in the static tables: if the expected
      phone's probability is low AND the model's top predicted phone's probability is
      high AND the pair is plausibly a vowel-centering/reduction (not a random phoneme
      swap), label it "expected_reduction_low_confidence" instead of an error candidate.
      Genuine errors should NOT have a confidently-predicted-but-different phone that
      also happens to be a schwa/centralized vowel or a known lenition target - a child
      substituting e.g. /t/->/k/ will not satisfy this filter and still gets flagged.

Nothing is silently dropped: every expected phone keeps its raw scores, and the
reclassification reason is recorded next to it, exactly like eris_fixes' tolerance
tables already do for word-level weak forms.
"""
from dataclasses import dataclass, field

# ----------------------------------------------------------------------- visual reversal patterns
# Grapheme pairs commonly confused due to visual similarity (mirror images, rotations).
# IMPORTANT: These are LETTER pairs, not phone pairs.
# Phone /b/↔/d/ substitution alone is NOT proof of visual reversal - that could be phonological.
# We need ORTHOGRAPHIC evidence (letter patterns in written form).
VISUAL_REVERSAL_LETTER_PAIRS = {
    # Letter reversals (mirror images)
    ("b", "d"), ("d", "b"),
    ("p", "q"), ("q", "p"),
}

# Known word pairs where reversal is orthographically plausible.
# NOTE: These are CANDIDATES, not automatic proof of visual processing errors.
# was→saw could also be ordinary substitution or ASR error.
VISUAL_REVERSAL_WORD_PAIRS = {
    ("was", "saw"), ("saw", "was"),
    ("on", "no"), ("no", "on"),
}

# ----------------------------------------------------------------------- predicted-side canonicalization
# `expected` phones already go through eris_fixes.canon_phones (ɹ->r, ɫ->l, etc.) before reaching
# this module. Pasketti's own decoded phone never did - it's read straight off the model's vocab.
# That mismatch alone caused the single biggest false-positive category on the LibriSpeech smoke
# test (r->ɹ, ~20% of all remaining candidate errors). canon_single() applies the SAME single-symbol
# half of that mapping to one predicted phone at a time (it deliberately skips the two-character
# expansions ʧ->tʃ, ʤ->dʒ, ɚ->ər, ɝ->ɜr - those would turn one predicted phone into two and break
# the one-predicted-phone-per-expected-slot alignment; they're handled as NOTATION_EQUIVALENTS below
# instead). Call this on `predicted` BEFORE building the comparison rows passed to classify_recording.
_SINGLE_CHAR_CANON = {"ɡ": "g", "ɹ": "r", "ɻ": "r", "ɾ": "t", "ɫ": "l", "ᵻ": "ɪ", "ᵿ": "ʊ", "ɐ": "ə"}

# Non-phone tokens in Pasketti's CTC vocab. "|" is the word-delimiter and U+0361 is the affricate
# tie-bar. If either is the top token over an expected phone's span, the model emitted NO phone
# there - that is a blank/deletion, not a substitution (they showed up as fake "i -> |", "l -> ͡").
BLANK = "<blank>"
_SPECIAL_TOKENS = {"|", "\u0361", "<pad>", "<unk>", "<s>", "</s>", ""}


def canon_single(phone: str) -> str:
    if phone in _SPECIAL_TOKENS:
        return BLANK
    return _SINGLE_CHAR_CANON.get(phone, phone)


# ----------------------------------------------------------------------- phone classes
VOWELS = set("iɪeɛæaɑɒɔoʊuʌəɜɐɚɝ")
CENTRAL_VOWELS = set("əɐɚɜ")          # schwa-family: the landing spot for reduction

# (expected, observed) pairs that are reductions of an unstressed vowel to schwa/ɐ-family,
# regardless of which word they occur in. Both sides already pass through canon_phones.
VOWEL_MERGERS = {
    ("ɐ", "ə"), ("ə", "ɐ"),            # eSpeak's unstressed-a vs model's schwa
    ("ɔ", "ɑ"), ("ɑ", "ɔ"),            # cot-caught merger (GenAm)
    ("ɜ", "ə"), ("ə", "ɜ"),            # r-coloured vowel notation difference
    ("ʊ", "u"), ("u", "ʊ"),            # lax/tense high back vowel, common in casual speech
    ("ə", "ɪ"), ("ɪ", "ə"),            # weak-vowel merger: -en/-ent/-ness/-less/-ate (given, violent, restless);
                                       # seen 9x on correct LibriSpeech, always an unstressed syllable
}

# Pure notation/inventory-granularity artifacts, confirmed from the LibriSpeech smoke test
# (correct adult speech still showed these at double-digit counts). Added ONLY for pairs that
# are not a documented phonological-error category in reading/articulation screening - i.e.
# nothing here is also something a child with a reading difficulty would plausibly do wrong.
# r/ɚ: Pasketti's CTC vocab has a single r-coloured-schwa class; eSpeak/alignment expects the
#      same sound as two phones (ə then r). Both expected phones landing on predicted "ɚ" means
#      the r-colouring IS present, just not segmented the way the aligner wants it segmented.
# ɪ/i, ɔ/o: tense/lax and diphthongization notation variants, not a scored substitution category.
NOTATION_EQUIVALENTS = {
    ("ə", "ɚ"), ("r", "ɚ"), ("ɚ", "r"),     # ɚ->r seen 8x on correct speech: r-colouring present, vowel not segmented
    ("ɪ", "i"), ("i", "ɪ"),
    ("ɔ", "o"), ("o", "ɔ"),
}

# NOT added, even though frequent on correct adult speech, because the SAME pair is a documented
# phonological-error category in children (affrication/stopping of fricatives, final-consonant
# deletion, th-devoicing, nasal place assimilation) - exactly what ERIS needs to still catch:
#   ʃ->ʧ, ʒ->ʤ   (affrication)        t/d/r/l -> <blank>   (final consonant deletion)
#   ð->θ          (th-devoicing)        ŋ->n                (nasal assimilation)
# These stay as error_candidate until you can check, on real child reading-error data, whether
# the rate is a model/representation artifact or genuine signal. Revisit per-pair, not in bulk.

# phone-level deletions that are normal articulatory lenition, not reading errors.
# key = expected phone, value = set of phones it commonly deletes/weakens next to
# (checked against the deleted phone's position neighbours by the caller).
# FOLLOW-UP (not yet fixed): like CONSONANT_LENITIONS before its fix, this table is applied
# with NO context - e.g. any æ->ə is tolerated in any word, stressed or not, although the
# justification below is unstressed function-word reduction. Same class of flaw; review it.
WEAK_FORM_VOWELS = {
    "æ": {"ə", "ɐ"},   # function-word "a", "and", "that" unstressed
    "ʌ": {"ə"},        # "but", "the" stressed-vowel reduction
    "ɪ": {"ə"},        # "it", "is", final -ing
    "e": {"ə", "ɪ"},   # weak "the" -> /ðə/ or /ði/
    "o": {"ə", "ʊ"},
}

# expected consonant -> observed phone that a /t/ or /d/ FLAP can be heard as. Flapping
# (ladder~latter, water, "got it") neutralizes d/t, but ONLY between vowel sounds - so this
# table is applied only when (1) flap tolerance is enabled AND (2) _is_flap_context() holds.
# Anywhere else (word-initial, after a consonant, utterance-final or before a consonant)
# t<->d is a genuine voicing substitution - e.g. "cat" read as "cad" - and stays an
# error_candidate.
# (1) is OFF by default: flapping is a North American English feature, not a feature of the
# South Asian English ERIS's target readers are expected to speak, so tolerating it by
# default would hide a real error for exactly those children. Controlled by
# assessment_config.json -> error_signals.enable_flap_tolerance (read by phone_branch).
# NOT VALIDATED: these reduction tables were tuned on a LibriSpeech correct-ADULT-speech
# smoke test, and the intervocalic restriction has not been re-checked against it (or
# against any child speech). Re-run that smoke test before presenting this rule as
# validated.
CONSONANT_LENITIONS = {
    "d": {"t"},   # flapped /d/ (ladder) can surface as the "t" token (ɾ canonicalizes to t)
    "t": {"d"},   # flapped /t/ (water) can land as voiced, depending on tokenizer
}
# Sounds a flap can follow: any vowel, or r ("party", "border").
FLAP_PRECEDERS = VOWELS | {"r"}


def _is_flap_context(prev_expected: str, next_expected: str) -> bool:
    """True if a /t/ or /d/ sits between vowel sounds, where it can be flapped.
    prev_expected is the previous phone in the SAME word ("" = word-initial, never a flap);
    next_expected crosses word boundaries ("cat is" flaps, "cat." and "cat sat" do not).
    Both are canonicalized first - phone_branch passes raw vocab tokens (e.g. ɹ for r)."""
    return (canon_single(prev_expected) in FLAP_PRECEDERS
            and canon_single(next_expected) in VOWELS)

# Connected-speech elision of a word-final /t/ or /d/ before a consonant-initial next word
# ("last night", "and the", "friend came"). Needs context, so it is NOT a blanket t/d->blank rule:
# the same deletion before a vowel or at the end of the utterance is still an error_candidate
# (final-consonant deletion is a real child process). Only fires when the caller supplies
# is_word_final / next_expected on the comparison row.
CONSONANTS = set("pbtdkgfvθðszʃʒʧʤhmnŋlrwj")
ELIDABLE_FINAL_STOPS = {"t", "d"}
OFFGLIDES = {"ɪ", "ʊ"}
SYLLABIC_NEXT = {"l", "n", "m"}

# low/high probability thresholds for the confidence-based fallback (rule b)
LOW_EXPECTED_PROB = 0.05
HIGH_PREDICTED_PROB = 0.60


# ----------------------------------------------------------------------- reference-side fixes
# Most leftover "errors" on correct adult speech turned out to be the REFERENCE not matching how
# Pasketti segments sound, not model mistakes:
#   t+ʃ / d+ʒ : eSpeak/canon_phones expand affricates into two phones, Pasketti has one token (ʧ, ʤ).
#               Every one of the "ʃ->ʧ" words seen (french, which, much, such, future, picture,
#               chest, watched, ...) contains /tʃ/. Merging them keeps real ʃ words ("ship") scoreable.
#   ə+r       : r-coloured schwa (suffered, matters, over) is one Pasketti token, ɚ.
#   ɜ, a      : not in Pasketti's vocab, so those expected phones were silently dropped from the
#               alignment targets (bird, her, flower, my ...). Mapped to the nearest vocab symbol.
_REF_MAP = {"ɜ": "ɚ", "ɝ": "ɚ", "a": "ɑ"}


def refine_reference_phones(phones):
    ph = [_REF_MAP.get(p, p) for p in phones]
    out, i = [], 0
    while i < len(ph):
        nxt = ph[i + 1] if i + 1 < len(ph) else None
        if ph[i] == "t" and nxt == "ʃ":
            out.append("ʧ"); i += 2
        elif ph[i] == "d" and nxt == "ʒ":
            out.append("ʤ"); i += 2
        elif ph[i] == "ə" and nxt == "r" and (i + 2 >= len(ph) or ph[i + 2] not in VOWELS):
            out.append("ɚ"); i += 2
        elif ph[i] == "r" and out and out[-1] == "ɚ":
            i += 1
        else:
            out.append(ph[i]); i += 1
    return out


NOT_PHONES = {"|", "ː", "\u0303", "\u0361"}   # word boundary, length mark, nasal and tie marks


def heard_phones(frame_ids, id_to_token, blank_id) -> list[str]:
    """The phones the model heard, in order, whatever was expected: the best token of each frame,
    with repeats and blanks collapsed (greedy CTC decoding), canonicalised like expected phones."""
    heard, prev = [], None
    for tid in (int(t) for t in frame_ids):
        if tid != prev and tid != blank_id:
            phone = canon_single(id_to_token[tid])
            if phone and phone != BLANK and phone not in NOT_PHONES:
                heard.append(phone)
        prev = tid
    return heard


def raw_reference_phones(raw: str) -> list[str]:
    """The expected phones of a raw IPA string (a 1C letter sound such as "ʃ" or "ʃən"), one per
    symbol, canonicalised and refined exactly as eSpeak's phones are. eSpeak is not used: it reads
    "m" as the letter name /ɛm/ and turns "ʃ" into nothing."""
    return refine_reference_phones([canon_single(c) for c in raw if not c.isspace()])


# Function words are read in strong OR weak form depending on the reader ("a" = /eɪ/ or /ə/,
# "to" = /tuː/ or /tə/); eSpeak's isolated citation form for "a" is the letter name /eɪ/, whose
# off-glide the model never hears. Phone-level mismatches inside these words are not reported as
# candidate errors (scores kept); a skipped/replaced function word is a word-level event for the
# ASR branch. Trade-off: a child's genuine phone error inside one of these words is not flagged.
FUNCTION_WORDS = {"a", "an", "the", "to", "of", "and", "in", "on", "at", "for", "or", "as", "but", "is", "was"}


@dataclass
class PhoneEvent:
    word: str
    word_index: int
    expected_phone: str
    predicted_phone: str          # model's top-1 phone over the aligned frame span
    expected_prob: float          # probability mass the model gave the EXPECTED phone
    predicted_prob: float         # probability mass the model gave its OWN top phone
    start: float
    end: float
    category: str = "error_candidate"     # error_candidate | expected_reduction | tolerated_equivalent
    reason: str = ""
    review: bool = True                    # True = send to human/intervention review
    is_word_final: bool = False            # expected phone is the last phone of its word
    next_expected: str = ""                # next expected phone in the passage ("" = end of utterance)
    prev_expected: str = ""                # previous expected phone in the SAME word ("" = word-initial)


def phones_all_said(events) -> bool:
    """True when sounds were heard and none of them is an error_candidate: every expected sound
    was said, as itself or as a known, accepted variant (match, tolerated_equivalent, any
    expected_reduction, function_word_variation). Takes phone events as dicts, as the phone
    branch reports them. 1B (saying a word's sounds) is scored with it."""
    events = list(events)
    return bool(events) and all(e["category"] != "error_candidate" for e in events)


def _is_plausible_reduction(expected: str, predicted: str, flap_allowed: bool = False) -> bool:
    """Rule (b): is (expected -> predicted) a phonetically sane reduction, not a random swap?
    flap_allowed: t<->d only counts as plausible when the caller has established flap
    tolerance is enabled AND the phone is in flap context - otherwise a CONFIDENT "cat" ->
    "cad" would be excused here even after rule (a) stopped excusing it."""
    if expected == predicted:
        return True
    if (expected, predicted) in VOWEL_MERGERS:
        return True
    if expected in VOWELS and predicted in VOWELS:
        # any vowel centralizing toward schwa-family counts as plausible reduction
        if predicted in CENTRAL_VOWELS:
            return True
    if flap_allowed and predicted in CONSONANT_LENITIONS.get(expected, set()):
        return True
    return False


def classify_phone(word, word_index, expected_phone, predicted_phone,
                    expected_prob, predicted_prob, start, end,
                    is_word_final=False, next_expected="", prev_expected="",
                    enable_flap_tolerance=False) -> PhoneEvent:
    """enable_flap_tolerance: tolerate t<->d in intervocalic (flap) context - see
    CONSONANT_LENITIONS. Default False; the live value comes from assessment_config.json
    (error_signals.enable_flap_tolerance)."""
    ev = PhoneEvent(word, word_index, expected_phone, predicted_phone,
                     float(expected_prob), float(predicted_prob), start, end,
                     is_word_final=bool(is_word_final), next_expected=next_expected or "",
                     prev_expected=prev_expected or "")
    flap_allowed = bool(enable_flap_tolerance) and _is_flap_context(
        ev.prev_expected, ev.next_expected
    )

    if expected_phone == predicted_phone:
        ev.category, ev.reason, ev.review = "match", "top_prediction_equals_expected", False
        return ev

    # (a) static reduction/merger tables - deterministic, no probability check needed
    if (expected_phone, predicted_phone) in VOWEL_MERGERS:
        ev.category, ev.reason, ev.review = "tolerated_equivalent", "known_vowel_merger_or_notation", False
        return ev
    if (expected_phone, predicted_phone) in NOTATION_EQUIVALENTS:
        ev.category, ev.reason, ev.review = "tolerated_equivalent", "pasketti_espeak_inventory_mismatch", False
        return ev
    if predicted_phone in WEAK_FORM_VOWELS.get(expected_phone, set()):
        ev.category, ev.reason, ev.review = "expected_reduction", "known_weak_form_vowel", False
        return ev
    if flap_allowed and predicted_phone in CONSONANT_LENITIONS.get(expected_phone, set()):
        ev.category, ev.reason, ev.review = "expected_reduction", "intervocalic_flap", False
        return ev

    if (predicted_phone == BLANK and expected_phone in ELIDABLE_FINAL_STOPS
            and is_word_final and next_expected in CONSONANTS):
        ev.category, ev.reason, ev.review = "expected_reduction", "connected_speech_final_stop_elision", False
        return ev

    # diphthong off-glide (no/old/over/hotel/both/our: oʊ, aʊɚ): the ɪ/ʊ after a vowel is not
    # emitted as its own CTC spike. 11 of 13 "ʊ->blank" rows on correct speech were exactly this;
    # the other two (during, security) had ʊ after a consonant and are NOT covered.
    if (predicted_phone == BLANK and expected_phone in OFFGLIDES and prev_expected in VOWELS):
        ev.category, ev.reason, ev.review = "expected_reduction", "diphthong_offglide_not_emitted", False
        return ev
    # syllabic consonant (little, table, candles, real, suddenly): schwa absorbed into l/n/m.
    if (predicted_phone == BLANK and expected_phone == "ə" and next_expected in SYLLABIC_NEXT):
        ev.category, ev.reason, ev.review = "expected_reduction", "syllabic_consonant_schwa_absorption", False
        return ev

    if word.lower().strip("'.,!?") in FUNCTION_WORDS:
        ev.category, ev.reason, ev.review = "function_word_variation", "function_word_strong_or_weak_form", False
        return ev

    # (b) confidence-based fallback for anything not already covered
    if (expected_prob < LOW_EXPECTED_PROB and predicted_prob > HIGH_PREDICTED_PROB
            and _is_plausible_reduction(expected_phone, predicted_phone, flap_allowed)):
        ev.category = "expected_reduction_low_confidence"
        ev.reason = (f"expected_prob={expected_prob:.4f} (near-zero) but model confidently "
                     f"({predicted_prob:.2f}) predicts a phonetically plausible reduction")
        ev.review = False
        return ev

    # otherwise: a genuine candidate error, still only a candidate for human/intervention review
    ev.category = "error_candidate"
    ev.reason = "no_reduction_rule_matched"
    ev.review = True
    return ev


# ----------------------------------------------------------------------- visual reversal detection
def detect_visual_reversal(expected_word, heard_word, phone_evidence=None, has_interaction_data=False):
    """
    Conservative visual reversal detector.
    
    CRITICAL DISTINCTION:
    - Visual reversal = letter confusion (b/d on page) due to visual processing
    - Phonological /b/↔/d/ = sound confusion in speech
    
    These are DIFFERENT cognitive processes. Phone substitution alone is NOT proof of visual reversal.
    We need ORTHOGRAPHIC evidence (letter patterns).
    
    Args:
        expected_word: reference word
        heard_word: recognized word (or None)
        phone_evidence: optional list of phone-level candidate errors for this word
        has_interaction_data: whether we have explicit letter selection/tap data (future)
    
    Returns:
        (is_candidate: bool, confidence: str, reason: str)
        confidence: "candidate" (always requires review) | "none"
        
    NOTE: We never return "high" confidence without explicit interaction data.
          Even known pairs like was→saw could be ordinary substitution or ASR error.
    """
    if not heard_word or not expected_word:
        return (False, "none", "missing_word")
    
    exp_lower = expected_word.lower().strip("'.,!?")
    heard_lower = heard_word.lower().strip("'.,!?")
    
    if exp_lower == heard_lower:
        return (False, "none", "words_match")
    
    # Future: If we have explicit interaction data (letter tap coordinates, etc.)
    # that shows incorrect b/d/p/q selection, that would be strong evidence.
    # For now, we only have orthographic + ASR evidence.
    if has_interaction_data:
        # Would check explicit letter selection here
        pass
    
    # Known word-level reversal pairs (was/saw, on/no)
    # These are CANDIDATES, not proof - still requires review
    if (exp_lower, heard_lower) in VISUAL_REVERSAL_WORD_PAIRS:
        return (True, "candidate", 
                f"known_reversal_pattern_{exp_lower}↔{heard_lower}_requires_review")
    
    # Single-letter difference at a known reversal pair position
    if len(exp_lower) == len(heard_lower):
        diffs = [(i, e, h) for i, (e, h) in enumerate(zip(exp_lower, heard_lower)) if e != h]
        
        if len(diffs) == 1:
            pos, e_ch, h_ch = diffs[0]
            if (e_ch, h_ch) in VISUAL_REVERSAL_LETTER_PAIRS:
                # Single letter b→d, d→b, p→q, or q→p
                # This is a candidate, but phone evidence doesn't upgrade confidence
                # (phone /b/→/d/ could be phonological, not visual)
                return (True, "candidate",
                        f"single_letter_{e_ch}→{h_ch}_at_position_{pos}_requires_review")
    
    return (False, "none", "no_reversal_pattern_detected")


# ----------------------------------------------------------------------- whole-word guessing detection  
def detect_whole_word_guessing(expected_word, heard_word, phone_events, cfg):
    """
    Conservative whole-word guessing detector.
    
    Definition: Child guesses word from visual features (first letter, length)
                without phonological decoding.
    
    Requires ALL of:
    1. Reliable word-level ASR (expected and recognized words available)
    2. Orthographic similarity meeting configured criterion
    3. Reliable phone-level evidence available
    4. Low proportion of correctly decoded phones (below threshold)
    5. No clear evidence of initial phonological decoding
    
    Args:
        expected_word: reference word
        heard_word: recognized word  
        phone_events: list of phone-level events for this word (from phone_branch)
                     Must have reliable alignment to be usable
        cfg: configuration dict with guessing thresholds
    
    Returns:
        (is_candidate: bool, confidence: str, reason: str)
        confidence: "candidate" (always requires review) | "none"
        
    NOTE: Guessing detection always requires review because:
          - Missing evidence ≠ no decoding
          - Low confidence alignment ≠ failed decoding  
          - Child may sub-vocalize without detectable audio
    """
    if not heard_word or not expected_word:
        return (False, "none", "missing_word")
    
    exp_lower = expected_word.lower().strip("'.,!?")
    heard_lower = heard_word.lower().strip("'.,!?")
    
    if exp_lower == heard_lower:
        return (False, "none", "words_match")
    
    # Step 1: Check orthographic similarity (configurable criterion)
    same_first_letter = (exp_lower and heard_lower and exp_lower[0] == heard_lower[0])
    length_diff = abs(len(exp_lower) - len(heard_lower))
    similar_length = length_diff <= cfg.get("guessing_length_tolerance", 2)
    
    # Require BOTH for strong orthographic similarity
    if not (same_first_letter and similar_length):
        return (False, "none", "insufficient_orthographic_similarity_need_both_first_letter_and_length")
    
    # Step 2: Check phone-level evidence availability and reliability
    if not phone_events:
        # Critical: without phone evidence, we CANNOT confirm guessing
        # Missing evidence ≠ no decoding occurred
        return (False, "none", "no_phone_evidence_cannot_confirm_guessing")
    
    # Check phone alignment reliability
    # If phone branch was unreliable (many low-confidence events), can't use it
    reliable_phone_events = [pe for pe in phone_events 
                            if pe.get("category") not in ["error_candidate"] 
                            or pe.get("expected_prob", 0) >= 0.05]  # LOW_EXPECTED_PROB threshold
    
    if len(reliable_phone_events) < len(phone_events) * 0.5:
        # More than half of phone events are unreliable
        return (False, "none", "phone_alignment_too_unreliable_to_assess_decoding")
    
    # Step 3: Count correctly decoded phones
    correct_phones = sum(1 for pe in phone_events if pe.get("category") == "match")
    total_expected = len(phone_events)
    
    if total_expected == 0:
        return (False, "none", "no_phones_to_assess")
    
    correct_ratio = correct_phones / total_expected
    
    # Step 4: Apply decoding thresholds
    # Define explicit confidence bands (resolving the 20-30% gap)
    max_correct_ratio = cfg.get("guessing_max_correct_ratio", 0.5)
    
    if correct_ratio >= max_correct_ratio:
        # Too many phones decoded correctly
        return (False, "none", 
                f"too_many_phones_decoded_{correct_phones}/{total_expected}_ratio_{correct_ratio:.2f}_threshold_{max_correct_ratio}")
    
    # Step 5: Check initial phones (evidence of beginning to sound out)
    initial_phones = phone_events[:min(3, total_expected)]
    initial_correct = sum(1 for pe in initial_phones if pe.get("category") == "match")
    
    if initial_correct >= 2:
        # First 2+ phones decoded correctly → clear phonological processing
        return (False, "none", 
                f"initial_phones_decoded_{initial_correct}_of_{min(3, total_expected)}_suggests_phonological_not_guessing")
    
    # Positive classification: all criteria met
    # Always return "candidate" confidence (never "high" or "medium")
    # because we cannot prove absence of decoding
    return (True, "candidate",
            f"orthographic_similarity_with_low_decoding_{correct_phones}/{total_expected}_ratio_{correct_ratio:.2f}_requires_review")


# ----------------------------------------------------------------------- phone-level classification
def classify_recording(comparison_rows, enable_flap_tolerance=False):
    """comparison_rows: list of dicts with word, word_index, expected, predicted,
    expected_probability, predicted_probability, start, end (your existing `comparison` list
    from the pasketti-testin notebook, cells 15-16, renamed to these keys).
    enable_flap_tolerance: passed to classify_phone() - see CONSONANT_LENITIONS. Default False.
    Returns the ERIS interface-contract JSON (see eris_fixes.py docstring / roadmap doc)."""
    events = [
        classify_phone(r["word"], r["word_index"], r["expected"], r["predicted"],
                       r["expected_probability"], r["predicted_probability"],
                       r["start"], r["end"],
                       is_word_final=r.get("is_word_final", False),
                       next_expected=r.get("next_expected", ""),
                       prev_expected=r.get("prev_expected", ""),
                       enable_flap_tolerance=enable_flap_tolerance)
        for r in comparison_rows
    ]
    candidate_errors = [
        {"type": "phonological_omission" if e.predicted_phone == BLANK else "phonological_substitution",
         "word": e.word, "word_index": e.word_index,
         "expected": e.expected_phone, "observed": None if e.predicted_phone == BLANK else e.predicted_phone,
         "expected_confidence": round(e.expected_prob, 4),
         "observed_confidence": round(e.predicted_prob, 4),
         "start": e.start, "end": e.end, "review_required": e.review}
        for e in events if e.category == "error_candidate"
    ]
    by_category = {}
    for e in events:
        by_category.setdefault(e.category, 0)
        by_category[e.category] += 1
    return {
        "phone_events": [e.__dict__ for e in events],
        "candidate_errors": candidate_errors,
        "summary": {
            "total_expected_phones": len(events),
            "counts_by_category": by_category,
            "error_rate_raw": round(sum(e.category != "match" for e in events) / max(1, len(events)), 4),
            "error_rate_after_reduction_handling": round(len(candidate_errors) / max(1, len(events)), 4),
        },
    }
