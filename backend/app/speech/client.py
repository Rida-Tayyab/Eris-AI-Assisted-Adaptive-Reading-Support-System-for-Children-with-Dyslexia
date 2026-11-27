"""The API's side of the speech-model worker (app/speech/worker.py, SCRUM-149/150).

The worker runs in the model environment, its own process; this is the HTTP client the API
uses to reach it. ERIS_ASR_URL is the worker's address; unset, the API has no speech worker
and the listen route answers 503. The request timeout is reading_speech.worker_timeout_s in
assessment_config.json.
"""
import base64
import json
import os
import urllib.error
import urllib.request
from typing import Any

from app.config import get_config

ASR_URL_ENV = "ERIS_ASR_URL"


class AsrUnavailable(Exception):
    """The worker is not reachable, failed to load its models, or did not answer in time."""


class AsrRejectedAudio(Exception):
    """The worker could not read the recording (not 16 kHz mono 16-bit PCM WAV)."""


class AsrClient:
    def __init__(self, base_url: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def assess(self, wav: bytes, reference_text: str, recording_id: str) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.base_url}/assess", method="POST",
            data=json.dumps({"reference_text": reference_text, "recording_id": recording_id,
                             "wav_base64": base64.b64encode(wav).decode()}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")
            if error.code == 400:
                raise AsrRejectedAudio(detail) from None
            raise AsrUnavailable(f"worker answered {error.code}: {detail}") from None
        except (urllib.error.URLError, ConnectionError, TimeoutError) as error:
            raise AsrUnavailable(str(error)) from None


def get_speech_client() -> AsrClient | None:
    """FastAPI dependency: the worker at ERIS_ASR_URL, or None when none is configured."""
    url = os.environ.get(ASR_URL_ENV, "").strip()
    if not url:
        return None
    return AsrClient(url, timeout=float(get_config()["reading_speech"]["worker_timeout_s"]))
