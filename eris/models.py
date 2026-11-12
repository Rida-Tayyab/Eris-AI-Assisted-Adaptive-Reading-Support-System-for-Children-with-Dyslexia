"""
models.py — Singleton model loaders for ERIS.

Load once, cache in memory, reuse across segments. Every function uses functools.lru_cache
with maxsize=1, so first call loads the model, every subsequent call returns the cached instance.
"""
import functools
import torch
from transformers import Wav2Vec2Processor, WavLMForCTC


@functools.lru_cache(maxsize=1)
def load_pasketti(model_id="drivendata/pasketti-phonetic", device=None):
    """
    Load Pasketti (WavLM-CTC phoneme recognition) model and processor.
    
    Returns dict with:
        model: WavLMForCTC instance (on device, in eval mode)
        processor: Wav2Vec2Processor
        vocab: dict {phone: token_id}
        id_to_token: dict {token_id: phone}
        blank_id: CTC blank token id
        device: torch device used
    """
    if device is None:
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    elif isinstance(device, str):
        device = torch.device(device)
    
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


@functools.lru_cache(maxsize=1)
def load_nemotron(model_name="nvidia/nemotron-speech-streaming-en-0.6b", device=None, prompt=None):
    """
    Load Nemotron word-level ASR model.
    
    Parameters:
        model_name: Nemotron model identifier
        device: torch device (default: cuda if available, else cpu)
        prompt: optional prompt for multilingual models (e.g., 'en-US')
    
    Returns:
        NemotronWordASR instance (from pipeline module)
    """
    from eris.pipeline import NemotronWordASR
    return NemotronWordASR(model_name=model_name, device=device, prompt=prompt)
