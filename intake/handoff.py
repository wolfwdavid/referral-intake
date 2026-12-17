"""Hand-off: send an accepted referral to the customer's intake API, safely.

The idempotency key is derived from the referral itself, so a retry after a
timeout, or a re-run of the whole batch, can never create a second referral.
"""
import hashlib
import json
import time

import httpx

RETRYABLE = {429, 500, 502, 503, 504}


def to_payload(packet_id: str, fields: dict) -> dict:
    return {"packet_id": packet_id, **{k: v for k, v in fields.items() if k != "signed"}}


def idempotency_key(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:32]


def submit(client: httpx.Client, payload: dict, max_attempts: int = 4, base_delay: float = 0.2,
           sleep=time.sleep) -> dict:
    """POST with retries. Returns {"status": "accepted" | "rejected" | "failed", "attempts": n, ...}."""
    headers = {"Idempotency-Key": idempotency_key(payload)}
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.post("/referrals", json=payload, headers=headers)
        except httpx.TransportError:
            response = None  # connection problem: we cannot know if it was saved, so retry with the same key
        if response is not None and response.status_code not in RETRYABLE:
            if response.status_code in (200, 201):
                return {"status": "accepted", "attempts": attempt, "referral_id": response.json()["referral_id"]}
            # 4xx: the referral itself is wrong; retrying cannot help
            return {"status": "rejected", "attempts": attempt, "http_status": response.status_code,
                    "detail": response.json().get("detail")}
        if attempt < max_attempts:
            sleep(base_delay * 2 ** (attempt - 1))
    return {"status": "failed", "attempts": max_attempts}
