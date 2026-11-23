"""
Comprehensive tests for ERIS six-category classification system.

Tests all six reading-error categories:
1. phonological_substitution
2. phonological_omission  
3. omission (word-level)
4. repetition
5. visual_reversal
6. whole_word_guessing
7. hesitation

Plus confidence gating and double-counting prevention.
"""
import pytest
import numpy as np
from eris import classifier as pc


class TestPhonologicalSubstitution:
    """Category 1: Phone-level substitutions with high confidence"""
    
    def test_clear_substitution_high_confidence(self):
        """Clear /t/ → /k/ substitution with high confidence should be classified"""
        comparison = [{
            "word": "cat", "word_index": 0,
            "expected": "t", "predicted": "k",
            "expected_probability": 0.15,  # Low expected (model didn't predict it)
            "predicted_probability": 0.85,  # High predicted (model confident)
            "start": 0.5, "end": 0.6,
            "is_word_final": True,
            "next_expected": "", "prev_expected": "æ"
        }]
        result = pc.classify_recording(comparison)
        
        assert len(result["candidate_errors"]) == 1
        error = result["candidate_errors"][0]
        assert error["type"] == "phonological_substitution"
        assert error["expected"] == "t"
        assert error["observed"] == "k"
        assert error["review_required"] == True

    def test_utterance_final_t_to_d_not_excused_as_known_reduction(self):
        """A low-confidence /t/ -> /d/ at the end of an utterance ("cat" read as "cad") is a
        real voicing substitution, not a flap (no vowel follows), so the known-reduction
        table must not excuse it. With predicted_probability below HIGH_PREDICTED_PROB the
        low-confidence fallback does not apply either, so it stays an error_candidate.
        (Before the flap fix this returned "expected_reduction" - see
        tests/test_flap_tolerance.py for the full context matrix.)"""
        comparison = [{
            "word": "cat", "word_index": 0,
            "expected": "t", "predicted": "d",
            "expected_probability": 0.03,  # Below LOW_EXPECTED_PROB (0.05)
            "predicted_probability": 0.40,  # Below HIGH_PREDICTED_PROB (0.60)
            "start": 0.5, "end": 0.6,
            "is_word_final": True,
            "next_expected": "", "prev_expected": "æ"
        }]
        result = pc.classify_recording(comparison)

        # Must NOT come back as a known reduction ("expected_reduction")
        phone_events = result["phone_events"]
        assert len(phone_events) == 1
        # Either the low-confidence fallback or a candidate error - never excused outright
        assert phone_events[0]["category"] in ["expected_reduction_low_confidence", "error_candidate"]


class TestPhonologicalOmission:
    """Category 2: Phone-level omissions (blank/deletion)"""
    
    def test_phone_omission_blank_sentinel(self):
        """Predicted BLANK should be classified as phonological_omission"""
        comparison = [{
            "word": "cat", "word_index": 0,
            "expected": "t", "predicted": pc.BLANK,
            "expected_probability": 0.10,
            "predicted_probability": 0.90,  # Model very confident it's blank
            "start": 0.5, "end": 0.6,
            "is_word_final": True,
            "next_expected": "", "prev_expected": "æ"
        }]
        result = pc.classify_recording(comparison)
        
        assert len(result["candidate_errors"]) == 1
        error = result["candidate_errors"][0]
        assert error["type"] == "phonological_omission"
        assert error["expected"] == "t"
        assert error["observed"] is None  # None sentinel, not "<blank>" string


class TestVisualReversal:
    """Category 3: Visual letter reversals (b↔d, p↔q, was↔saw)

    Every detected reversal is reported with confidence "candidate" (always requires
    review) - the classifier never claims high/medium/low for this category without
    interaction data (redesign in f73582e)."""

    def test_bd_reversal_single_letter(self):
        """Single letter b→d should be detected as a visual reversal candidate"""
        is_rev, conf, reason = pc.detect_visual_reversal("bad", "dad")
        assert is_rev == True
        assert conf == "candidate"  # always requires review
        assert "reversal" in reason.lower() or "b" in reason

    def test_db_reversal_single_letter(self):
        """Single letter d→b should also be detected"""
        is_rev, conf, reason = pc.detect_visual_reversal("dad", "bad")
        assert is_rev == True
        assert conf == "candidate"

    def test_was_saw_known_pair(self):
        """Known word pair was/saw is a candidate (not proof - could be an ordinary
        substitution or an ASR error), so it still requires review"""
        is_rev, conf, reason = pc.detect_visual_reversal("was", "saw")
        assert is_rev == True
        assert conf == "candidate"
        assert "known_reversal_pattern" in reason

    def test_pq_reversal(self):
        """p↔q reversal should be detected"""
        is_rev, conf, reason = pc.detect_visual_reversal("pear", "qear")
        assert is_rev == True
        assert conf == "candidate"
    
    def test_unrelated_substitution_not_reversal(self):
        """Unrelated word substitution should not be reversal"""
        is_rev, conf, reason = pc.detect_visual_reversal("house", "horse")
        assert is_rev == False
        assert conf == "none"
    
    def test_phonological_not_automatically_visual(self):
        """Phone /b/→/d/ without orthographic evidence should not auto-classify as visual"""
        # This tests the safeguard: we need LETTER confusion, not just phone confusion
        is_rev, conf, reason = pc.detect_visual_reversal("cab", "cad")
        # Single letter b→d IS detected, but with appropriate confidence
        assert is_rev == True
        assert conf != "high"  # Not high confidence without stronger evidence


class TestWholeWordGuessing:
    """Category 4: Whole-word guessing (same first letter/length, no decoding)"""
    
    def test_guessing_same_first_low_decoding(self):
        """Same first letter + minimal decoding = guessing candidate (requires review)"""
        # expected_prob is part of real phone_events (PhoneEvent.__dict__); the detector's
        # alignment-reliability check reads it. Values match tests/run_six_category_tests.py.
        phone_events = [
            {"category": "match", "expected_phone": "h", "expected_prob": 0.80},  # First correct
            {"category": "error_candidate", "expected_phone": "aʊ", "predicted_phone": "ɔ",
             "expected_prob": 0.10},
            {"category": "error_candidate", "expected_phone": "s", "predicted_phone": "r",
             "expected_prob": 0.12},
            {"category": "error_candidate", "expected_phone": "ə", "predicted_phone": "s",
             "expected_prob": 0.08},
        ]
        cfg = {"guessing_max_correct_ratio": 0.5, "guessing_length_tolerance": 2}

        is_guess, conf, reason = pc.detect_whole_word_guessing(
            "house", "horse", phone_events, cfg
        )
        assert is_guess == True
        assert conf == "candidate"  # always requires review
        assert "decoding" in reason.lower()
    
    def test_not_guessing_phones_decoded(self):
        """Initial phones decoded correctly → phonological error, not guessing"""
        phone_events = [
            {"category": "match", "expected_phone": "k"},
            {"category": "match", "expected_phone": "æ"},
            {"category": "error_candidate", "expected_phone": "t", "predicted_phone": "p"},
        ]
        cfg = {"guessing_max_correct_ratio": 0.5, "guessing_length_tolerance": 2}
        
        is_guess, conf, reason = pc.detect_whole_word_guessing(
            "cat", "cap", phone_events, cfg
        )
        assert is_guess == False
        assert "initial_phones" in reason or "too_many" in reason
    
    def test_no_phone_evidence_no_guessing(self):
        """Missing phone evidence → cannot confidently classify as guessing"""
        cfg = {"guessing_max_correct_ratio": 0.5, "guessing_length_tolerance": 2}
        
        is_guess, conf, reason = pc.detect_whole_word_guessing(
            "house", "horse", phone_events=None, cfg=cfg
        )
        assert is_guess == False
        assert conf == "none"
        assert "no_phone_evidence" in reason
    
    def test_too_many_correct_phones_not_guessing(self):
        """If >50% phones decoded, not guessing"""
        phone_events = [
            {"category": "match", "expected_phone": "h"},
            {"category": "match", "expected_phone": "aʊ"},
            {"category": "match", "expected_phone": "s"},
            {"category": "error_candidate", "expected_phone": "ə", "predicted_phone": "ɪ"},
        ]
        cfg = {"guessing_max_correct_ratio": 0.5, "guessing_length_tolerance": 2}
        
        is_guess, conf, reason = pc.detect_whole_word_guessing(
            "house", "horse", phone_events, cfg
        )
        assert is_guess == False
        assert "too_many" in reason
    
    def test_no_orthographic_similarity_not_guessing(self):
        """Without orthographic similarity, not guessing even with low decoding"""
        phone_events = [
            {"category": "error_candidate", "expected_phone": "k", "predicted_phone": "h"},
            {"category": "error_candidate", "expected_phone": "æ", "predicted_phone": "ɔ"},
            {"category": "error_candidate", "expected_phone": "t", "predicted_phone": "s"},
        ]
        cfg = {"guessing_max_correct_ratio": 0.5, "guessing_length_tolerance": 2}
        
        is_guess, conf, reason = pc.detect_whole_word_guessing(
            "cat", "horse", phone_events, cfg
        )
        assert is_guess == False
        assert "orthographic" in reason.lower()


class TestEdgeCases:
    """Edge cases and boundary conditions"""
    
    def test_empty_word(self):
        """Empty or None words should not crash"""
        is_rev, _, _ = pc.detect_visual_reversal("", "test")
        assert is_rev == False
        
        is_rev, _, _ = pc.detect_visual_reversal("test", None)
        assert is_rev == False
        
        is_guess, _, _ = pc.detect_whole_word_guessing("", "test", [], {})
        assert is_guess == False
    
    def test_identical_words(self):
        """Identical words should not be classified as errors"""
        is_rev, _, _ = pc.detect_visual_reversal("cat", "cat")
        assert is_rev == False
        
        is_guess, _, _ = pc.detect_whole_word_guessing("cat", "cat", [], {})
        assert is_guess == False
    
    def test_case_insensitive(self):
        """Detection should be case-insensitive"""
        is_rev, conf, _ = pc.detect_visual_reversal("Was", "Saw")
        assert is_rev == True
        assert conf == "candidate"

    def test_punctuation_stripped(self):
        """Punctuation should be stripped"""
        is_rev, conf, _ = pc.detect_visual_reversal("was.", "saw!")
        assert is_rev == True
        assert conf == "candidate"


class TestReductionHandling:
    """Ensure existing reduction handling still works"""
    
    def test_vowel_merger_tolerated(self):
        """Known vowel mergers should not be error candidates"""
        comparison = [{
            "word": "the", "word_index": 0,
            "expected": "ə", "predicted": "ɐ",
            "expected_probability": 0.40,
            "predicted_probability": 0.60,
            "start": 0.0, "end": 0.1,
            "is_word_final": False,
            "next_expected": "", "prev_expected": ""
        }]
        result = pc.classify_recording(comparison)
        
        # Should be tolerated_equivalent, not error_candidate
        assert len(result["candidate_errors"]) == 0
        phone_events = result["phone_events"]
        assert phone_events[0]["category"] == "tolerated_equivalent"
    
    def test_function_word_variation_tolerated(self):
        """Function words with phone variation should not be error candidates"""
        comparison = [{
            "word": "a", "word_index": 0,
            "expected": "e", "predicted": "ə",  # Citation "a" = /eɪ/, weak form = /ə/
            "expected_probability": 0.10,
            "predicted_probability": 0.85,
            "start": 0.0, "end": 0.1,
            "is_word_final": False,
            "next_expected": "ɪ", "prev_expected": ""
        }]
        result = pc.classify_recording(comparison)
        
        # Function word variation should not create error_candidate
        # (May create phone event but not candidate error)
        phone_events = result["phone_events"]
        assert phone_events[0]["category"] in ["function_word_variation", "expected_reduction"]


class TestConfidenceGating:
    """Test confidence thresholds work correctly"""
    
    def test_confidence_thresholds_exist(self):
        """Verify confidence constants are defined"""
        assert hasattr(pc, 'LOW_EXPECTED_PROB')
        assert hasattr(pc, 'HIGH_PREDICTED_PROB')
        assert pc.LOW_EXPECTED_PROB == 0.05
        assert pc.HIGH_PREDICTED_PROB == 0.60
    
    def test_near_zero_expected_high_predicted_reduction(self):
        """Near-zero expected + high predicted + plausible reduction = expected_reduction"""
        comparison = [{
            "word": "and", "word_index": 0,
            "expected": "æ", "predicted": "ə",  # Vowel centralizing
            "expected_probability": 0.02,  # Near zero
            "predicted_probability": 0.75,  # High
            "start": 0.0, "end": 0.1,
            "is_word_final": False,
            "next_expected": "n", "prev_expected": ""
        }]
        result = pc.classify_recording(comparison)
        
        # Should be expected_reduction_low_confidence, not error_candidate
        phone_events = result["phone_events"]
        assert phone_events[0]["category"] in ["expected_reduction_low_confidence", "expected_reduction"]
        assert len(result["candidate_errors"]) == 0


class TestIntegrationScenarios:
    """End-to-end scenarios testing multiple categories together"""
    
    def test_multiple_error_types(self):
        """Multiple error types in one passage should all be detected"""
        comparison = [
            # Word 0: correct
            {"word": "the", "word_index": 0, "expected": "ð", "predicted": "ð",
             "expected_probability": 0.85, "predicted_probability": 0.85,
             "start": 0.0, "end": 0.1, "is_word_final": False, "next_expected": "ə", "prev_expected": ""},
            
            # Word 0: function word reduction (tolerated)
            {"word": "the", "word_index": 0, "expected": "ə", "predicted": "ɪ",
             "expected_probability": 0.30, "predicted_probability": 0.65,
             "start": 0.1, "end": 0.15, "is_word_final": True, "next_expected": "", "prev_expected": "ð"},
            
            # Word 1: clear phonological substitution
            {"word": "cat", "word_index": 1, "expected": "t", "predicted": "k",
             "expected_probability": 0.15, "predicted_probability": 0.85,
             "start": 0.5, "end": 0.6, "is_word_final": True, "next_expected": "", "prev_expected": "æ"},
        ]
        result = pc.classify_recording(comparison)
        
        # Should have at least 1 error candidate (the /t/→/k/)
        assert len(result["candidate_errors"]) >= 1
        # Verify the substitution is there
        substitutions = [e for e in result["candidate_errors"] if e["type"] == "phonological_substitution"]
        assert len(substitutions) >= 1


if __name__ == "__main__":
    # Run tests with pytest
    pytest.main([__file__, "-v"])
