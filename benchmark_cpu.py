#!/usr/bin/env python3
"""
CPU Performance Benchmark for ERIS

Tests processing speed on CPU with different segment lengths.
Run this to see expected performance on your hardware.

Usage:
    python benchmark_cpu.py
"""
import sys
import time
import numpy as np
from pathlib import Path


def benchmark_cpu():
    """Run CPU performance benchmark."""
    print("=" * 70)
    print("ERIS CPU Performance Benchmark")
    print("=" * 70)
    
    # Step 1: Check hardware
    print("\n1. Hardware Detection")
    print("-" * 70)
    try:
        from eris import get_device_info
        info = get_device_info()
        print(f"   Device: {info['device_name']}")
        print(f"   CUDA Available: {info['cuda_available']}")
        print(f"   CPU Threads: {info['cpu_cores']}")
        print(f"   Recommended: {info['recommended_device']}")
    except Exception as e:
        print(f"   ⚠ Could not detect hardware: {e}")
    
    # Step 2: Optimize CPU
    print("\n2. CPU Optimization")
    print("-" * 70)
    try:
        from eris import set_cpu_threads
        num_threads = set_cpu_threads()
        print(f"   ✓ CPU threads optimized")
    except Exception as e:
        print(f"   ⚠ Could not optimize CPU: {e}")
    
    # Step 3: Load models
    print("\n3. Model Loading")
    print("-" * 70)
    try:
        print("   Loading models (this may take 1-2 min on first run)...")
        start = time.time()
        
        from eris.models import load_pasketti
        pasketti = load_pasketti(device="cpu")
        load_time = time.time() - start
        
        print(f"   ✓ Pasketti loaded in {load_time:.1f}s on {pasketti['device']}")
        
    except Exception as e:
        print(f"   ✗ Failed to load models: {e}")
        print("\n   Install dependencies first:")
        print("   pip install -r requirements.txt")
        return 1
    
    # Step 4: Benchmark different segment lengths
    print("\n4. Processing Speed Benchmark")
    print("-" * 70)
    
    test_cases = [
        (0.5, "Very short (0.5s)"),
        (1.0, "Short (1s)"),
        (2.0, "Medium (2s)"),
        (5.0, "Long (5s)"),
    ]
    
    reference_text = "the cat sat on the mat"
    
    print(f"\n   {'Length':<20} {'Time':<15} {'RT Factor':<15} {'Status'}")
    print(f"   {'-'*20} {'-'*15} {'-'*15} {'-'*15}")
    
    results = []
    
    for duration, label in test_cases:
        # Generate dummy audio of specified length
        audio_16k = np.random.randn(int(16000 * duration)).astype(np.float32)
        
        try:
            from eris import assess_phone_only
            
            # Warm-up run (if first iteration)
            if not results:
                assess_phone_only(audio_16k[:8000], "test", "warmup", verbose=False)
            
            # Timed run
            start = time.time()
            result = assess_phone_only(
                audio_16k,
                reference_text,
                f"test_{duration}",
                save_report=False,
                verbose=False
            )
            elapsed = time.time() - start
            
            rt_factor = elapsed / duration
            status = "✓" if rt_factor < 10 else "⚠ slow"
            
            print(f"   {label:<20} {elapsed:>6.2f}s{'':<8} {rt_factor:>6.2f}x{'':<8} {status}")
            
            results.append({
                'duration': duration,
                'elapsed': elapsed,
                'rt_factor': rt_factor,
                'status': result['status']
            })
            
        except Exception as e:
            print(f"   {label:<20} {'ERROR':<15} {'-':<15} ✗")
            print(f"      Error: {e}")
    
    # Step 5: Summary and recommendations
    print("\n5. Summary & Recommendations")
    print("-" * 70)
    
    if results:
        avg_rt_factor = sum(r['rt_factor'] for r in results) / len(results)
        print(f"   Average Real-Time Factor: {avg_rt_factor:.2f}x")
        print(f"\n   Real-Time Factor = Processing Time / Audio Duration")
        print(f"   - Lower is better")
        print(f"   - 1.0x = real-time (5s audio processes in 5s)")
        print(f"   - 3.0x = 3x slower than real-time")
        
        print("\n   Performance Assessment:")
        if avg_rt_factor < 2:
            print("   ✓ Excellent: Suitable for near-real-time processing")
        elif avg_rt_factor < 5:
            print("   ✓ Good: Suitable for post-session analysis")
            print("   ⚠ For live intervention, use segments < 1s")
        elif avg_rt_factor < 10:
            print("   ⚠ Moderate: Best for offline analysis")
            print("   💡 Consider: shorter segments or phone-only mode")
        else:
            print("   ⚠ Slow: Offline analysis only")
            print("   💡 Consider: GPU acceleration or optimize CPU further")
        
        print("\n   Recommendations:")
        if avg_rt_factor > 3:
            print("   • Use assess_phone_only() instead of assess() (3x faster)")
            print("   • Process shorter segments (< 1s for live intervention)")
            print("   • Check that set_cpu_threads() was called")
        
        print(f"\n   For your CPU, a 5-second segment takes ~{5 * avg_rt_factor:.0f}s to process")
    
    # Step 6: Next steps
    print("\n6. Next Steps")
    print("-" * 70)
    print("   • Test with real audio: python -c 'from eris import assess; ...'")
    print("   • Read CPU_USAGE.md for optimization tips")
    print("   • See QUICKSTART.md for usage examples")
    
    if info.get('cuda_available'):
        print("\n   💡 GPU detected! For faster processing:")
        print("      export ERIS_DEVICE=cuda  # then run your code")
    
    print("\n" + "=" * 70)
    return 0


def main():
    try:
        return benchmark_cpu()
    except KeyboardInterrupt:
        print("\n\nBenchmark interrupted by user")
        return 1
    except Exception as e:
        print(f"\n\nUnexpected error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
