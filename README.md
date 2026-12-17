# Referral intake workflow for a DME supplier (customer-implementation demo)

<!-- headline:start -->
**Measured on 75 synthetic referral packets with the offline rule-based extractor: 15 of the 35 referrals that should go straight through reached the mock intake system with no human touch, 0 referrals that should have been held got through, and 0 duplicate referrals were created across 6 injected API failures plus a full replay of the batch.**

Where it works and where it does not: clean typed forms 14 of 14 through; handwriting-style forms 1 of 7 (and 1 of those carried a wrong field into the intake system); image-only low-quality scans 0 of 7; a form layout the configuration had not seen 0 of 7, rising to 7 of 7 after adding that form's labels to a YAML file (no code change). Everything not sent through was held for staff with a reason and a next step.
<!-- headline:end -->

Independent portfolio project. The customer ("Example Valley Home Medical Supply"), its payers, patients and
providers are all fictional. Not affiliated with, or built with access to, any referral-automation vendor's product.

## What this demonstrates

This is built the way a customer implementation is built, not the way a model demo is built:

- **Data workflow, end to end.** Faxed packet (PDF) -> extracted fields -> payer checks -> either a held referral
  with a plain-language reason and next step for staff, or a structured referral written into the customer's system.
- **Configuration a customer can own.** Payer rules and the wording staff see live in one YAML file
  (`config/payer_rules.yaml`). Onboarding a new referring office's form is a YAML change too
  (`config/field_labels.yaml`); the results below measure the before and after of exactly that change.
- **API integration that is safe to retry.** The hand-off uses an idempotency key derived from the referral and
  retries with backoff. The tests and the evaluation include the awkward case: the customer's API saves the
  referral, the response is lost, and the retry must not create a second referral.
- **Systems design with a swappable part.** Extraction sits behind a one-method interface. The default is a
  deterministic, offline, rule-based extractor. A second implementation calls the Claude API and is only usable
  when an API key is present.
- **Honest measurement.** Every number in this README is rendered from `results/*.json` by `intake/report.py`.
  The weak spots (scans, handwriting, unseen forms) are measured and shown, not hidden.
- **A hand-over document.** `docs/implementation-guide.md` is the guide the customer's intake team would get.

## Workflow

```
 referral packet (PDF: order form + clinical note + insurance card)
        |
        v
 [1] EXTRACT   intake/extract.py     rule-based (default, offline)  |  Claude API (optional, needs key)
        |      -> 12 fields + "could this document be read at all?"
        v
 [2] VALIDATE  intake/validate.py    config/payer_rules.yaml: required fields, ICD-10 format,
        |                            prior-auth by payer + HCPCS, referral age, coverage active
        |
        +--> any finding  -> HELD: reason + next step for staff (wording comes from the YAML)
        |
        v  no findings
 [3] HAND OFF  intake/handoff.py     POST /referrals with Idempotency-Key, retry with backoff
        |
        v
 mock customer intake API  intake/mock_ehr.py (FastAPI): accepts complete referrals,
                           rejects malformed ones (422), replays instead of duplicating
```

`intake/generate.py` produces the synthetic packets and their ground truth; `intake/evaluate.py` scores the whole
flow against that ground truth.

## Measured results

<!-- results:start -->
Source: `results/evaluation.json` and `results/evaluation_layout_c_labels.json` (75 packets, checks run as of 2026-12-01, intake API: http://127.0.0.1:18500).

### Straight-through and decisions, by document variant

| Variant | Field accuracy | Decision matches ground truth | Packets | Should go through | Went through | ...with a wrong field | Wrongly passed | Wrongly held |
|---|---|---|---|---|---|---|---|---|
| `typed_standard` | 100% | 15/15 | 15 | 7 | 7 | 0 | 0 | 0 |
| `typed_alternate` | 100% | 15/15 | 15 | 7 | 7 | 0 | 0 | 0 |
| `unseen_layout` | 14% | 8/15 | 15 | 7 | 0 | 0 | 0 | 7 |
| `handwritten` | 83% | 9/15 | 15 | 7 | 1 | 1 | 0 | 6 |
| `low_quality_scan` | 7% | 8/15 | 15 | 7 | 0 | 0 | 0 | 7 |
| `all` | 61% | 55/75 | 75 | 35 | 15 | 1 | 0 | 20 |

Straight-through rate: 20% of all packets (15/75). The ceiling is 47% (35/75), because the other packets have a real defect and are supposed to be held.

### Field-level extraction accuracy

| Field | `typed_standard` | `typed_alternate` | `unseen_layout` | `handwritten` | `low_quality_scan` | all |
|---|---|---|---|---|---|---|
| `patient_name` | 100% | 100% | 0% | 60% | 0% | 52% |
| `patient_dob` | 100% | 100% | 0% | 67% | 0% | 53% |
| `member_id` | 100% | 100% | 7% | 100% | 7% | 63% |
| `payer` | 100% | 100% | 0% | 100% | 0% | 60% |
| `coverage_end` | 100% | 100% | 7% | 100% | 7% | 63% |
| `referring_provider` | 100% | 100% | 0% | 100% | 0% | 60% |
| `provider_id` | 100% | 100% | 0% | 100% | 0% | 60% |
| `referral_date` | 100% | 100% | 7% | 40% | 7% | 51% |
| `diagnosis_code` | 100% | 100% | 100% | 53% | 7% | 72% |
| `hcpcs_code` | 100% | 100% | 0% | 100% | 0% | 60% |
| `auth_number` | 100% | 100% | 47% | 80% | 53% | 76% |
| `signed` | 100% | 100% | 0% | 100% | 0% | 60% |

A field counts as correct when the extracted value equals the ground truth after trimming and ignoring case. A blank that is correctly read as blank counts as correct, which is why `auth_number` (legitimately absent on many packets) scores above zero even on documents the extractor cannot read at all.

### Validation decisions

- Rules alone (validator given the true field values): decision correct on 75/75 packets, exact set of reasons correct on 75/75.
- End to end (validator given extracted values): decision correct on 55/75. Of the 40 defective packets that were held, 23 were held for the expected reason; the rest were held for a different one (unreadable scan, unrecognised form, or a misread field).

### Hand-off to the mock intake API

| Hand-off measure | Value |
|---|---|
| Referrals submitted to the mock intake API | 15 |
| Accepted / rejected / failed after retries | 15 / 0 / 0 |
| Injected failures (half before saving, half after saving with the response lost) | 6 |
| HTTP attempts needed | 21 |
| Referrals created in the intake system | 15 |
| Whole batch replayed: submissions / new referrals created | 15 / 0 |
| Duplicate referrals | 0 |

### Effect of a configuration-only change

| Configuration | `unseen_layout` field accuracy | Went through / should go through | Wrongly passed |
|---|---|---|---|
| `field_labels.yaml` | 14% | 0/7 | 0 |
| `field_labels.yaml` + `layout_c_labels.yaml` | 100% | 7/7 | 0 |

### Claude API extractor

Status: **not evaluated** (ANTHROPIC_API_KEY was not set; no document content was sent anywhere).
<!-- results:end -->

### What the variants are

| Variant | What it is |
|---|---|
| `typed_standard` | Typed form, "Label: value" lines, MM/DD/YYYY dates. |
| `typed_alternate` | Different form: label-above-value boxes in two columns, "LAST, FIRST" names, "Mar 7, 1958" dates, diagnosis only in the clinical note. |
| `unseen_layout` | A third form whose labels ("Beneficiary", "Subscriber no.", ...) are deliberately absent from the default label configuration. |
| `handwritten` | Standard form with five fields filled in by "hand": italic script, two-digit years, and look-alike characters swapped in about half of them (1/l, 0/O, 5/S, 8/B, 2/Z, 7/1). The PDF keeps a text layer, so this simulates the output of handwriting recognition, not handwriting itself. |
| `low_quality_scan` | Standard or alternate form rasterised at low resolution, skewed, some pages upside down, noise and blur added, no text layer. |

Each variant has the same mix of scenarios: complete referrals plus one each of missing signature, missing
authorisation number, stale referral, inactive insurance, malformed (ICD-9 style) diagnosis code, missing
insurance card, missing diagnosis and missing referral date. The expected decision for a packet comes from the
defect the generator injected, not from running the validator.

### Reading the weak spots

- **Scans are not read at all.** The offline extractor needs a text layer. Every scan is held with one finding
  ("image-only scan") and goes to manual keying. The Claude API extractor is the intended path for these and it
  has not been evaluated here.
- **Handwriting-style ambiguity mostly stops the referral, and sometimes does not.** The extractor reads values
  as written and does not guess. A date like `11/2B/26` fails to parse and the referral is held, which costs
  staff time. A name with a swapped character still looks like a name, passes every check, and is written to the
  intake system wrong. The "...with a wrong field" column counts those. Nothing in this project catches them.
- **An unseen form is held, not misread.** With the default labels almost nothing is found, the validator
  reports one "unrecognised form" finding instead of a list of false "missing" fields, and the referral waits
  for a person. After the labels are added the same packets go through.
- **The typed-form numbers are an upper bound.** The extraction patterns and the typed templates were written
  together for this project. They show the plumbing works; they do not predict accuracy on real forms.

## Reproduce

Requires [uv](https://docs.astral.sh/uv/). Everything runs offline.

```bash
uv sync
uv run pytest                                  # extraction, every validation rule, hand-off idempotency/retry
uv run python -m intake.generate               # writes data/packets/*.pdf and ground-truth *.json (seeded)

# evaluation against a running mock intake API (any free port works)
uv run uvicorn intake.mock_ehr:app --port 18500 &
uv run python -m intake.evaluate --ehr-url http://127.0.0.1:18500 --inject-faults
# stop the server, then the configuration-change run (uses an in-process copy of the same API)
uv run python -m intake.evaluate --inject-faults \
    --labels config/field_labels.yaml config/layout_c_labels.yaml \
    --out results/evaluation_layout_c_labels.json
uv run python -m intake.report                 # rewrites the measured sections of this README

# one packet, as staff would see it
uv run python -m intake.pipeline data/packets/pkt-009.pdf --as-of 2026-12-01
```

Optional Claude API extractor (sends the packet PDF to the Claude API, model `claude-sonnet-5-5`):

```bash
uv sync --extra claude
export ANTHROPIC_API_KEY=...                   # without this the extractor refuses to start
uv run python -m intake.evaluate --extractor claude --out results/evaluation_claude.json
```

Outputs kept from the last run: `results/evaluation.json`, `results/evaluation_layout_c_labels.json`, the console
summaries next to them, `results/pytest_output.txt` and `results/mock_server.log`.

## Layout

```
config/payer_rules.yaml        payer rules + staff wording (the file a customer edits)
config/field_labels.yaml       form labels the rule-based extractor recognises
config/layout_c_labels.yaml    labels for the third form, used only in the second evaluation run
intake/generate.py             synthetic packets + ground truth
intake/extract.py              extractor interface, rule-based extractor, Claude API extractor
intake/validate.py             rules -> findings (reason + action)
intake/handoff.py              idempotent, retrying client
intake/mock_ehr.py             FastAPI stand-in for the customer's intake system
intake/pipeline.py             one packet end to end; staff view
intake/evaluate.py             evaluation -> results/*.json
intake/report.py               results/*.json -> README sections
docs/implementation-guide.md   customer-facing guide
tests/                         pytest suite
```

## Limits

- **Synthetic documents, not real faxes.** Every packet is generated by `intake/generate.py`. Real referrals have
  cover sheets, stamps, multi-patient faxes, crossed-out fields, real handwriting and hundreds of form layouts.
  None of the numbers above transfer to real documents.
- **No real patient data and no real identifiers.** Names, member IDs, provider IDs, clinics and payers are
  invented. Provider IDs use a made-up `PRV-` format, not NPIs. HCPCS and ICD-10 codes are from the public code
  sets; which payer requires authorisation for which code is invented.
- **Not a compliance-reviewed system.** No access control, audit log, encryption, retention policy or HIPAA
  review. The mock intake API keeps data in memory and has no authentication. Do not put real patient
  information through any of it.
- **No OCR.** The default extractor cannot read image-only documents.
- **The Claude API extractor is unevaluated** unless the results section above says otherwise. It was written
  against the current SDK documentation and checked only to the point of confirming the SDK method and response
  field exist; no request has been sent.
- **Insurance "active" is read off the card copy.** A real workflow would check eligibility with the payer.
- **No confidence scores.** A field that is read wrong but looks valid is not flagged.
- **A value that cannot be parsed is treated as missing.** Staff wording says "missing or could not be read" for
  dates, but the system does not know which.
- **Small evaluation set.** One seed, a few packets per scenario per variant; percentages move in large steps.
- **PyMuPDF is AGPL-licensed.** Fine for a demo; a commercial deployment would need its commercial licence or a
  different PDF library.
