"""
Smoke test for eris_assessment package.

Critical regression test: ensures nonword scoring never uses word-branch ASR.
"""
import numpy as np
from eris_assessment import AssessmentEngine


def test_nonword_no_word_branch():
    """
    REGRESSION TEST for constraint #5: nonword.score_nonword() must never
    consult the word branch (Nemotron). This test verifies that the result
    explicitly has word_level_transcript=None and scoring_source="phone_branch".
    """
    # Create synthetic audio (1 second of noise - models won't recognize it, which is fine for this test)
    audio_16k = np.random.randn(16000).astype(np.float32) * 0.01
    
    # Create engine and run nonword task
    engine = AssessmentEngine()
    engine.administer_nonword(audio_16k, "zib", item_id="test_nonword_001")
    
    # Get the result
    results = engine.profile.by_skill("nonword_decoding")
    assert len(results) == 1, "Should have exactly one nonword result"
    
    result = results[0]
    
    # CRITICAL CHECKS
    assert result.evidence["word_level_transcript"] is None, \
        "REGRESSION: word_level_transcript must be None for nonwords (no word-branch ASR allowed)"
    
    assert result.scoring_source == "phone_branch", \
        f"REGRESSION: nonword must be scored from phone_branch only, got {result.scoring_source}"
    
    assert "note" in result.evidence, "Should have explanatory note"
    assert "phone_events" in result.evidence, "Should have phone-level evidence"
    
    print("✓ Nonword constraint test PASSED:")
    print(f"  - word_level_transcript: {result.evidence['word_level_transcript']}")
    print(f"  - scoring_source: {result.scoring_source}")
    print(f"  - note: {result.evidence['note']}")
    

if __name__ == "__main__":
    test_nonword_no_word_branch()
    print("\n✓ All smoke tests passed!")
