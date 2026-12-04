"""The API's side of the speech-model worker (app/speech/worker.py, SCRUM-149/150).

The worker runs in the model environment, its own process; this is the HTTP client the API
uses to reach it. ERIS_ASR_URL is the worker's address; unset, the API has no speech worker
and the listen routes answer 503. The /assess timeout is reading_speech.worker_timeout_s in
assessment_config.json.

Live listening (ASM-8): mic_check(), listen_item() and listen_passage() reach the worker's
/mic-check, /listen-item and /listen-passage (ASM-6, ASM-7). They return the worker's JSON as
it is; app/speech/assessment_converter.py turns it into what the assessment stores. The worker
records while the request is open, so their timeout (`listen_timeout_s`) covers the longest
recording and the model run: no_speech_timeout_s + max_passage_s + passage_end_silence_s (the
passage limits, the longest) + reading_speech.worker_timeout_s for the models.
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
    """The worker could not read the recording (not 16 kHz mono 16-bit PCM WAV), or refused
    a listen request as malformed (400)."""


class AsrMicBusy(Exception):
    """The worker's microphone is already recording for another request (409)."""


def listen_timeout_s(config: dict[str, Any]) -> float:
    """Longest a listen request can take: wait for speech, the longest recording (a passage)
    and its closing silence, then the models (reading_speech.worker_timeout_s)."""
    live = config["live_mic"]
    return float(live["no_speech_timeout_s"] + live["max_passage_s"]
                 + live["passage_end_silence_s"] + config["reading_speech"]["worker_timeout_s"])


class AsrClient:
    def __init__(self, base_url: str, timeout: float = 120.0,
                 listen_timeout: float | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.listen_timeout = listen_timeout if listen_timeout is not None else timeout

    def _post(self, path: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.base_url}{path}", method="POST", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")
            if error.code == 400:
                raise AsrRejectedAudio(detail) from None
            if error.code == 409:
                raise AsrMicBusy(detail) from None
            raise AsrUnavailable(f"worker answered {error.code}: {detail}") from None
        except (urllib.error.URLError, ConnectionError, TimeoutError, ValueError) as error:
            # ValueError: a reply that is not JSON. Never "not heard": the worker is unusable.
            raise AsrUnavailable(str(error)) from None

    def assess(self, wav: bytes, reference_text: str, recording_id: str) -> dict[str, Any]:
        return self._post("/assess", {"reference_text": reference_text,
                                      "recording_id": recording_id,
                                      "wav_base64": base64.b64encode(wav).decode()}, self.timeout)

    def mic_check(self) -> dict[str, Any]:
        """{"ok": true, "peak_rms"} or {"ok": false, "reason": "too_quiet", "peak_rms"}."""
        return self._post("/mic-check", {}, self.listen_timeout)

    def listen_item(self, engine_call: str, target: str, item_id: str | int,
                    level: int | None = None) -> dict[str, Any]:
        """One spoken word: {"heard": false} or {"heard": true, "task_result", ...}."""
        return self._post("/listen-item", {"engine_call": engine_call, "target": target,
                                           "item_id": str(item_id), "level": level},
                          self.listen_timeout)

    def listen_passage(self, passage_text: str, item_id: str | int) -> dict[str, Any]:
        """One passage read once: {"heard": false} or {"heard": true, "passage_result", ...}."""
        return self._post("/listen-passage", {"passage_text": passage_text,
                                              "item_id": str(item_id)}, self.listen_timeout)


def get_speech_client() -> AsrClient | None:
    """FastAPI dependency: the worker at ERIS_ASR_URL, or None when none is configured."""
    url = os.environ.get(ASR_URL_ENV, "").strip()
    if not url:
        return None
    config = get_config()
    return AsrClient(url, timeout=float(config["reading_speech"]["worker_timeout_s"]),
                     listen_timeout=listen_timeout_s(config))
