"""
Quick integration verification (no model loading).
Checks that all imports resolve and structure is correct.
"""

print("Testing eris_assessment integration...")

# Step 1: Verify package structure
print("\n1. Verifying package imports...")
try:
    from eris_assessment import TaskResult, SkillProfile, AssessmentEngine, scorers, nonword
    print("   ✓ Main eris_assessment imports work")
except ImportError as e:
    print(f"   ✗ Failed: {e}")
    exit(1)

# Step 2: Verify eris imports work from scorers
print("\n2. Verifying eris dependencies...")
try:
    from eris import models, phone_branch, service
    from eris.pipeline import norm_word
    print("   ✓ eris module imports work")
    print(f"   ✓ norm_word function found: {norm_word}")
except ImportError as e:
    print(f"   ✗ Failed: {e}")
    exit(1)

# Step 3: Verify phone_branch has the new flag
print("\n3. Checking reference_is_raw_phones flag...")
import inspect
sig = inspect.signature(phone_branch.run_pasketti_eris)
params = list(sig.parameters.keys())
if 'reference_is_raw_phones' in params:
    print(f"   ✓ reference_is_raw_phones parameter exists")
    default = sig.parameters['reference_is_raw_phones'].default
    print(f"   ✓ Default value: {default}")
else:
    print(f"   ✗ reference_is_raw_phones not found in signature")
    print(f"   Parameters: {params}")
    exit(1)

# Step 4: Verify nonword constraint
print("\n4. Verifying nonword.score_nonword signature...")
sig = inspect.signature(nonword.score_nonword)
params = list(sig.parameters.keys())
forbidden = ['word_asr', 'asr', 'transcript', 'nemotron']
found_forbidden = [p for p in params if any(f in p.lower() for f in forbidden)]
if found_forbidden:
    print(f"   ✗ Found word-branch parameters: {found_forbidden}")
    print(f"   This violates the nonword constraint!")
    exit(1)
else:
    print(f"   ✓ No word-branch parameters found")
    print(f"   ✓ Parameters: {params}")

# Step 5: Check LETTER_SOUNDS extended
print("\n5. Checking LETTER_SOUNDS dictionary...")
letter_count = len(scorers.LETTER_SOUNDS)
print(f"   ✓ LETTER_SOUNDS has {letter_count} entries")
if letter_count < 30:
    print(f"   ⚠ Warning: Only {letter_count} entries (expected 30+)")
has_digraphs = any(len(k) > 1 for k in scorers.LETTER_SOUNDS.keys())
if has_digraphs:
    print(f"   ✓ Includes digraphs/combinations")
else:
    print(f"   ⚠ Warning: No digraphs found")

# Step 6: Verify AssessmentEngine methods
print("\n6. Checking AssessmentEngine methods...")
engine = AssessmentEngine()
required_methods = [
    'administer_blending',
    'administer_segmenting',
    'administer_letter_sound',
    'administer_sight_word',
    'administer_nonword',
    'administer_connected_text',
    'administer_fluency',
    'record_letter_identification',
    'record_comprehension',
    'finalize'
]
for method in required_methods:
    if hasattr(engine, method):
        print(f"   ✓ {method}")
    else:
        print(f"   ✗ Missing: {method}")
        exit(1)

print("\n" + "="*60)
print("✓ All integration checks PASSED!")
print("="*60)
print("\nNext: Run full smoke test with models:")
print("  python test_assessment.py")
print("\nNote: First run downloads ~500MB models (slow)")
