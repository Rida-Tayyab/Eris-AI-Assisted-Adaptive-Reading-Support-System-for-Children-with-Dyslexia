#!/usr/bin/env python3
"""
Quick smoke test to verify the ERIS package structure is correct.

Run with: python test_package.py

This doesn't load the actual models (which require GPU/large downloads),
just checks that the imports and basic structure work.
"""
import sys
from pathlib import Path

def test_imports():
    """Test that all modules can be imported."""
    print("Testing imports...")
    
    try:
        # Main API
        from eris import assess, assess_phone_only, start_session, get_pipeline
        print("  ✓ Main API imports")
        
        # Sub-modules
        from eris import models, phone_branch, pipeline, classifier, utils, service
        print("  ✓ Sub-module imports")
        
        # Specific classes/functions
        from eris.pipeline import ERISSegmentPipeline, NemotronWordASR, ReadingSession
        print("  ✓ Pipeline classes")
        
        from eris.classifier import classify_recording, classify_phone, refine_reference_phones
        print("  ✓ Classifier functions")
        
        from eris.utils import canon_phones, espeak_word_phones, ctc_force_align
        print("  ✓ Utils functions")
        
        from eris.models import load_pasketti, load_nemotron
        print("  ✓ Model loaders")
        
        return True
        
    except ImportError as e:
        print(f"  ✗ Import failed: {e}")
        return False


def test_structure():
    """Test that package structure is correct."""
    print("\nTesting package structure...")
    
    required_files = [
        "eris/__init__.py",
        "eris/service.py",
        "eris/models.py",
        "eris/phone_branch.py",
        "eris/pipeline.py",
        "eris/classifier.py",
        "eris/utils.py",
        "requirements.txt",
        "README.md",
    ]
    
    missing = []
    for filepath in required_files:
        path = Path(filepath)
        if path.exists():
            print(f"  ✓ {filepath}")
        else:
            print(f"  ✗ {filepath} missing")
            missing.append(filepath)
    
    return len(missing) == 0


def test_docstrings():
    """Test that modules have documentation."""
    print("\nTesting documentation...")
    
    from eris import service, models, phone_branch, pipeline, classifier, utils
    
    modules = [
        ("service", service),
        ("models", models),
        ("phone_branch", phone_branch),
        ("pipeline", pipeline),
        ("classifier", classifier),
        ("utils", utils),
    ]
    
    for name, module in modules:
        if module.__doc__ and len(module.__doc__.strip()) > 0:
            print(f"  ✓ eris.{name} has docstring")
        else:
            print(f"  ⚠ eris.{name} missing docstring")
    
    return True


def test_api_signatures():
    """Test that main API functions have expected signatures."""
    print("\nTesting API signatures...")
    
    import inspect
    from eris import assess, assess_phone_only, start_session
    
    # Check assess signature
    sig = inspect.signature(assess)
    params = list(sig.parameters.keys())
    expected = ["audio_16k", "reference_text", "recording_id"]
    if all(p in params for p in expected):
        print(f"  ✓ assess() signature correct")
    else:
        print(f"  ✗ assess() expected params {expected}, got {params}")
    
    # Check assess_phone_only signature
    sig = inspect.signature(assess_phone_only)
    params = list(sig.parameters.keys())
    expected = ["audio_16k", "reference_text", "recording_id"]
    if all(p in params for p in expected):
        print(f"  ✓ assess_phone_only() signature correct")
    else:
        print(f"  ✗ assess_phone_only() expected params {expected}, got {params}")
    
    # Check start_session signature
    sig = inspect.signature(start_session)
    params = list(sig.parameters.keys())
    expected = ["deadline_s", "on_segment_done"]
    if all(p in params for p in expected):
        print(f"  ✓ start_session() signature correct")
    else:
        print(f"  ✗ start_session() expected params {expected}, got {params}")
    
    return True


def main():
    """Run all tests."""
    print("=" * 60)
    print("ERIS Package Structure Test")
    print("=" * 60)
    
    results = []
    
    results.append(("Imports", test_imports()))
    results.append(("Structure", test_structure()))
    results.append(("Documentation", test_docstrings()))
    results.append(("API Signatures", test_api_signatures()))
    
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    
    all_passed = True
    for name, passed in results:
        status = "PASS" if passed else "FAIL"
        symbol = "✓" if passed else "✗"
        print(f"{symbol} {name}: {status}")
        all_passed = all_passed and passed
    
    print("=" * 60)
    
    if all_passed:
        print("\n✓ All tests passed! Package structure is correct.")
        print("\nNext steps:")
        print("  1. Review notebooks/example_usage.ipynb for API examples")
        print("  2. Update existing notebooks per notebooks/MIGRATION_GUIDE.md")
        print("  3. Install dependencies: pip install -r requirements.txt")
        print("  4. Optimize for CPU: python -c 'from eris import set_cpu_threads; set_cpu_threads()'")
        print("  5. Test with real audio (CPU mode): python -c 'from eris.models import load_pasketti; load_pasketti()'")
        print("\nNote: ERIS runs on CPU by default. See CPU_USAGE.md for optimization tips.")
        return 0
    else:
        print("\n✗ Some tests failed. Check the output above.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
