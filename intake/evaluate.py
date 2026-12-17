"""Evaluation over the synthetic packets -> results/*.json.

    uv run python -m intake.evaluate                                   # in-process mock intake API
    uv run python -m intake.evaluate --ehr-url http://127.0.0.1:18500  # against a running mock server

Measures: field-level extraction accuracy (per field, per variant), validation
decisions against ground truth, the straight-through rate, and hand-off safety.
"""
import argparse
import json
import os
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import httpx

from intake.extract import DEFAULT_LABELS, FIELDS, get_extractor
from intake.handoff import submit, to_payload
from intake.pipeline import process
from intake.validate import load_rules, validate

ROOT = Path(__file__).resolve().parent.parent


def _norm(value):
    return " ".join(value.casefold().split()) if isinstance(value, str) else value


def _rate(hits: int, total: int):
    return round(hits / total, 4) if total else None


def evaluate(packet_dir: Path, label_files, extractor_name: str, client: httpx.Client, inject_faults: bool) -> dict:
    rules, extractor = load_rules(), get_extractor(extractor_name, label_files)
    truths = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(packet_dir.glob("pkt-*.json"))]
    variants = list(dict.fromkeys(t["variant"] for t in truths))

    packets, accepted = [], []
    hits = defaultdict(Counter)        # variant -> field -> correct count
    flow = defaultdict(Counter)        # variant -> outcome counts
    on_truth = Counter()               # validator given the true fields (isolates rules from extraction)
    for truth in truths:
        today, variant, expected = date.fromisoformat(truth["as_of"]), truth["variant"], set(truth["expected_rules"])
        result = process(packet_dir / f"{truth['packet_id']}.pdf", extractor, rules, today)
        correct = {f: _norm(result["fields"][f]) == _norm(truth["fields"][f]) for f in FIELDS}
        found = {f["rule"] for f in result["findings"]}
        for f in FIELDS:
            hits[variant][f] += correct[f]

        truth_rules = {f.rule for f in validate(truth["fields"], rules, today)}
        on_truth["decision_correct"] += bool(truth_rules) == bool(expected)
        on_truth["rules_exact"] += truth_rules == expected

        c = flow[variant]
        c["packets"] += 1
        c["should_go_through"] += truth["expected_decision"] == "accept"
        c["decision_correct"] += result["decision"] == truth["expected_decision"]
        if result["decision"] == "accept":
            accepted.append((truth, result, all(correct.values())))
        elif truth["expected_decision"] == "accept":
            c["wrongly_held"] += 1
        else:
            c["correctly_held"] += 1
            c["held_for_expected_reason"] += expected <= found
        packets.append({"packet_id": truth["packet_id"], "variant": variant, "scenario": truth["scenario"],
                        "expected_decision": truth["expected_decision"], "decision": result["decision"],
                        "expected_rules": sorted(expected), "found_rules": sorted(found),
                        "wrong_fields": [f for f in FIELDS if not correct[f]]})

    # Hand-off: every accepted referral goes to the intake API, then the whole batch is sent a second time.
    # duplicates = referrals the API holds beyond one per packet we sent.
    client.post("/_faults", json={"before_commit": 0, "after_commit": 0}).raise_for_status()
    before = len(client.get("/referrals").json())
    faults_injected = 0
    outcomes, attempts = Counter(), 0
    for n, (truth, result, all_correct) in enumerate(accepted):
        if inject_faults and n % 5 == 0:
            # this referral's first request fails outright; its second is saved but the response is lost
            client.post("/_faults", json={"before_commit": 1, "after_commit": 1}).raise_for_status()
            faults_injected += 2
        sent = submit(client, to_payload(result["packet_id"], result["fields"]), base_delay=0.05)
        outcomes[sent["status"]] += 1
        attempts += sent["attempts"]
        if sent["status"] == "accepted":
            c = flow[truth["variant"]]
            c["went_through"] += 1
            c["went_through_all_fields_correct"] += all_correct
            c["went_through_with_wrong_field"] += not all_correct
            c["wrongly_passed"] += truth["expected_decision"] == "hold"
    after_first = len(client.get("/referrals").json())
    replay = Counter(submit(client, to_payload(r["packet_id"], r["fields"]))["status"] for _, r, _ in accepted)
    in_system = [r["packet_id"] for r in client.get("/referrals").json()]
    after_replay = len(in_system)
    ours = [pid for pid in in_system if pid in {r["packet_id"] for _, r, _ in accepted}]

    keys = ["packets", "should_go_through", "went_through", "went_through_all_fields_correct",
            "went_through_with_wrong_field", "wrongly_passed", "wrongly_held", "correctly_held",
            "held_for_expected_reason", "decision_correct"]
    total = Counter()
    by_variant = {}
    for v in variants:
        by_variant[v] = {k: flow[v][k] for k in keys}
        by_variant[v]["field_accuracy"] = _rate(sum(hits[v].values()), flow[v]["packets"] * len(FIELDS))
        by_variant[v]["straight_through_rate"] = _rate(flow[v]["went_through"], flow[v]["packets"])
        total.update(by_variant[v] | {"field_accuracy": 0, "straight_through_rate": 0})
    overall = {k: total[k] for k in keys}
    overall["field_accuracy"] = _rate(sum(sum(h.values()) for h in hits.values()), len(truths) * len(FIELDS))
    overall["straight_through_rate"] = _rate(overall["went_through"], len(truths))
    overall["straight_through_ceiling"] = _rate(overall["should_go_through"], len(truths))

    return {
        "meta": {"packets": len(truths), "as_of": truths[0]["as_of"], "extractor": extractor_name,
                 "label_files": [Path(p).name for p in label_files], "fields_scored": FIELDS},
        "overall": overall,
        "by_variant": by_variant,
        "field_accuracy": {f: {v: _rate(hits[v][f], flow[v]["packets"]) for v in variants}
                           | {"all": _rate(sum(hits[v][f] for v in variants), len(truths))} for f in FIELDS},
        "validator_on_true_fields": {"packets": len(truths), **on_truth},
        "handoff": {"submitted": len(accepted), **{k: outcomes[k] for k in ("accepted", "rejected", "failed")},
                    "faults_injected": faults_injected, "http_attempts": attempts,
                    "referrals_created": after_first - before, "replayed": sum(replay.values()),
                    "replay_accepted": replay["accepted"], "referrals_created_by_replay": after_replay - after_first,
                    "duplicates": len(ours) - len(set(ours))},
        "claude_extractor": {"status": "evaluated" if extractor_name == "claude" else "not_evaluated",
                             "reason": None if extractor_name == "claude" else
                             ("this run used the rule-based extractor" if os.environ.get("ANTHROPIC_API_KEY")
                              else "ANTHROPIC_API_KEY was not set; no document content was sent anywhere")},
        "packets": packets,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packets", type=Path, default=ROOT / "data" / "packets")
    parser.add_argument("--labels", type=Path, nargs="+", default=DEFAULT_LABELS)
    parser.add_argument("--extractor", choices=["rules", "claude"], default="rules")
    parser.add_argument("--ehr-url", help="base URL of a running mock intake API (default: in-process)")
    parser.add_argument("--inject-faults", action="store_true", help="make the intake API fail two requests for every fifth referral")
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "evaluation.json")
    args = parser.parse_args()

    if args.ehr_url:
        client = httpx.Client(base_url=args.ehr_url, timeout=10)
    else:
        from fastapi.testclient import TestClient
        from intake.mock_ehr import create_app
        client = TestClient(create_app())
    with client:
        results = evaluate(args.packets, args.labels, args.extractor, client, args.inject_faults)
    results["meta"]["intake_api"] = args.ehr_url or "in-process"
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps({k: results[k] for k in ("overall", "validator_on_true_fields", "handoff")}, indent=2))
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
