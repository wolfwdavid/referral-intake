
from pathlib import Path

import pytest

from intake.extract import ClaudeExtractor, RuleBasedExtractor, parse_date
from tests.conftest import FIELDS

ROOT_CONFIG = str(Path(__file__).resolve().parent.parent / "config") + "/"


def test_standard_layout_reads_every_field(packet):
    result = RuleBasedExtractor().extract(packet("A"))
    assert result.readable and result.fields == FIELDS


def test_alternate_layout_reads_every_field(packet):
    # label-above-value boxes, "LAST, FIRST" names, "Mar 7, 1958" dates, diagnosis only in the clinical note
    result = RuleBasedExtractor().extract(packet("B"))
    assert result.fields == FIELDS


@pytest.mark.parametrize("layout", ["A", "B"])
def test_blank_values_come_back_empty_not_borrowed_from_the_next_line(packet, layout):
    got = RuleBasedExtractor().extract(packet(layout, signed=False, auth_number=None, referral_date=None)).fields
    assert got["signed"] is False and got["auth_number"] is None and got["referral_date"] is None
    assert got["hcpcs_code"] == "E0601"


def test_missing_card_page_leaves_member_id_and_coverage_empty(packet):
    got = RuleBasedExtractor().extract(packet("A", member_id=None, coverage_end=None)).fields
    assert got["member_id"] is None and got["coverage_end"] is None


def test_diagnosis_text_without_a_code_is_not_mistaken_for_a_code(packet):
    assert RuleBasedExtractor().extract(packet("B", diagnosis_code=None)).fields["diagnosis_code"] is None


def test_image_only_scan_is_reported_unreadable(packet):
    result = RuleBasedExtractor().extract(packet("A", scan=True))
    assert not result.readable and not any(result.fields.values())


def test_unseen_layout_is_mostly_unread_until_its_labels_are_configured(packet):
    path = packet("C")
    default = RuleBasedExtractor().extract(path).fields
    assert default["patient_name"] is None and default["member_id"] is None
    configured = RuleBasedExtractor([ROOT_CONFIG + "field_labels.yaml", ROOT_CONFIG + "layout_c_labels.yaml"])
    assert configured.extract(path).fields == FIELDS


def test_handwritten_values_are_read_as_written_not_corrected(packet):
    # the fixture's handwriting turns "AUTH-555001" into a look-alike; the extractor must not silently "fix" it
    got = RuleBasedExtractor().extract(packet("A", hand=True)).fields
    assert got["payer"] == FIELDS["payer"] and got["member_id"] == FIELDS["member_id"]  # printed fields intact
    assert got != FIELDS


def test_two_digit_years():
    assert parse_date("3/7/58") == "1958-03-07"
    assert parse_date("11/18/26") == "2026-11-18"
    assert parse_date("11/18/Z6") is None


def test_claude_extractor_refuses_to_run_without_a_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        ClaudeExtractor()
