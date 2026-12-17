"""One packet through the workflow: extract -> validate -> decision.

    uv run python -m intake.pipeline data/packets/pkt-008.pdf --as-of 2026-12-01
"""
import argparse
from datetime import date
from pathlib import Path

from intake.extract import Extractor, get_extractor
from intake.validate import load_rules, validate


def process(pdf_path: Path, extractor: Extractor, rules: dict, today: date) -> dict:
    extraction = extractor.extract(pdf_path)
    findings = validate(extraction.fields, rules, today, extraction.readable)
    return {"packet_id": Path(pdf_path).stem, "fields": extraction.fields, "readable": extraction.readable,
            "decision": "hold" if findings else "accept", "findings": [f.dict() for f in findings]}


def staff_view(result: dict) -> str:
    """What intake staff see for one packet."""
    fields = result["fields"]
    who = f"{fields.get('patient_name') or 'unknown patient'} / {fields.get('payer') or 'unknown payer'}"
    if result["decision"] == "accept":
        return f"READY  {result['packet_id']}  {who}\n  All checks passed. Ready to send to the intake system."
    lines = [f"HELD   {result['packet_id']}  {who}"]
    for n, finding in enumerate(result["findings"], 1):
        lines += [f"  {n}. {finding['reason']}", f"     Next step: {finding['action']}"]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()
    print(staff_view(process(args.pdf, get_extractor(), load_rules(), args.as_of)))
