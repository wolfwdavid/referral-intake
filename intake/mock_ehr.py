"""Mock of the customer's intake API (a stand-in for an EHR). In-memory, for demos and tests.

    uv run uvicorn intake.mock_ehr:app --port 18500

POST /referrals needs an Idempotency-Key header. Sending the same key again
returns the referral created the first time instead of creating another one.
"""
from datetime import date
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field


class Referral(BaseModel):
    model_config = ConfigDict(extra="forbid")
    packet_id: str = Field(min_length=1)
    patient_name: str = Field(min_length=1)
    patient_dob: date
    member_id: str = Field(min_length=1)
    payer: str = Field(min_length=1)
    coverage_end: date
    referring_provider: str = Field(min_length=1)
    provider_id: str = Field(min_length=1)
    referral_date: date
    diagnosis_code: str = Field(pattern=r"^[A-TV-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?$")
    hcpcs_code: str = Field(pattern=r"^[A-Z][0-9]{4}$")
    auth_number: Optional[str] = None


class Faults(BaseModel):
    before_commit: int = 0   # next N requests fail with 503 before anything is saved
    after_commit: int = 0    # next N requests are saved, then the response is "lost" (503)


def create_app() -> FastAPI:
    app = FastAPI(title="Mock intake API")
    app.state.by_key = {}  # idempotency key -> (request body, stored referral)
    app.state.faults = Faults()

    @app.post("/referrals", status_code=201)
    def create_referral(referral: Referral, response: Response, idempotency_key: str = Header(min_length=8)):
        faults, body = app.state.faults, referral.model_dump(mode="json")
        if faults.before_commit > 0:
            faults.before_commit -= 1
            raise HTTPException(503, "temporarily unavailable")
        if idempotency_key in app.state.by_key:
            first_body, stored = app.state.by_key[idempotency_key]
            if first_body != body:
                raise HTTPException(409, "Idempotency-Key was already used with a different referral")
            response.status_code = 200  # replay: nothing new is created
        else:
            stored = {"referral_id": f"REF-{len(app.state.by_key) + 1:05d}", **body}
            app.state.by_key[idempotency_key] = (body, stored)
        if faults.after_commit > 0:
            faults.after_commit -= 1
            raise HTTPException(503, "saved, but the response was lost")
        return stored

    @app.get("/referrals")
    def list_referrals():
        return [stored for _, stored in app.state.by_key.values()]

    @app.post("/_faults")  # test/demo control: make the next requests fail
    def set_faults(faults: Faults):
        app.state.faults = faults
        return faults

    return app


app = create_app()
