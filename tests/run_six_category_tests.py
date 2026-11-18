"""
Simple test runner for six-category classification (no pytest dependency).
"""
import sys
sys.path.insert(0, '.')

from eris import classifier as pc

def test_phonological_substitution():
    """Test clear /t/ → /k/ substitution"""
    print("Testing phonological_substitution...")
    comparison = [{
        "word": "cat", "word_index": 0,
        "expected": "t", "predicted": "k",
        "expected_probability": 0.15,
        "predicted_probability": 0.85,
        "start": 0.5, "end": 0.6,
        "is_word_final": True,
        "next_expected": "", "prev_expected": "æ"
    }]
    result = pc.classify_recording(comparison)
    
    assert len(result["candidate_errors"]) == 1, f"Expected 1 error, got {len(result['candidate_errors'])}"
    error = result["candidate_errors"][0]
    assert error["type"] == "phonological_substitution", f"Expected phonological_substitution, got {error['type']}"
    assert error["expected"] == "t"
    assert error["observed"] == "k"
    print("  ✓ phonological_substitution test passed")

def test_phonological_omission():
    """Test phone omission with BLANK sentinel"""
    print("Testing phonological_omission...")
    comparison = [{
        "word": "cat", "word_index": 0,
        "expected": "t", "predicted": pc.BLANK,
        "expected_probability": 0.10,
        "predicted_probability": 0.90,
        "start": 0.5, "end": 0.6,
        "is_word_final": True,
        "next_expected": "", "prev_expected": "æ"
    }]
    result = pc.classify_recording(comparison)
    
    assert len(result["candidate_errors"]) == 1
    error = result["candidate_errors"][0]
    assert error["type"] == "phonological_omission", f"Expected phonological_omission, got {error['type']}"
    assert error["expected"] == "t"
    assert error["observed"] is None, f"Expected None, got {error['observed']}"
    print("  ✓ phonological_omission test passed")

def test_visual_reversal_bd():
    """Test b→d visual reversal"""
    print("Testing visual_reversal (b→d)...")
    is_candidate, conf, reason = pc.detect_visual_reversal("bad", "dad")
    assert is_candidate == True, "Expected reversal candidate to be detected"
    assert conf == "candidate", f"Expected 'candidate' confidence, got {conf}"
    print(f"  ✓ visual_reversal test passed (confidence: {conf}, reason: {reason})")

def test_visual_reversal_was_saw():
    """Test was/saw known pair"""
    print("Testing visual_reversal (was/saw)...")
    is_candidate, conf, reason = pc.detect_visual_reversal("was", "saw")
    assert is_candidate == True
    assert conf == "candidate", f"Expected 'candidate' confidence for known pair, got {conf}"
    print(f"  ✓ was/saw reversal test passed")

def test_visual_reversal_negative():
    """Test that unrelated substitutions are not reversals"""
    print("Testing visual_reversal negative case...")
    is_candidate, conf, reason = pc.detect_visual_reversal("house", "horse")
    assert is_candidate == False, "Unrelated words should not be detected as reversal"
    print("  ✓ negative case test passed")

def test_whole_word_guessing_positive():
    """Test guessing detection with low decoding"""
    print("Testing whole_word_guessing (positive case)...")
    phone_events = [
        {"category": "match", "expected_phone": "h", "expected_prob": 0.80},
        {"category": "error_candidate", "expected_phone": "aʊ", "predicted_phone": "ɔ", "expected_prob": 0.10},
        {"category": "error_candidate", "expected_phone": "s", "predicted_phone": "r", "expected_prob": 0.12},
        {"category": "error_candidate", "expected_phone": "ə", "predicted_phone": "s", "expected_prob": 0.08},
    ]
    cfg = {"guessing_max_correct_ratio": 0.5, "guessing_length_tolerance": 2}
    
    is_candidate, conf, reason = pc.detect_whole_word_guessing("house", "horse", phone_events, cfg)
    assert is_candidate == True, f"Expected guessing candidate, reason: {reason}"
    assert conf == "candidate", f"Expected 'candidate' confidence, got: {conf}"
    print(f"  ✓ guessing detection test passed (confidence: {conf})")

def test_whole_word_guessing_negative():
    """Test that decoding attempts prevent guessing classification"""
    print("Testing whole_word_guessing (negative case)...")
    phone_events = [
        {"category": "match", "expected_phone": "k", "expected_prob": 0.85},
        {"category": "match", "expected_phone": "æ", "expected_prob": 0.80},
        {"category": "error_candidate", "expected_phone": "t", "predicted_phone": "p", "expected_prob": 0.15},
    ]
    cfg = {"guessing_max_correct_ratio": 0.5, "guessing_length_tolerance": 2}
    
    is_candidate, conf, reason = pc.detect_whole_word_guessing("cat", "cap", phone_events, cfg)
    assert is_candidate == False, f"Should not be guessing when phones decoded, reason: {reason}"
    print("  ✓ negative guessing test passed")

def test_whole_word_guessing_no_evidence():
    """Test that missing phone evidence prevents confident classification"""
    print("Testing whole_word_guessing (no evidence)...")
    cfg = {"guessing_max_correct_ratio": 0.5, "guessing_length_tolerance": 2}
    
    is_candidate, conf, reason = pc.detect_whole_word_guessing("house", "horse", None, cfg)
    assert is_candidate == False, "Should not classify without phone evidence"
    assert "no_phone_evidence" in reason
    print("  ✓ no evidence test passed")

def test_vowel_merger_tolerated():
    """Test that vowel mergers are not error candidates"""
    print("Testing vowel merger tolerance...")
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
    
    assert len(result["candidate_errors"]) == 0, "Vowel merger should not create error candidate"
    phone_events = result["phone_events"]
    assert phone_events[0]["category"] == "tolerated_equivalent"
    print("  ✓ vowel merger tolerance test passed")

def test_confidence_constants():
    """Verify confidence constants are defined"""
    print("Testing confidence constants...")
    assert hasattr(pc, 'LOW_EXPECTED_PROB')
    assert hasattr(pc, 'HIGH_PREDICTED_PROB')
    assert pc.LOW_EXPECTED_PROB == 0.05
    assert pc.HIGH_PREDICTED_PROB == 0.60
    print("  ✓ confidence constants test passed")

def main():
    print("\n" + "="*70)
    print("ERIS SIX-CATEGORY CLASSIFICATION TEST SUITE")
    print("="*70 + "\n")
    
    tests = [
        test_phonological_substitution,
        test_phonological_omission,
        test_visual_reversal_bd,
        test_visual_reversal_was_saw,
        test_visual_reversal_negative,
        test_whole_word_guessing_positive,
        test_whole_word_guessing_negative,
        test_whole_word_guessing_no_evidence,
        test_vowel_merger_tolerated,
        test_confidence_constants,
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            test()
            passed += 1
        except AssertionError as e:
            print(f"  ✗ FAILED: {e}")
            failed += 1
        except Exception as e:
            print(f"  ✗ ERROR: {e}")
            failed += 1
    
    print("\n" + "="*70)
    print(f"RESULTS: {passed} passed, {failed} failed")
    print("="*70 + "\n")
    
    if failed > 0:
        sys.exit(1)
    else:
        print("✓ All tests passed!")
        sys.exit(0)

if __name__ == "__main__":
    main()
