"""
models.py — Singleton model loaders for ERIS.

Load once, cache in memory, reuse across segments. Every function uses functools.lru_cache
with maxsize=1, so first call loads the model, every subsequent call returns the cached instance.
"""
import functools
import torch
from transformers import Wav2Vec2Processor, WavLMForCTC


@functools.lru_cache(maxsize=1)
def load_pasketti(model_id="drivendata/pasketti-phonetic", device="cpu"):
    """
    Load Pasketti (WavLM-CTC phoneme recognition) model and processor.
    
    Parameters:
        model_id: Hugging Face model identifier
        device: torch device ("cpu" or "cuda"). Default: "cpu"
                Use "auto" to automatically select cuda if available
    
    Returns dict with:
        model: WavLMForCTC instance (on device, in eval mode)
        processor: Wav2Vec2Processor
        vocab: dict {phone: token_id}
        id_to_token: dict {token_id: phone}
        blank_id: CTC blank token id
        device: torch device used
    
    Note: CPU inference is ~3-5x slower than GPU but requires no special hardware.
          A 5-second audio segment takes ~10-15 seconds on modern CPUs.
    """
    if device == "auto":
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    elif device is None:
        device = torch.device("cpu")
    elif isinstance(device, str):
        device = torch.device(device)
    # else: already a torch.device - use as given

    processor = Wav2Vec2Processor.from_pretrained(model_id)
    model = WavLMForCTC.from_pretrained(model_id).to(device).eval()
    vocab = processor.tokenizer.get_vocab()
    
    return {
        "model": model,
        "processor": processor,
        "vocab": vocab,
        "id_to_token": {v: k for k, v in vocab.items()},
        "blank_id": processor.tokenizer.pad_token_id,
        "device": device,
    }


# Module-level cache for Nemotron model instances
_nemotron_cache = {}


def load_nemotron(model_name="nvidia/nemotron-speech-streaming-en-0.6b", device="cpu", prompt=None):
    """
    Load Nemotron word-level ASR model.
    
    Parameters:
        model_name: Nemotron model identifier
        device: torch device ("cpu" or "cuda"). Default: "cpu"
                Use "auto" to automatically select cuda if available
        prompt: optional prompt for multilingual models (e.g., 'en-US')
    
    Returns:
        NemotronWordASR instance (from pipeline module)
    
    Note: Nemotron is optimized for streaming and works well on CPU.
          Processing time is typically ~1-2x real-time on modern CPUs.
          Checkpoint loads once per (model_name, device) and is reused.
          
    Requires: nemo_toolkit[asr]
              Install with: pip install "nemo_toolkit[asr]"
              Or use the [full] extra: pip install -e ".[full]"
    
    Raises:
        ImportError: if nemo_toolkit is not installed
    """
    if device == "auto":
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"

    # Cache key based on (model_name, device) only - prompt is constant in ERIS usage
    cache_key = (model_name, device)
    
    if cache_key not in _nemotron_cache:
        try:
            from eris.pipeline import NemotronWordASR
            _nemotron_cache[cache_key] = NemotronWordASR(model_name=model_name, device=device, prompt=prompt)
        except ImportError as e:
            raise ImportError(
                "Nemotron ASR requires nemo_toolkit[asr], which is not installed.\n"
                "Install it with:\n"
                "  pip install 'nemo_toolkit[asr]'\n"
                "Or install the full ERIS package with all optional dependencies:\n"
                "  pip install -e '.[full]'"
            ) from e
    
    return _nemotron_cache[cache_key]



def set_cpu_threads(num_threads=None):
    """
    Optimize PyTorch for CPU inference.
    
    Parameters:
        num_threads: Number of threads to use. If None, uses all available cores.
                    Recommended: physical cores only (not hyperthreads)
    
    Call this once at startup before loading models for better CPU performance.
    """
    import torch
    import os
    
    if num_threads is None:
        # Try to get physical core count
        try:
            import psutil
            num_threads = psutil.cpu_count(logical=False)
        except ImportError:
            num_threads = os.cpu_count() or 4
    
    torch.set_num_threads(num_threads)
    torch.set_num_interop_threads(num_threads)
    
    # Additional CPU optimizations
    if hasattr(torch, 'set_float32_matmul_precision'):
        torch.set_float32_matmul_precision('high')
    
    print(f"CPU threads set to {num_threads} for optimized inference")
    return num_threads


def get_device_info():
    """
    Get information about available compute devices.
    
    Returns:
        dict with cuda_available, device_name, recommended_device
    """
    import torch
    
    cuda_available = torch.cuda.is_available()
    
    if cuda_available:
        device_name = torch.cuda.get_device_name(0)
        recommended = "cuda"
    else:
        try:
            import cpuinfo
            device_name = cpuinfo.get_cpu_info()['brand_raw']
        except Exception:
            # cpuinfo is optional and only used for a display label; it can be missing
            # (ImportError), lack the key (KeyError), or fail while probing the system.
            # Fall back to a generic name - but unlike the previous bare `except:`, do not
            # swallow KeyboardInterrupt / SystemExit.
            device_name = "CPU"
        recommended = "cpu"
    
    return {
        "cuda_available": cuda_available,
        "device_name": device_name,
        "recommended_device": recommended,
        "cpu_cores": torch.get_num_threads(),
    }
