"""
service.py — High-level API for ERIS reading assessment.

This is the integration surface: import from here, not from internal modules.
Models load once on first use, then stay warm.

**CPU Usage**: Models default to CPU. For better performance on CPU:
    from eris.models import set_cpu_threads
    set_cpu_threads()  # Call once at startup before loading models

**GPU Usage**: Set environment variable before importing:
    import os
    os.environ["ERIS_DEVICE"] = "cuda"
    from eris import assess

Usage:
    from eris.service import assess, start_session
    
    # Single segment assessment
    result = assess(audio_16k, "the cat sat on the mat", recording_id="segment_001")
    
    # Multi-segment session with deadline enforcement
    session = start_session(deadline_s=3.0)
    result = session.process_segment("seg_1", audio_16k, reference_text)
"""
from eris import models, phone_branch, pipeline as eris_pipeline
import warnings


# Global pipeline instance, initialized on first use
_pipeline = None
_pipeline_mode = None  # 'full' or 'phone_only'


def _build_pipeline(require_full=False):
    """Build the ERIS pipeline (full or phone-only fallback).
    
    Models load on CPU by default. Set ERIS_DEVICE=cuda environment variable
    or pass device explicitly to use GPU.
    
    Parameters:
        require_full: if True, raise ImportError if NeMo is missing.
                      if False, fall back to phone-only mode with a warning.
    
    Returns:
        (pipeline, mode) tuple where mode is 'full' or 'phone_only'
    """
    import os
    
    # Check for device override via environment variable
    device = os.environ.get("ERIS_DEVICE", "cpu")
    
    # Load Pasketti model
    pasketti = models.load_pasketti(device=device)
    
    # Try to load Nemotron word ASR
    word_asr = None
    try:
        word_asr = models.load_nemotron(device=device)
        mode = 'full'
    except ImportError as e:
        if require_full:
            raise
        warnings.warn(
            "NeMo Toolkit not installed. Running in phone-only mode (no word-level error detection).\n"
            "Install with: pip install 'nemo_toolkit[asr]' or pip install -e '.[full]'\n"
            f"Original error: {e}",
            UserWarning,
            stacklevel=3
        )
        mode = 'phone_only'
    
    # Create phone branch function that closes over loaded model
    def phone_fn(audio, text, sid):
        return phone_branch.run_pasketti_eris(
            audio, text, sid,
            model=pasketti["model"],
            processor=pasketti["processor"],
            vocab=pasketti["vocab"],
            id_to_token=pasketti["id_to_token"],
            blank_id=pasketti["blank_id"],
            device=pasketti["device"],
            save_report=False,
            verbose=False
        )
    
    pipeline = eris_pipeline.ERISSegmentPipeline(word_asr, phone_fn)
    return pipeline, mode


def get_pipeline(require_full=False):
    """Get or create the global ERIS pipeline instance.
    
    Parameters:
        require_full: if True, raise ImportError if NeMo is missing.
                      if False (default), fall back to phone-only mode.
    """
    global _pipeline, _pipeline_mode
    if _pipeline is None:
        _pipeline, _pipeline_mode = _build_pipeline(require_full=require_full)
    elif require_full and _pipeline_mode != "full":
        raise ImportError(
            "Full ERIS pipeline is not available; install nemo_toolkit[asr].\n"
            "Install with: pip install 'nemo_toolkit[asr]' or pip install -e '.[full]'"
        )
    return _pipeline


def assess(audio_16k, reference_text, recording_id="assessment", require_full=False):
    """
    Run ERIS assessment on a single audio segment.
    
    By default, this automatically falls back to phone-only mode if NeMo is not installed.
    For full word+phone analysis, install nemo_toolkit[asr] or use pip install -e ".[full]"
    
    Parameters:
        audio_16k: float32 mono numpy array at 16kHz
        reference_text: the text the child was expected to read
        recording_id: identifier for this recording/segment
        require_full: if True, raise ImportError if NeMo is missing instead of falling back
    
    Returns:
        dict with segment_id, status, candidate_errors, word_events, timing, summary, etc.
        
    Note: In phone-only mode (NeMo not installed), word_events will be empty and
          candidate_errors will only contain phonological errors, not word-level omissions/substitutions.
    """
    pipeline = get_pipeline(require_full=require_full)
    return pipeline.run(audio_16k, reference_text, recording_id)


def start_session(deadline_s=3.0, on_segment_done=None):
    """
    Start a multi-segment reading session with deadline enforcement.
    
    Parameters:
        deadline_s: time budget for processing each segment (None = just measure)
        on_segment_done: callback(result, profile) called after each segment
    
    Returns:
        ReadingSession instance with .process_segment() method
    """
    pipeline = get_pipeline()
    return eris_pipeline.ReadingSession(
        pipeline,
        deadline_s=deadline_s,
        on_segment_done=on_segment_done
    )


def assess_phone_only(audio_16k, reference_text, recording_id="assessment", save_report=False, verbose=False, output_dir=None):
    """
    Run only the phone branch (Pasketti), without word-level ASR.
    
    Useful for debugging or when word-level errors are not needed.
    
    Parameters:
        audio_16k: float32 mono numpy array at 16kHz
        reference_text: the text the child was expected to read
        recording_id: identifier for this recording/segment
        save_report: whether to save JSON report to disk
        verbose: whether to print summary
        output_dir: where to save reports (default: cwd/eris_output)
    
    Returns:
        phone branch report dict (see phone_branch.run_pasketti_eris)
    """
    pasketti = models.load_pasketti()
    return phone_branch.run_pasketti_eris(
        audio_16k, reference_text, recording_id,
        model=pasketti["model"],
        processor=pasketti["processor"],
        vocab=pasketti["vocab"],
        id_to_token=pasketti["id_to_token"],
        blank_id=pasketti["blank_id"],
        device=pasketti["device"],
        save_report=save_report,
        verbose=verbose,
        output_dir=output_dir
    )
