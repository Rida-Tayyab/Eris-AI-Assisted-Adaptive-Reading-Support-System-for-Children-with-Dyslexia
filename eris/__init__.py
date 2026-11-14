"""
ERIS — AI-Assisted Adaptive Reading Support System for Children with Dyslexia

High-level API for reading error detection and assessment.
"""

from eris.service import assess, assess_phone_only, start_session, get_pipeline
from eris.models import set_cpu_threads, get_device_info

__version__ = "0.1.0"

__all__ = [
    "assess",
    "assess_phone_only",
    "start_session",
    "get_pipeline",
    "set_cpu_threads",
    "get_device_info",
]
