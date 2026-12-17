"""Validation: extracted fields + payer rules file -> plain-language findings for staff.

No findings means the referral can go straight through. Each finding carries the
reason and the next action, both worded in config/payer_rules.yaml.
"""
import re
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULES = ROOT / "config" / "payer_rules.yaml"


@dataclass
class Finding:
    rule: str      # stable code, e.g. "missing:signed", "auth_required"
    reason: str    # what is wrong, in plain language
    action: str    # what staff should do next

    dict = asdict


def load_rules(path: Path = DEFAULT_RULES) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def validate(fields: dict, rules: dict, today: date, readable: bool = True) -> list[Finding]:
    messages = rules["staff_messages"]

    def finding(rule: str, template: dict, **values) -> Finding:
        return Finding(rule, template["reason"].format(**values), template["action"].format(**values))

    if not readable:
        return [finding("unreadable", messages["unreadable"])]

    payer = fields.get("payer")
    payer_rules = rules["payers"].get(payer)
    cfg = {**rules["defaults"], **(payer_rules or {})}
    found = [finding(f"missing:{name}", messages["missing"][name])
             for name in cfg["required_fields"] if fields.get(name) in (None, "", False)]
    if len(found) >= cfg["unrecognized_form_min_missing"]:
        # this many blanks means we failed to read the form, not that the office left everything out
        return [finding("unrecognized_form", messages["unrecognized_form"], count=len(found))]

    if payer and payer_rules is None:
        found.append(finding("unknown_payer", messages["unknown_payer"], payer=payer))

    dx = fields.get("diagnosis_code")
    if dx and not re.match(cfg["diagnosis_code_pattern"], dx):
        found.append(finding("diagnosis_format", messages["diagnosis_format"], value=dx))

    hcpcs = fields.get("hcpcs_code")
    if hcpcs in cfg["auth_required_hcpcs"] and not fields.get("auth_number"):
        found.append(finding("auth_required", messages["auth_required"], payer=payer, hcpcs=hcpcs))

    if fields.get("referral_date"):
        age = (today - date.fromisoformat(fields["referral_date"])).days
        if age > cfg["max_referral_age_days"]:
            found.append(finding("referral_too_old", messages["referral_too_old"], payer=payer, days=age,
                                 max_days=cfg["max_referral_age_days"]))

    if fields.get("coverage_end") and date.fromisoformat(fields["coverage_end"]) < today:
        found.append(finding("insurance_inactive", messages["insurance_inactive"], date=fields["coverage_end"]))
    return found
