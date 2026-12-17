# Referral intake: implementation guide

For: the intake team and practice manager at Example Valley Home Medical Supply (a fictional customer).
This is the guide you keep after go-live. It explains what the workflow does, what your staff will see, how
to change the rules yourselves, and what it cannot do.

Measured performance is in the project README under "Measured results". This guide does not repeat the numbers.

## 1. What the workflow does

When a referral packet arrives (order form, clinical note, insurance card copy), the workflow does three things:

1. **Reads it.** It pulls out the patient name and date of birth, insurance and member ID, coverage end date,
   referring provider and provider ID, referral date, diagnosis code, equipment (HCPCS) code, authorisation
   number, and whether the physician signed.
2. **Checks it** against the rules for that patient's insurance:
   - Is anything required missing (for example the signature)?
   - Is the diagnosis code in ICD-10 format?
   - Does this insurance need prior authorisation for this equipment, and is there an authorisation number?
   - Is the referral recent enough for this insurance?
   - Is the coverage on the card still active?
3. **Decides.**
   - If every check passes, the referral is sent to your intake system automatically. Nobody has to touch it.
   - If any check fails, the referral is **held**. It is not sent. Staff see why, and what to do next.

The workflow never fills in a blank or corrects a value on its own. If it is not sure, it holds.

## 2. What staff see when a referral is held

Each held referral shows the patient, the insurance, a numbered list of reasons, and a next step for each
reason. These are real outputs from the demo packets (all patients are fictional):

```
HELD   pkt-008  Ember Fauxley / Harborlight Health Plan
  1. The physician signature is missing.
     Next step: Request missing signature from the referring office (fax the order form back for signature).
```

```
HELD   pkt-009  Dune Demoford / Harborlight Health Plan
  1. Harborlight Health Plan requires prior authorisation for E0601 and no authorisation number is on the packet.
     Next step: Start a prior authorisation with Harborlight Health Plan, or request the authorisation number from the referring office.
```

```
HELD   pkt-010  Fern Testerly / Pinecrest Mutual
  1. The referral is 188 days old; Pinecrest Mutual accepts referrals up to 90 days old.
     Next step: Request an updated, re-dated order from the referring office.
```

A referral can be held for more than one reason; all of them are listed so the referring office is contacted once.

Two holds mean "the workflow could not read this", not "the referring office left something out":

```
HELD   pkt-070  unknown patient / unknown payer
  1. This packet is an image-only scan and could not be read automatically.
     Next step: Key the referral in by hand from the fax image.
```

```
HELD   pkt-031  unknown patient / unknown payer
  1. 10 required fields could not be found; this looks like a form layout we have not been set up to read.
     Next step: Key the referral in by hand, and send the form to your implementation contact so its labels can be added.
```

A referral that passes looks like this:

```
READY  pkt-001  Dune Placeholder / Harborlight Health Plan
  All checks passed. Ready to send to the intake system.
```

## 3. How to change payer rules

All rules are in one text file: `config/payer_rules.yaml`. You can open it in any text editor. Changes take
effect the next time the workflow runs. No programming is needed.

Keep the indentation (spaces at the start of lines) exactly as it is; the file uses it to know what belongs
to what.

### Change how old a referral may be

Find the payer and change the number of days:

```yaml
payers:
  Harborlight Health Plan:
    max_referral_age_days: 60
```

If a payer has no `max_referral_age_days` line, the number under `defaults` applies.

### Change which equipment needs prior authorisation

Add or remove HCPCS codes in the payer's list:

```yaml
  Pinecrest Mutual:
    auth_required_hcpcs: [E1390, E0260, K0001]
```

### Add a new payer

Add a block under `payers` with the name exactly as it appears on referrals:

```yaml
  New Example Plan:
    max_referral_age_days: 45
    auth_required_hcpcs: [E0601]
```

Until a payer is added, its referrals are held with "not one we have rules for".

### Change what staff are told

The wording is under `staff_messages`. Each entry has a `reason` and an `action`. Edit the text freely. Leave
words in curly braces such as `{payer}` or `{days}` as they are; they are filled in automatically.

```yaml
  missing:
    signed:
      reason: "The physician signature is missing."
      action: "Request missing signature from the referring office (fax the order form back for signature)."
```

### Make a field optional or required

The `required_fields` list under `defaults` is the list of things every referral must have. Remove a line to
stop holding referrals for it; add it back to start again.

### Before you save

Ask your implementation contact to run the checks (`uv run pytest`) after a change, or send them the edited
file. A typing slip in this file (a missing colon, a changed indent) stops the workflow from starting rather
than silently applying the wrong rule.

## 4. When a referring office uses a form we have not seen

The reader recognises forms by their printed labels ("Patient Name", "Member ID", and so on). The known
labels are listed in `config/field_labels.yaml`. If an office sends a form with different labels, its
referrals are held as "a form layout we have not been set up to read".

To fix it, send one example of the form to your implementation contact. They add that form's labels to the
labels file. This is a configuration change, not a software change; the README shows the measured before
and after for one such form.

## 5. What happens at hand-off

- Only referrals that pass every check are sent to your intake system.
- If your intake system is briefly unavailable, the workflow waits and tries again, up to four times.
- Each referral carries a unique key. If the same referral is sent twice (a retry after a timeout, or the
  whole batch being re-run), your intake system returns the referral it already has. It does not create a
  second one.
- If your intake system rejects a referral as malformed, it is not retried; it needs a person to look at it.
- If all attempts fail, the referral is reported as failed and can simply be sent again later.

This relies on your intake system honouring the `Idempotency-Key` header as the demo's stand-in system does.
That needs to be confirmed with your system's vendor before go-live (see checklist).

## 6. Rollout checklist

Before go-live

- [ ] Intake lead has reviewed every payer block in `payer_rules.yaml` against current payer policy.
- [ ] Intake lead has read and, where needed, reworded every staff message.
- [ ] Sample forms collected from the referring offices that send the most referrals; labels added for each.
- [ ] Intake system vendor has confirmed how duplicate submissions are prevented (idempotency key or equivalent).
- [ ] Test referrals (fictional patients only) sent into a test copy of the intake system and checked by hand.
- [ ] Decision made on who works the held queue, and how often.
- [ ] Decision made on how image-only faxes are handled (manual keying, or an added reading step).
- [ ] Privacy and security review completed by your compliance officer. This demo has not had one.

First two weeks (shadow mode)

- [ ] Workflow runs alongside the current manual process; nothing is sent to the intake system automatically.
- [ ] Each day, staff compare a sample of "ready" referrals with the fax, field by field, and log any mismatch.
- [ ] Each day, staff note held referrals that should not have been held, and why.
- [ ] Rules and labels adjusted from those notes.

Go-live

- [ ] Automatic hand-off switched on for typed forms from offices whose forms were verified in shadow mode.
- [ ] Weekly spot-check of sent referrals continues.
- [ ] One named person owns `payer_rules.yaml`; changes are dated and kept.

## 7. Known limits

Read these before relying on the workflow.

- **It cannot read image-only faxes.** A fax that arrives as a picture with no text behind it is held for
  manual keying every time. An optional reader that uses the Claude API is included in the code for this, but
  it has not been tested in this project and it sends the document to an outside service, which needs your
  compliance sign-off first.
- **Handwriting is unreliable.** When a handwritten value cannot be understood (for example a date with an
  unclear digit), the referral is held and the message says the value is "missing or could not be read";
  check the fax before calling the referring office. Worse, a handwritten value that is read wrong but still
  looks valid (a misspelled name, a wrong digit in a date) is **not** caught and will be sent through. The
  spot-checks in the rollout checklist exist for this reason.
- **A new form layout is held until its labels are added.** Expect a burst of holds whenever a referring
  office changes its form.
- **"Coverage active" comes from the card copy.** The workflow reads the coverage end date printed on the
  card. It does not ask the payer. A patient whose coverage ended early will not be caught.
- **Prior authorisation is checked, not obtained.** The workflow tells staff that authorisation is needed; it
  does not contact the payer.
- **The rules are only as current as the file.** Payer policies change. Nothing updates the file for you.
- **It has only been tested on made-up documents.** Every packet used to build and measure this workflow was
  generated by the project itself. Real results will differ and must be measured during shadow mode.
- **It is a demonstration, not a certified system.** No user accounts, audit trail or encryption. Do not use
  it with real patient information.
