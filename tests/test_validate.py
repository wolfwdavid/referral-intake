import pytest

from intake.validate import validate
from tests.conftest import TODAY


def codes(fields, rules, **kw):
    return [f.rule for f in validate(fields, rules, TODAY, **kw)]


def test_complete_referral_has_no_findings(fields, rules):
    assert codes(fields, rules) == []


@pytest.mark.parametrize("name,blank", [("patient_name", None), ("member_id", ""), ("signed", False),
                                         ("referral_date", None), ("hcpcs_code", None)])
def test_required_field_missing(fields, rules, name, blank):
    fields[name] = blank
    assert codes(fields, rules) == [f"missing:{name}"]


def test_missing_signature_tells_staff_to_request_it(fields, rules):
    fields["signed"] = False
    finding = validate(fields, rules, TODAY)[0]
    assert "signature is missing" in finding.reason
    assert finding.action.startswith("Request missing signature from the referring office")


@pytest.mark.parametrize("dx,ok", [("G47.33", True), ("J44.9", True), ("I50", True),
                                    ("327.23", False), ("G4733", False), ("M62.8l", False)])
def test_diagnosis_code_format(fields, rules, dx, ok):
    fields["diagnosis_code"] = dx
    assert codes(fields, rules) == ([] if ok else ["diagnosis_format"])


def test_authorisation_required_for_listed_codes_only(fields, rules):
    fields["auth_number"] = None
    assert codes(fields, rules) == ["auth_required"]           # Harborlight lists E0601
    fields["hcpcs_code"] = "E0143"
    assert codes(fields, rules) == []                          # walker: not on Harborlight's list
    fields.update(hcpcs_code="E0601", payer="Pinecrest Mutual")
    assert codes(fields, rules) == []                          # same code, payer that does not require it


def test_referral_age_limit_is_per_payer(fields, rules):
    fields["referral_date"] = "2026-10-02"                     # exactly 60 days before TODAY
    assert codes(fields, rules) == []
    fields["referral_date"] = "2026-10-01"                     # 61 days: over Harborlight's 60
    assert codes(fields, rules) == ["referral_too_old"]
    fields.update(payer="Pinecrest Mutual", auth_number=None)  # Pinecrest uses the 90-day default
    assert codes(fields, rules) == []


def test_insurance_must_be_active(fields, rules):
    fields["coverage_end"] = TODAY.isoformat()
    assert codes(fields, rules) == []
    fields["coverage_end"] = "2026-11-30"
    assert codes(fields, rules) == ["insurance_inactive"]


def test_unknown_payer_is_held(fields, rules):
    fields["payer"] = "Some Plan Nobody Configured"
    assert codes(fields, rules) == ["unknown_payer"]


def test_unreadable_scan_gets_one_clear_finding(fields, rules):
    assert codes(dict.fromkeys(fields), rules, readable=False) == ["unreadable"]


def test_mostly_empty_extraction_is_reported_as_unrecognised_form(fields, rules):
    assert codes(dict.fromkeys(fields), rules) == ["unrecognized_form"]


def test_every_finding_has_a_reason_and_an_action(fields, rules):
    fields.update(signed=False, diagnosis_code="327.23", auth_number=None, referral_date="2026-01-01",
                  coverage_end="2026-01-01")
    findings = validate(fields, rules, TODAY)
    assert len(findings) == 5
    assert all(f.reason and f.action and "{" not in f.reason + f.action for f in findings)


def test_rules_file_change_takes_effect_without_code_changes(fields, rules):
    edited = {**rules, "payers": {**rules["payers"], "Harborlight Health Plan": {"max_referral_age_days": 5}}}
    assert codes(fields, edited) == ["referral_too_old"]
