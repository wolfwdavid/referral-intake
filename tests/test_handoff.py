import httpx
import pytest
from fastapi.testclient import TestClient

from intake.handoff import idempotency_key, submit, to_payload
from intake.mock_ehr import create_app


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def payload(fields):
    return to_payload("pkt-test", fields)


def stored(client):
    return client.get("/referrals").json()


def no_sleep(_):
    pass


def test_complete_referral_is_accepted(client, payload):
    result = submit(client, payload, sleep=no_sleep)
    assert result == {"status": "accepted", "attempts": 1, "referral_id": "REF-00001"}
    assert stored(client)[0]["patient_name"] == "Cedar Mockridge"


@pytest.mark.parametrize("change", [{"patient_dob": "not-a-date"}, {"diagnosis_code": "327.23"},
                                     {"member_id": None}, {"unexpected": "field"}])
def test_malformed_referral_is_rejected_and_not_retried(client, payload, change):
    result = submit(client, {**payload, **change}, sleep=no_sleep)
    assert result["status"] == "rejected" and result["http_status"] == 422 and result["attempts"] == 1
    assert stored(client) == []


def test_request_without_idempotency_key_is_rejected(client, payload):
    assert client.post("/referrals", json=payload).status_code == 422
    assert stored(client) == []


def test_retry_after_server_error(client, payload):
    client.post("/_faults", json={"before_commit": 2})
    delays = []
    result = submit(client, payload, sleep=delays.append)
    assert result["status"] == "accepted" and result["attempts"] == 3
    assert delays == [0.2, 0.4]                       # exponential backoff
    assert len(stored(client)) == 1


def test_retry_after_lost_response_does_not_create_a_duplicate(client, payload):
    # the API saves the referral but the response never arrives; the retry must find it, not add a second
    client.post("/_faults", json={"after_commit": 1})
    result = submit(client, payload, sleep=no_sleep)
    assert result["status"] == "accepted" and result["attempts"] == 2
    assert len(stored(client)) == 1 and stored(client)[0]["referral_id"] == result["referral_id"]


def test_resubmitting_the_same_referral_returns_the_same_record(client, payload):
    first = submit(client, payload, sleep=no_sleep)
    second = submit(client, dict(payload), sleep=no_sleep)
    assert first["referral_id"] == second["referral_id"] and len(stored(client)) == 1


def test_different_referrals_get_different_keys_and_records(client, payload):
    other = {**payload, "packet_id": "pkt-other"}
    assert idempotency_key(other) != idempotency_key(payload)
    submit(client, payload, sleep=no_sleep)
    submit(client, other, sleep=no_sleep)
    assert len(stored(client)) == 2


def test_reusing_a_key_for_a_different_referral_is_a_conflict(client, payload):
    headers = {"Idempotency-Key": "same-key-123"}
    assert client.post("/referrals", json=payload, headers=headers).status_code == 201
    assert client.post("/referrals", json=payload, headers=headers).status_code == 200
    changed = {**payload, "patient_name": "Someone Else"}
    assert client.post("/referrals", json=changed, headers=headers).status_code == 409
    assert len(stored(client)) == 1


def test_retry_after_connection_error(client, payload, monkeypatch):
    real_post, calls = client.post, []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("connection refused")
        return real_post(*args, **kwargs)

    monkeypatch.setattr(client, "post", flaky)
    result = submit(client, payload, sleep=no_sleep)
    assert result["status"] == "accepted" and result["attempts"] == 2


def test_gives_up_after_max_attempts(client, payload):
    client.post("/_faults", json={"before_commit": 10})
    result = submit(client, payload, max_attempts=3, sleep=no_sleep)
    assert result == {"status": "failed", "attempts": 3}
    assert stored(client) == []
