"""scripts/live_mic_test.py - Test the SCRUM-107 intervention loop with live microphone input

This script records from your microphone, processes each recording through ERIS,
and shows the complete intervention loop in action.

Usage:
    python scripts/live_mic_test.py

Requirements:
    pip install sounddevice
"""
import argparse
import json
import sys
from pathlib import Path
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


def record_audio(sample_rate=16000):
    """Record audio from microphone until user presses ENTER."""
    try:
        import sounddevice as sd
    except ImportError:
        print("ERROR: sounddevice not installed. Install with: pip install sounddevice")
        sys.exit(1)
    
    print("\n[Microphone] Recording... (press ENTER to stop)")
    recording = []
    
    def callback(indata, frames, time, status):
        if status:
            print(f"Status: {status}")
        recording.append(indata.copy())
    
    stream = sd.InputStream(samplerate=sample_rate, channels=1, callback=callback, dtype='float32')
    stream.start()
    
    input()  # Wait for ENTER
    
    stream.stop()
    stream.close()
    
    audio = np.concatenate(recording, axis=0).flatten()
    print(f"Recorded {len(audio)/sample_rate:.1f} seconds")
    
    return audio


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--learner-id", default="live_test_learner", help="Learner identifier")
    parser.add_argument("--state-dir", type=Path, default=Path("learner_states"), help="Directory for learner state")
    parser.add_argument("--epsilon", type=float, default=0.2, help="Exploration rate")
    parser.add_argument("--recovery-window", type=int, default=2, help="Segments to wait for recovery")
    args = parser.parse_args()
    
    print("="*70)
    print("LIVE MICROPHONE INTERVENTION LOOP TEST")
    print("="*70)
    
    # Import after arg parsing
    print("\nLoading ERIS models (takes ~30 seconds on first run)...")
    from eris import start_session, set_cpu_threads
    from eris_intervention import (
        InterventionController,
        new_learner_state,
        new_learner_matrix,
        build_shared_matrix,
    )
    
    set_cpu_threads()
    
    # Load or initialize learner state
    args.state_dir.mkdir(exist_ok=True)
    state_path = args.state_dir / f"{args.learner_id}_state.json"
    matrix_path = args.state_dir / f"{args.learner_id}_matrix.json"
    
    if state_path.exists() and matrix_path.exists():
        print(f"Loading existing learner state for {args.learner_id}")
        with open(state_path) as f:
            learner_state = json.load(f)
        with open(matrix_path) as f:
            learner_matrix = json.load(f)
    else:
        print(f"Initializing new learner state for {args.learner_id}")
        learner_state = new_learner_state()
        learner_matrix = new_learner_matrix(build_shared_matrix())
    
    # Create controller
    controller = InterventionController(
        learner_state,
        learner_matrix,
        epsilon=args.epsilon,
        recovery_window_segments=args.recovery_window,
        min_reliability="medium",
    )
    
    # Start session with intervention controller
    session = start_session(
        deadline_s=10.0,
        on_segment_done=controller.on_segment_done
    )
    
    print(f"Session started with intervention tracking")
    
    # Test passages
    passages = [
        "the cat sat on the mat",
        "the dog ran fast",
        "she can read the book",
        "the big red ball",
        "he will help his friend",
    ]
    
    segment_num = 0
    
    while True:
        segment_num += 1
        segment_id = f"live_seg_{segment_num:03d}"
        
        # Pick a passage
        passage_idx = (segment_num - 1) % len(passages)
        reference_text = passages[passage_idx]
        
        print(f"\n{'='*70}")
        print(f"SEGMENT {segment_num}")
        print(f"{'='*70}")
        print(f'\nPlease read aloud: "{reference_text}"\n')
        
        input("Press ENTER when ready to record...")
        
        # Record audio
        audio_16k = record_audio(sample_rate=16000)
        
        # Process segment
        print(f"\nProcessing audio...")
        result = session.process_segment(segment_id, audio_16k, reference_text)
        
        # Display results
        print(f"\n{'='*70}")
        print(f"DETECTION RESULTS")
        print(f"{'='*70}")
        print(f"Status: {result['status']}")
        print(f"Processing time: {result['timing']['total_s']:.2f}s")
        
        if result.get('asr'):
            print(f"Transcript: \"{result['asr']['transcript']}\"")
        
        print(f"Errors detected: {len(result['candidate_errors'])}")
        
        for err in result['candidate_errors'][:5]:
            word = err.get('word') or err.get('heard', '?')
            print(f"  - {err['type']} in '{word}' (reliability: {err['reliability']})")
        
        # Display interventions
        if controller.last_interventions:
            print(f"\n{'='*70}")
            print(f"INTERVENTIONS TRIGGERED")
            print(f"{'='*70}")
            for intervention in controller.last_interventions:
                print(f"  Error: {intervention['error_type']}")
                print(f"  Intervention: {intervention['intervention_id']}")
                print(f"  Word: {intervention['word']}")
                q_val = learner_matrix.get(intervention['error_type'], {}).get(intervention['intervention_id'])
                if q_val is not None:
                    print(f"  Q-value: {q_val:.3f}")
                print()
        else:
            print("\n  No interventions triggered")
        
        # Show pending
        if controller._pending:
            print(f"\nPending recovery tracking:")
            for pending in controller._pending:
                print(f"  - {pending['error_type']} / {pending['intervention_id']} (waited {pending['segments_waited']})")
        
        # Display profile
        profile = session.profile
        print(f"\n{'='*70}")
        print(f"SESSION PROFILE")
        print(f"{'='*70}")
        print(f"Segments: {profile['segments']}")
        if profile.get('error_profile'):
            print(f"Error counts:")
            for error_type, count in sorted(profile['error_profile'].items(), key=lambda x: -x[1]):
                print(f"  {error_type}: {count}")
        
        # Save state
        with open(state_path, "w") as f:
            json.dump(learner_state, f, indent=2)
        with open(matrix_path, "w") as f:
            json.dump(learner_matrix, f, indent=2)
        
        # Continue?
        print(f"\n{'='*70}")
        choice = input("\nPress ENTER to continue, 'q' to quit: ").strip().lower()
        if choice == 'q':
            break

    # Close interventions whose recovery window never closed (recorded as
    # "session_ended", not scored), then save the final state.
    unresolved = controller.close()
    with open(state_path, "w") as f:
        json.dump(learner_state, f, indent=2)
    print(f"\nUnscored interventions this session: {unresolved}")
    print(f"\nSession complete. State saved to {state_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())