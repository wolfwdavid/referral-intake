"""Render the measured sections of README.md from results/*.json (no numbers are typed by hand).

    uv run python -m intake.report
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def pct(x) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def table(header: list, rows: list) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return "\n".join(lines + ["| " + " | ".join(str(c) for c in row) + " |" for row in rows])


def headline(base: dict, with_labels: dict) -> str:
    o, v, h = base["overall"], base["by_variant"], base["handoff"]
    typed = [v["typed_standard"], v["typed_alternate"]]
    hand, scan, unseen, unseen2 = v["handwritten"], v["low_quality_scan"], v["unseen_layout"], with_labels["by_variant"]["unseen_layout"]
    return (
        f"**Measured on {o['packets']} synthetic referral packets with the offline rule-based extractor: "
        f"{o['went_through']} of the {o['should_go_through']} referrals that should go straight through reached the mock "
        f"intake system with no human touch, {o['wrongly_passed']} referrals that should have been held got through, and "
        f"{h['duplicates']} duplicate referrals were created across {h['faults_injected']} injected API failures plus a "
        f"full replay of the batch.**\n\n"
        f"Where it works and where it does not: clean typed forms {sum(t['went_through'] for t in typed)} of "
        f"{sum(t['should_go_through'] for t in typed)} through; handwriting-style forms {hand['went_through']} of "
        f"{hand['should_go_through']} (and {hand['went_through_with_wrong_field']} of those carried a wrong field into "
        f"the intake system); image-only low-quality scans {scan['went_through']} of {scan['should_go_through']}; a form "
        f"layout the configuration had not seen {unseen['went_through']} of {unseen['should_go_through']}, rising to "
        f"{unseen2['went_through']} of {unseen2['should_go_through']} after adding that form's labels to a YAML file "
        f"(no code change). Everything not sent through was held for staff with a reason and a next step."
    )


def results(base: dict, with_labels: dict) -> str:
    v, o, h, t = base["by_variant"], base["overall"], base["handoff"], base["validator_on_true_fields"]
    names = list(v)
    cols = ["packets", "should_go_through", "went_through", "went_through_with_wrong_field", "wrongly_passed", "wrongly_held"]
    by_variant = table(
        ["Variant", "Field accuracy", "Decision matches ground truth", "Packets", "Should go through", "Went through",
         "...with a wrong field", "Wrongly passed", "Wrongly held"],
        [[f"`{n}`", pct(d["field_accuracy"]), f"{d['decision_correct']}/{d['packets']}", *[d[c] for c in cols]]
         for n, d in [*v.items(), ("all", o)]])
    by_field = table(["Field", *[f"`{n}`" for n in names], "all"],
                     [[f"`{f}`", *[pct(acc[n]) for n in names], pct(acc["all"])] for f, acc in base["field_accuracy"].items()])
    u0, u1 = v["unseen_layout"], with_labels["by_variant"]["unseen_layout"]
    config = table(["Configuration", "`unseen_layout` field accuracy", "Went through / should go through", "Wrongly passed"],
                   [[" + ".join(f"`{f}`" for f in r["meta"]["label_files"]), pct(u["field_accuracy"]),
                     f"{u['went_through']}/{u['should_go_through']}", u["wrongly_passed"]]
                    for r, u in ((base, u0), (with_labels, u1))])
    handoff = table(["Hand-off measure", "Value"], [
        ["Referrals submitted to the mock intake API", h["submitted"]],
        ["Accepted / rejected / failed after retries", f"{h['accepted']} / {h['rejected']} / {h['failed']}"],
        ["Injected failures (half before saving, half after saving with the response lost)", h["faults_injected"]],
        ["HTTP attempts needed", h["http_attempts"]],
        ["Referrals created in the intake system", h["referrals_created"]],
        ["Whole batch replayed: submissions / new referrals created", f"{h['replayed']} / {h['referrals_created_by_replay']}"],
        ["Duplicate referrals", h["duplicates"]],
    ])
    claude = base["claude_extractor"]
    return "\n\n".join([
        f"Source: `results/evaluation.json` and `results/evaluation_layout_c_labels.json` "
        f"({o['packets']} packets, checks run as of {base['meta']['as_of']}, intake API: {base['meta']['intake_api']}).",
        "### Straight-through and decisions, by document variant", by_variant,
        f"Straight-through rate: {pct(o['straight_through_rate'])} of all packets ({o['went_through']}/{o['packets']}). "
        f"The ceiling is {pct(o['straight_through_ceiling'])} ({o['should_go_through']}/{o['packets']}), because the other "
        f"packets have a real defect and are supposed to be held.",
        "### Field-level extraction accuracy", by_field,
        "A field counts as correct when the extracted value equals the ground truth after trimming and ignoring case. "
        "A blank that is correctly read as blank counts as correct, which is why `auth_number` (legitimately absent on "
        "many packets) scores above zero even on documents the extractor cannot read at all.",
        "### Validation decisions",
        f"- Rules alone (validator given the true field values): decision correct on {t['decision_correct']}/{t['packets']} "
        f"packets, exact set of reasons correct on {t['rules_exact']}/{t['packets']}.\n"
        f"- End to end (validator given extracted values): decision correct on {o['decision_correct']}/{o['packets']}. "
        f"Of the {o['correctly_held']} defective packets that were held, {o['held_for_expected_reason']} were held for the "
        f"expected reason; the rest were held for a different one (unreadable scan, unrecognised form, or a misread field).",
        "### Hand-off to the mock intake API", handoff,
        "### Effect of a configuration-only change", config,
        "### Claude API extractor",
        f"Status: **{claude['status'].replace('_', ' ')}**" + (f" ({claude['reason']})." if claude["reason"] else "."),
    ])


def main():
    base = json.loads((ROOT / "results" / "evaluation.json").read_text(encoding="utf-8"))
    with_labels = json.loads((ROOT / "results" / "evaluation_layout_c_labels.json").read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name, text in (("headline", headline(base, with_labels)), ("results", results(base, with_labels))):
        block = f"<!-- {name}:start -->\n{text}\n<!-- {name}:end -->"
        readme, n = re.subn(rf"<!-- {name}:start -->.*?<!-- {name}:end -->", lambda _: block, readme, flags=re.S)
        assert n == 1, f"README.md is missing the {name} markers"
    (ROOT / "README.md").write_text(readme, encoding="utf-8")
    print("README.md updated from results/")


if __name__ == "__main__":
    main()
