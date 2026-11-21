"""scripts/demo_intervention_session.py - SCRUM-107 STEP 3 wiring demonstration

This script demonstrates how to wire InterventionController into a live reading session.
It shows the integration pattern that a full reading application would use.

Usage:
    python scripts/demo_intervention_session.py --audio segment1.wav --text "the cat sat" [--learner-id child_123]

The script:
1. Loads or initializes learner state and matrix
2. Creates InterventionController
3. Starts a ReadingSession with InterventionController.on_segment_done
4. Processes audio segments
5. Displays triggered interventions after each segment
"""
import argparse
import json
import sys
from pathlib import Path

# Add repo root to path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--audio", type=Path, required=True, help="Audio file (WAV, 16kHz mono)")
    parser.add_argument("--text", required=True, help="Reference text the child should read")
    parser.add_argument("--segment-id", default="seg_001", help="Segment identifier")
    parser.add_argument("--learner-id", default="demo_learner", help="Learner identifier for state persistence")
    parser.add_argument("--state-dir", type=Path, default=Path("learner_states"), help="Directory for learner state files")
    parser.add_argument("--deadline", type=float, default=3.0, help="Processing deadline in seconds")
    parser.add_argument("--epsilon", type=float, default=0.2, help="Exploration rate for intervention selection")
    parser.add_argument("--min-reliability", default="medium", choices=["low", "candidate", "medium", "high"],
                        help="Minimum reliability for intervention triggering")
    args = parser.parse_args()

    # Import eris after arg parsing (models load lazily)
    print("Loading ERIS models...")
    from eris import start_session, set_cpu_threads
    from eris_intervention import (
        InterventionController,
        new_learner_state,
        new_learner_matrix,
        build_shared_matrix,
    )
    import librosa
    
    set_cpu_threads()  # Optimize CPU performance

    # 1. Load or initialize learner state
    args.state_dir.mkdir(exist_ok=True)
    state_path = args.state_dir / f"{args.learner_id}_state.json"
    matrix_path = args.state_dir / f"{args.learner_id}_matrix.json"
    
    if state_path.exists() and matrix_path.exists():
        print(f"Loading existing learner state for {args.learner_id}...")
        with open(state_path) as f:
            learner_state = json.load(f)
        with open(matrix_path) as f:
            learner_matrix = json.load(f)
    else:
        print(f"Initializing new learner state for {args.learner_id}...")
        learner_state = new_learner_state()
        learner_matrix = new_learner_matrix(build_shared_matrix())
        # Save initial state
        with open(state_path, "w") as f:
            json.dump(learner_state, f, indent=2)
        with open(matrix_path, "w") as f:
            json.dump(learner_matrix, f, indent=2)
    
    # 2. Create InterventionController (the "recovery tracker" from SCRUM-107)
    controller = InterventionController(
        learner_state,
        learner_matrix,
        epsilon=args.epsilon,
        recovery_window_segments=1,  # MVP: check very next segment
        min_reliability=args.min_reliability,
    )
    
    # 3. STEP 3 WIRING: pass controller.on_segment_done to start_session
    print(f"Starting reading session with intervention tracking...")
    session = start_session(
        deadline_s=args.deadline,
        on_segment_done=controller.on_segment_done  # <--- THIS IS THE WIRING
    )
    
    # 4. Load audio and process segment
    print(f"Loading audio from {args.audio}...")
    audio_16k, sr = librosa.load(str(args.audio), sr=16000, mono=True)
    
    print(f"Processing segment '{args.segment_id}'...")
    result = session.process_segment(args.segment_id, audio_16k, args.text)
    
    # 5. Display results
    print(f"\n{'='*60}")
    print(f"SEGMENT RESULT")
    print(f"{'='*60}")
    print(f"Status: {result['status']}")
    print(f"Processing time: {result['timing']['total_s']:.2f}s (deadline: {args.deadline}s)")
    print(f"Deadline met: {result['deadline']['met']}")
    print(f"Errors detected: {len(result['candidate_errors'])}")
    
    if result['candidate_errors']:
        print(f"\nCandidate Errors:")
        for err in result['candidate_errors']:
            print(f"  - {err['type']} in '{err.get('word', err.get('heard', '?'))}' (reliability: {err['reliability']})")
    
    # 6. Display interventions triggered by InterventionController
    print(f"\n{'='*60}")
    print(f"INTERVENTIONS TRIGGERED")
    print(f"{'='*60}")
    
    if controller.last_interventions:
        print(f"The following interventions should be shown to the child:\n")
        for intervention in controller.last_interventions:
            print(f"  🎯 Error Type: {intervention['error_type']}")
            print(f"     Intervention: {intervention['intervention_id']}")
            print(f"     Context Word: {intervention['word']}")
            print(f"     Segment: {intervention['segment_id']}")
            print()
    else:
        print("No interventions triggered (no eligible errors or all below reliability threshold)")
    
    # 7. Display cumulative profile
    print(f"\n{'='*60}")
    print(f"SESSION PROFILE (cumulative)")
    print(f"{'='*60}")
    profile = session.profile
    print(f"Segments processed: {profile['segments']}")
    
    if profile.get('error_profile'):
        print(f"\nError Type Counts (normalized):")
        for error_type, count in sorted(profile['error_profile'].items(), key=lambda x: -x[1]):
            print(f"  {error_type}: {count}")
    else:
        print("\nError profile: (none yet)")
    
    # 8. Save updated learner state
    print(f"\nSaving learner state to {state_path}...")
    with open(state_path, "w") as f:
        json.dump(learner_state, f, indent=2)
    with open(matrix_path, "w") as f:
        json.dump(learner_matrix, f, indent=2)
    
    print(f"\n✓ Demo complete. Run with additional --audio files to see multi-segment behavior.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

