"""Extraction: PDF packet -> referral fields.

Two implementations behind one small interface (`.extract(pdf_path) -> Extraction`):
  RuleBasedExtractor  default, offline, deterministic: PDF text layer + label patterns.
  ClaudeExtractor     optional, sends the PDF to the Claude API. Only usable when
                      ANTHROPIC_API_KEY is set; never called otherwise.
"""
import base64
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Protocol

import pymupdf
import yaml
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LABELS = [ROOT / "config" / "field_labels.yaml"]
FIELDS = ["patient_name", "patient_dob", "member_id", "payer", "coverage_end", "referring_provider",
          "provider_id", "referral_date", "diagnosis_code", "hcpcs_code", "auth_number", "signed"]
DATE_FIELDS = {"patient_dob", "coverage_end", "referral_date"}
# two-digit-year format first: "%Y" would happily read "11/18/26" as the year 26
DATE_FORMATS = ["%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d", "%b %d, %Y", "%B %d, %Y", "%m-%d-%Y"]


@dataclass
class Extraction:
    fields: dict      # every name in FIELDS -> value or None; dates are ISO strings, signed is a bool
    readable: bool    # False when the extractor could not read the document at all


class Extractor(Protocol):
    def extract(self, pdf_path: Path) -> Extraction: ...


def parse_date(text: str) -> Optional[str]:
    for fmt in DATE_FORMATS:
        try:
            d = datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
        if fmt == "%m/%d/%y" and d.year > 2030:  # two-digit year: 31-99 means 19xx
            d = d.replace(year=d.year - 100)
        return d.isoformat()
    return None


def _clean(field: str, raw: str):
    value = raw.strip(" _\t")
    if field == "signed":
        return bool(re.search(r"[A-Za-z]", value))
    if not value:
        return None
    if field in DATE_FIELDS:
        return parse_date(value)
    if field == "patient_name" and "," in value:  # "LAST, FIRST" -> "First Last"
        last, first = (part.strip() for part in value.split(",", 1))
        return f"{first} {last}".title()
    if field == "diagnosis_code":  # "Obstructive sleep apnea (G47.33)" or "G47.33"; text with no code -> None
        inside = re.search(r"\(([^)]+)\)", value)
        token = inside.group(1) if inside else value.split()[0]
        return token if re.search(r"\d", token) else None
    if field == "hcpcs_code":
        code = re.search(r"\b[A-Z]\d{4}\b", value)
        return code.group(0) if code else None
    return value


class RuleBasedExtractor:
    def __init__(self, label_files=DEFAULT_LABELS):
        self.field_for = {}
        for path in label_files:
            for field, labels in yaml.safe_load(Path(path).read_text(encoding="utf-8")).items():
                for label in labels:
                    self.field_for[label.lower()] = field
        alternatives = "|".join(re.escape(label) for label in sorted(self.field_for, key=len, reverse=True))
        # "Label: value" on one line, or the label alone with the value on the next line
        self.label_re = re.compile(rf"^({alternatives})\s*(?::\s*(.*))?$", re.IGNORECASE)

    def extract(self, pdf_path: Path) -> Extraction:
        with pymupdf.open(pdf_path) as doc:
            pages = [[ln.strip() for ln in page.get_text().splitlines() if ln.strip()] for page in doc]
        fields = dict.fromkeys(FIELDS)
        if sum(len(ln) for lines in pages for ln in lines) < 20:  # image-only scan: no text layer to read
            return Extraction(fields, readable=False)
        for lines in pages:
            for i, line in enumerate(lines):
                match = self.label_re.match(line)
                if not match:
                    continue
                field, raw = self.field_for[match.group(1).lower()], match.group(2) or ""
                # nothing after the label (not even a blank "____" line): the value is on the next line,
                # unless the next line is itself a label (an empty box) or the page ends
                if not raw and i + 1 < len(lines) and not self.label_re.match(lines[i + 1]):
                    raw = lines[i + 1]
                if fields[field] in (None, False):  # first non-empty value wins (form before card)
                    fields[field] = _clean(field, raw)
        return Extraction(fields, readable=True)


class ReferralFields(BaseModel):
    """Output schema for the Claude extractor (mirrors FIELDS)."""
    patient_name: Optional[str]
    patient_dob: Optional[str]
    member_id: Optional[str]
    payer: Optional[str]
    coverage_end: Optional[str]
    referring_provider: Optional[str]
    provider_id: Optional[str]
    referral_date: Optional[str]
    diagnosis_code: Optional[str]
    hcpcs_code: Optional[str]
    auth_number: Optional[str]
    signed: bool


CLAUDE_PROMPT = """This PDF is a faxed referral packet for a medical-equipment supplier: a referral/order form, \
a clinical note and an insurance card page. Pages may be skewed, upside down, noisy or partly handwritten.

Extract the referral fields. Rules:
- Copy values exactly as written; do not correct or guess. Use null when a value is blank or absent.
- Dates as YYYY-MM-DD. patient_name as "First Last".
- diagnosis_code is the ICD code only; hcpcs_code is the 5-character equipment code only.
- coverage_end is the coverage end date on the insurance card.
- signed is true only if the physician signature line is filled in."""


class ClaudeExtractor:
    """Not evaluated in this repository unless ANTHROPIC_API_KEY is set (see README)."""
    model = "claude-sonnet-5-5"

    def __init__(self):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY is not set; the Claude extractor is unavailable.")
        import anthropic  # optional dependency: uv sync --extra claude
        self.client = anthropic.Anthropic()

    def extract(self, pdf_path: Path) -> Extraction:
        pdf_b64 = base64.standard_b64encode(Path(pdf_path).read_bytes()).decode("ascii")
        response = self.client.messages.parse(
            model=self.model,
            max_tokens=4096,
            messages=[{"role": "user", "content": [
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_b64}},
                {"type": "text", "text": CLAUDE_PROMPT},
            ]}],
            output_format=ReferralFields,
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            return Extraction(dict.fromkeys(FIELDS), readable=False)  # falls through to manual review
        return Extraction(response.parsed_output.model_dump(), readable=True)


def get_extractor(name: str = "rules", label_files=DEFAULT_LABELS) -> Extractor:
    return ClaudeExtractor() if name == "claude" else RuleBasedExtractor(label_files)
