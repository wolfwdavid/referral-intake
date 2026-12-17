import random
from datetime import date

import pytest

from intake.generate import degrade, render
from intake.validate import load_rules

TODAY = date(2026, 12, 1)

# One fixed, fictional referral used across the tests. Harborlight requires authorisation for E0601.
FIELDS = dict(
    patient_name="Cedar Mockridge", patient_dob="1958-03-07", member_id="HLH-1234567",
    payer="Harborlight Health Plan", coverage_end="2027-06-30", referring_provider="Dr. Ima Fictional",
    provider_id="PRV-100200", referral_date="2026-11-20", diagnosis_code="G47.33", hcpcs_code="E0601",
    auth_number="AUTH-555001", signed=True,
)


def make_record(**changes):
    return dict(fields={**FIELDS, **changes}, item="CPAP device", dx_text="Obstructive sleep apnea",
                clinic="Example Ridge Family Practice", visit_date="2026-11-18",
                card_missing=changes.get("member_id", "x") is None)


@pytest.fixture
def fields():
    return dict(FIELDS)


@pytest.fixture(scope="session")
def rules():
    return load_rules()


@pytest.fixture
def packet(tmp_path):
    """packet(layout, scan=False, hand=False, **field_changes) -> path of a freshly rendered PDF."""
    def build(layout="A", scan=False, hand=False, **changes):
        doc = render(make_record(**changes), layout, hand=hand, rng=random.Random(7))
        if scan:
            doc = degrade(doc, random.Random(7))
        path = tmp_path / f"{layout}.pdf"
        doc.save(path)
        return path
    return build
