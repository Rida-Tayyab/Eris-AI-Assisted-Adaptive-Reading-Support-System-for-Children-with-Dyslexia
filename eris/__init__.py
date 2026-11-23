"""
ERIS — AI-Assisted Adaptive Reading Support System for Children with Dyslexia

High-level API for reading error detection and assessment.

The public names below are LAZY (PEP 562 module __getattr__): `from eris import assess`
works exactly as before, but the heavy modules behind it (eris.service -> eris.models ->
torch/transformers) are only imported on first use. That keeps light submodules -
eris.error_types, eris.classifier, eris.pipeline - and everything that imports them (e.g.
eris_intervention) from paying ~10-20 s of torch import time. Consequence: if torch is
missing or broken, the ImportError surfaces at the first `from eris import assess`
(or similar), not at `import eris`.
"""
import importlib
from typing import TYPE_CHECKING

__version__ = "0.1.0"

# public name -> module that defines it
_LAZY_EXPORTS = {
    "assess": "eris.service",
    "assess_phone_only": "eris.service",
    "start_session": "eris.service",
    "get_pipeline": "eris.service",
    "set_cpu_threads": "eris.models",
    "get_device_info": "eris.models",
}

# Spelled out (not list(_LAZY_EXPORTS)) so linters/IDEs can read it statically;
# tests/test_eris_lazy_import.py asserts the two stay identical.
__all__ = [
    "assess",
    "assess_phone_only",
    "start_session",
    "get_pipeline",
    "set_cpu_threads",
    "get_device_info",
]

if TYPE_CHECKING:  # static analysis / IDEs only - never executed at runtime
    from eris.models import get_device_info, set_cpu_threads
    from eris.service import assess, assess_phone_only, get_pipeline, start_session


def __getattr__(name):
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_name), name)
    globals()[name] = value  # cache: later lookups skip __getattr__ entirely
    return value


def __dir__():
    return sorted(set(globals()) | set(_LAZY_EXPORTS))
