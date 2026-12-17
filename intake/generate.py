"""Synthetic referral packet generator.

Every name, ID, payer and clinic here is invented. Each packet is a 3-page PDF
(referral form, clinical note, insurance card) plus a ground-truth JSON file.

    uv run python -m intake.generate
"""
import io
import json
import random
from datetime import date, timedelta
from pathlib import Path

import pymupdf as fitz
import yaml
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
AS_OF = date(2026, 12, 1)  # fixed "today" so referral-age and coverage checks are reproducible
SEED = 20261201
FOOTER = "SYNTHETIC TEST DOCUMENT - fictional patient, provider and payer - not a real referral"

FIRST = ["Alder", "Briar", "Cedar", "Dune", "Ember", "Fern", "Garnet", "Harbor", "Indigo", "Juniper"]
LAST = ["Samplewood", "Mockridge", "Testerly", "Placeholder", "Fixturon", "Synthwell", "Demoford", "Fauxley"]
CLINICS = ["Example Ridge Family Practice", "Sample Creek Pulmonology", "Mockingbird Lane Internal Medicine"]
DOCTORS = ["Dr. Ima Fictional", "Dr. Nota Realperson", "Dr. Test Clinician"]
PAYER_PREFIX = {"Harborlight Health Plan": "HLH", "Pinecrest Mutual": "PCM", "Tri-River Community Plan": "TRC"}
# (HCPCS, item, ICD-10, diagnosis text, an old ICD-9 style code used for the malformed scenario)
ORDERS = [
    ("E0601", "CPAP device", "G47.33", "Obstructive sleep apnea", "327.23"),
    ("E1390", "Oxygen concentrator", "J44.9", "Chronic obstructive pulmonary disease", "496"),
    ("K0001", "Standard manual wheelchair", "M62.81", "Generalized muscle weakness", "728.87"),
    ("E0260", "Semi-electric hospital bed", "I50.9", "Heart failure, unspecified", "428.0"),
    ("E0143", "Folding wheeled walker", "R26.81", "Unsteadiness on feet", "781.2"),
]

VARIANTS = ["typed_standard", "typed_alternate", "unseen_layout", "handwritten", "low_quality_scan"]
# scenario -> rule codes the validator is expected to raise ([] means the referral should go straight through)
SCENARIOS = {
    "complete": [],
    "missing_signature": ["missing:signed"],
    "missing_auth_number": ["auth_required"],
    "stale_referral": ["referral_too_old"],
    "inactive_insurance": ["insurance_inactive"],
    "malformed_diagnosis": ["diagnosis_format"],
    "missing_member_id": ["missing:member_id", "missing:coverage_end"],  # card page not sent
    "missing_diagnosis": ["missing:diagnosis_code"],
    "missing_referral_date": ["missing:referral_date"],
}
PER_VARIANT = ["complete"] * 7 + [s for s in SCENARIOS if s != "complete"]

LAYOUTS = {
    "A": dict(title="PATIENT REFERRAL / DME ORDER FORM", date="us", stacked=False, dx_on_form=True, labels=dict(
        patient_name="Patient Name", patient_dob="Date of Birth", payer="Insurance", member_id="Member ID",
        referring_provider="Referring Provider", provider_id="Provider ID", referral_date="Referral Date",
        diagnosis_code="Diagnosis (ICD-10)", hcpcs_code="HCPCS Code", auth_number="Authorization Number",
        signed="Physician Signature", coverage_end="Coverage End Date")),
    "B": dict(title="DME REFERRAL", date="long", stacked=True, dx_on_form=False, labels=dict(
        patient_name="PT NAME", patient_dob="DOB", payer="INS CARRIER", member_id="MEMBER #",
        referring_provider="REFERRING MD", provider_id="PROVIDER NO.", referral_date="DATE OF REFERRAL",
        hcpcs_code="ITEM / HCPCS", auth_number="AUTH #", signed="MD SIGNATURE", coverage_end="COVERAGE THRU")),
    "C": dict(title="Equipment Order Request", date="iso", stacked=False, dx_on_form=True, labels=dict(
        patient_name="Beneficiary", patient_dob="Birth date", payer="Health plan", member_id="Subscriber no.",
        referring_provider="Ordering clinician", provider_id="Clinician ref", referral_date="Order written",
        diagnosis_code="Primary dx", hcpcs_code="Equipment code", auth_number="Approval ref",
        signed="Clinician sign-off", coverage_end="Plan termination")),
}
FORM_ORDER = ["patient_name", "patient_dob", "payer", "member_id", "referring_provider", "provider_id",
              "referral_date", "diagnosis_code", "hcpcs_code", "auth_number", "signed"]
HAND_FIELDS = {"patient_name", "patient_dob", "referral_date", "diagnosis_code", "auth_number"}
# characters a hurried hand makes look alike
CONFUSE = {"0": "O", "O": "0", "1": "l", "l": "1", "5": "S", "S": "5", "8": "B", "B": "8", "2": "Z", "7": "1"}


def make_record(rng: random.Random, scenario: str, rules: dict) -> dict:
    """One fictional referral. `fields` is the ground truth: what the packet actually says."""
    def needs_auth(payer, hcpcs):
        return hcpcs in rules["payers"][payer].get("auth_required_hcpcs", [])

    combos = [(p, o) for p in PAYER_PREFIX for o in ORDERS]
    if scenario == "missing_auth_number":
        combos = [(p, o) for p, o in combos if needs_auth(p, o[0])]
    payer, (hcpcs, item, dx, dx_text, icd9) = rng.choice(combos)
    doctor = rng.choice(DOCTORS)
    referral = AS_OF - timedelta(days=rng.randint(3, 25))
    fields = dict(
        patient_name=f"{rng.choice(FIRST)} {rng.choice(LAST)}",
        patient_dob=date(rng.randint(1940, 1990), rng.randint(1, 12), rng.randint(1, 28)).isoformat(),
        member_id=f"{PAYER_PREFIX[payer]}-{rng.randint(1000000, 9999999)}",
        payer=payer,
        coverage_end=(AS_OF + timedelta(days=rng.randint(30, 400))).isoformat(),
        referring_provider=doctor,
        provider_id=f"PRV-{rng.randint(100000, 999999)}",  # invented format, not an NPI
        referral_date=referral.isoformat(),
        diagnosis_code=dx,
        hcpcs_code=hcpcs,
        auth_number=f"AUTH-{rng.randint(100000, 999999)}" if needs_auth(payer, hcpcs) or rng.random() < 0.3 else None,
        signed=True,
    )
    if scenario == "missing_signature":
        fields["signed"] = False
    elif scenario == "missing_auth_number":
        fields["auth_number"] = None
    elif scenario == "stale_referral":
        fields["referral_date"] = (AS_OF - timedelta(days=rng.randint(120, 220))).isoformat()
    elif scenario == "inactive_insurance":
        fields["coverage_end"] = (AS_OF - timedelta(days=rng.randint(10, 200))).isoformat()
    elif scenario == "malformed_diagnosis":
        fields["diagnosis_code"] = icd9
    elif scenario == "missing_member_id":
        fields["member_id"] = fields["coverage_end"] = None
    elif scenario == "missing_diagnosis":
        fields["diagnosis_code"] = None
    elif scenario == "missing_referral_date":
        fields["referral_date"] = None
    return dict(fields=fields, item=item, dx_text=dx_text, clinic=rng.choice(CLINICS),
                visit_date=(referral - timedelta(days=2)).isoformat(), card_missing=scenario == "missing_member_id")


def _date(iso: str, style: str) -> str:
    d = date.fromisoformat(iso)
    return {"us": f"{d.month:02d}/{d.day:02d}/{d.year}", "long": f"{d:%b} {d.day}, {d.year}", "iso": iso,
            "short": f"{d.month}/{d.day}/{d.year % 100:02d}"}[style]


def _shown(rec: dict, layout: str, hand: bool, rng: random.Random) -> dict:
    """Field -> the string printed on the page ('' when blank)."""
    f, style = rec["fields"], LAYOUTS[layout]["date"]
    out = {k: (v or "") for k, v in f.items() if isinstance(v, str) or v is None}
    for k in ("patient_dob", "referral_date", "coverage_end"):
        if f[k]:
            out[k] = _date(f[k], "short" if hand and k in HAND_FIELDS else style)
    out["signed"] = f"/s/ {f['referring_provider']}" if f["signed"] else ""
    if layout == "B":
        first, last = f["patient_name"].split()
        out["patient_name"] = f"{last.upper()}, {first.upper()}"
        out["hcpcs_code"] = f"{rec['item']} - {f['hcpcs_code']}"
    if layout == "C":
        out["hcpcs_code"] = f"{f['hcpcs_code']} ({rec['item']})"
    if hand:  # simulate handwriting: half of the hand-filled values get one look-alike character
        for k in sorted(HAND_FIELDS):
            spots = [i for i, ch in enumerate(out[k]) if ch in CONFUSE]
            if spots and rng.random() < 0.5:
                i = rng.choice(spots)
                out[k] = out[k][:i] + CONFUSE[out[k][i]] + out[k][i + 1:]
    return out


def _page(doc, title):
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 60), title, fontsize=15, fontname="hebo")
    page.insert_text((72, 760), FOOTER, fontsize=7)
    return page


def _draw_fields(page, y, items, stacked, hand, rng):
    for i, (key, label, value) in enumerate(items):
        if stacked:  # small label above the value, in a two-column grid of boxes
            x, yy = 72 + (i % 2) * 240, y + (i // 2) * 48
            page.draw_rect(fitz.Rect(x - 4, yy - 11, x + 228, yy + 28), width=0.5)
            page.insert_text((x, yy), label, fontsize=7)
            if value:
                page.insert_text((x, yy + 18), value, fontsize=11)
        elif hand and key in HAND_FIELDS and value:  # printed label, value written in by hand
            page.insert_text((72, y + i * 28), f"{label}:", fontsize=11)
            page.insert_text((250 + rng.uniform(-6, 6), y + i * 28 + rng.uniform(-1.5, 1.5)), value,
                             fontsize=13, fontname="tiit")
        else:
            page.insert_text((72, y + i * 28), f"{label}: {value or '_______________'}", fontsize=11)


def render(rec: dict, layout: str, hand: bool = False, rng: random.Random | None = None) -> fitz.Document:
    rng = rng or random.Random(0)
    spec, f, shown = LAYOUTS[layout], rec["fields"], _shown(rec, layout, hand, rng)
    labels, doc = spec["labels"], fitz.open()

    page = _page(doc, spec["title"])
    page.insert_text((72, 84), f"To: Example Valley Home Medical Supply (fictional)    From: {rec['clinic']}", fontsize=9)
    page.insert_text((72, 98), "Fax: 555-0142", fontsize=9)
    items = [(k, labels[k], shown[k]) for k in FORM_ORDER if k in labels]
    _draw_fields(page, 140, items, spec["stacked"], hand, rng)

    page = _page(doc, "CLINICAL NOTE")
    code = f" ({f['diagnosis_code']})" if f["diagnosis_code"] else ""
    lines = [
        rec["clinic"], f"Re: {f['patient_name']}", f"Visit date: {_date(rec['visit_date'], spec['date'])}", "",
        f"Patient seen for evaluation of {rec['dx_text'].lower()}.",
        "Symptoms have persisted despite conservative management.",
        f"Face-to-face encounter completed; medical necessity for {rec['item'].lower()} is documented.", "",
        f"Assessment: {rec['dx_text']}{code}",
        f"Plan: Order {rec['item']} (HCPCS {f['hcpcs_code']}). Follow up in 6 weeks.",
    ]
    for i, line in enumerate(lines):
        page.insert_text((72, 100 + i * 20), line, fontsize=11)

    page = _page(doc, "INSURANCE CARD (copy)")
    if rec["card_missing"]:
        page.insert_text((72, 140), "No insurance card copy was received with this fax.", fontsize=11)
    else:
        items = [(k, labels[k], shown[k]) for k in ("payer", "member_id", "coverage_end")]
        _draw_fields(page, 140, items, spec["stacked"], False, rng)
        page.insert_text((72, 300), "Member services: 555-0100", fontsize=9)
    return doc


def degrade(doc: fitz.Document, rng: random.Random) -> fitz.Document:
    """Turn a clean PDF into an image-only, skewed, noisy 'bad fax' with no text layer."""
    out = fitz.open()
    for page in doc:
        pix = page.get_pixmap(dpi=80, colorspace=fitz.csGRAY)
        img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
        angle = rng.uniform(-4, 4) + (180 if rng.random() < 0.25 else 0)  # some pages fed upside down
        img = img.rotate(angle, expand=True, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
        img = Image.blend(img, Image.effect_noise(img.size, 60), 0.25)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=35)
        new = out.new_page(width=612, height=792)
        new.insert_image(new.rect, stream=buf.getvalue())
    return out


def render_variant(rec: dict, variant: str, index: int, rng: random.Random) -> fitz.Document:
    if variant == "typed_standard":
        return render(rec, "A")
    if variant == "typed_alternate":
        return render(rec, "B")
    if variant == "unseen_layout":
        return render(rec, "C")
    if variant == "handwritten":
        return render(rec, "A", hand=True, rng=rng)
    return degrade(render(rec, "AB"[index % 2]), rng)


def main(out_dir: Path = ROOT / "data" / "packets"):
    rules = yaml.safe_load((ROOT / "config" / "payer_rules.yaml").read_text(encoding="utf-8"))
    rng = random.Random(SEED)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("pkt-*"):
        old.unlink()
    n = 0
    for variant in VARIANTS:
        for i, scenario in enumerate(PER_VARIANT):
            n += 1
            packet_id = f"pkt-{n:03d}"
            rec = make_record(rng, scenario, rules)
            doc = render_variant(rec, variant, i, rng)
            doc.save(out_dir / f"{packet_id}.pdf", garbage=3, deflate=True)
            truth = dict(packet_id=packet_id, variant=variant, scenario=scenario, as_of=AS_OF.isoformat(),
                         fields=rec["fields"], expected_rules=SCENARIOS[scenario],
                         expected_decision="hold" if SCENARIOS[scenario] else "accept")
            (out_dir / f"{packet_id}.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
    print(f"wrote {n} packets ({len(VARIANTS)} variants x {len(PER_VARIANT)} scenarios) to {out_dir}")


if __name__ == "__main__":
    main()
