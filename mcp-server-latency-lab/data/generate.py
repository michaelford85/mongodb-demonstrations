"""Deterministic synthetic data generation for the MCP Server latency lab.

Model: an account-scoped, versioned configuration lookup.
Database ``mcp_latency_lab``, collection ``routing_rules``.

Document shape:
    _id          ObjectId (assigned at load time by seed_atlas.py)
    accountId    random 10-char lowercase alphanumeric string
    rule         { id, name, type, priority, conditions[], action{} }
    isCurrent    bool, exactly one version per (accountId, rule.id)
    version      int
    effectiveFrom, updatedAt  dates
    payload      variable-size sub-document (~0.5-4 KB)

Run:
    python data/generate.py --scale default --out data/generated

The output is a JSONL file, plus ``sample_lookups.json`` — a committed
fixture of real (accountId, rule.id) pairs from the generated data
(typical, many-version, and heavy accounts).

Everything here is synthetic. A fixed random seed makes generation
deterministic: the same seed and scale always produce the same documents
and the same fixture.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import string
from datetime import datetime, timedelta, timezone
from pathlib import Path

RULE_TYPES = ["geo", "device", "segment", "quota", "feature", "abtest"]
ENVS = ["prod", "staging", "dev"]
CONDITION_OPS = ["eq", "in", "range", "exists"]
ACTION_KINDS = ["forward", "block", "reroute", "tag"]

SCALES = {
    "small": {"accounts": 2_000, "rules_min": 3, "rules_max": 12, "versions_min": 1, "versions_max": 10},
    "default": {"accounts": 20_000, "rules_min": 3, "rules_max": 12, "versions_min": 1, "versions_max": 10},
    "large": {"accounts": 40_000, "rules_min": 3, "rules_max": 12, "versions_min": 1, "versions_max": 10},
}
HEAVY_ACCOUNTS = 5
HEAVY_RULES_PER_ACCOUNT = 900
HEAVY_VERSIONS_MAX = 4

BASE_EPOCH = datetime(2024, 1, 1, tzinfo=timezone.utc)

FIXTURE_PATH = Path(__file__).parent / "sample_lookups.json"


def _random_account_id(rng: random.Random) -> str:
    return "".join(rng.choice(string.ascii_lowercase + string.digits) for _ in range(10))


def _payload(rng: random.Random, target_bytes: int) -> dict:
    """A sub-document of roughly target_bytes when serialized as JSON."""
    doc: dict = {}
    filled = 0
    chunk = 48
    i = 0
    while filled < target_bytes:
        doc[f"k{i}"] = "".join(rng.choices(string.ascii_letters, k=chunk - 8))
        filled += chunk + len(str(i)) + 6
        i += 1
    return doc


def _make_rule(rng: random.Random, rule_type: str, env: str, n: int) -> dict:
    conditions = []
    for _ in range(rng.randint(1, 4)):
        op = rng.choice(CONDITION_OPS)
        cond: dict = {
            "field": rng.choice(["region", "deviceClass", "userSegment", "loadFactor", "channel"]),
            "op": op,
        }
        if op == "eq":
            cond["value"] = rng.choice(["a", "b", "c"])
        elif op == "in":
            cond["values"] = rng.sample(["a", "b", "c", "d", "e"], rng.randint(2, 4))
        elif op == "range":
            cond["min"] = rng.randint(0, 50)
            cond["max"] = rng.randint(51, 100)
        conditions.append(cond)
    return {
        "id": f"rule-{rule_type}-{env}-{n}",
        "name": f"{rule_type}-{env}-{n:04d}",
        "type": rule_type,
        "priority": rng.randint(1, 100),
        "conditions": conditions,
        "action": {
            "kind": rng.choice(ACTION_KINDS),
            "target": rng.choice(["edge-1", "edge-2", "edge-3", "none"]),
        },
    }


def iter_documents(scale: str, seed: int, fixture: dict[str, list]) -> "iter":
    """Yield documents deterministically, filling ``fixture`` in place.

    ``fixture`` maps kind -> list of {accountId, ruleId, versions} entries.
    It is fully populated by the end of iteration.
    """
    cfg = SCALES[scale]
    rng = random.Random(seed)

    def make_account(n_rules: int, versions_max: int, is_heavy: bool) -> list[dict]:
        account_id = _random_account_id(rng)
        docs = []
        used_rule_ids: set[str] = set()
        for _ in range(n_rules):
            rule_type = rng.choice(RULE_TYPES)
            env = rng.choice(ENVS)
            # draw n until rule-<type>-<env>-<n> is unique within the account;
            # the invariant "exactly one current version per (accountId, rule.id)"
            # requires unique rule ids per account
            while True:
                n = rng.randint(1, 9_999)
                candidate_id = f"rule-{rule_type}-{env}-{n}"
                if candidate_id not in used_rule_ids:
                    used_rule_ids.add(candidate_id)
                    break
            rule = _make_rule(rng, rule_type, env, n)
            n_versions = rng.randint(cfg["versions_min"], versions_max)
            current_version = rng.randint(1, n_versions)
            for version in range(1, n_versions + 1):
                effective = BASE_EPOCH + timedelta(days=version * 30 + rng.randint(0, 20))
                docs.append(
                    {
                        "accountId": account_id,
                        "rule": rule,
                        "isCurrent": version == current_version,
                        "version": version,
                        "effectiveFrom": effective,
                        "updatedAt": effective + timedelta(days=rng.randint(0, 5)),
                        "payload": _payload(rng, rng.randint(512, 4096)),
                    }
                )
            entry = {"accountId": account_id, "ruleId": rule["id"], "versions": n_versions}
            if is_heavy and len(fixture["heavy"]) < 2:
                fixture["heavy"].append(entry)
            elif n_versions >= 8 and len(fixture["many_version"]) < 2:
                fixture["many_version"].append(entry)
            elif 2 <= n_versions <= 5 and len(fixture["typical"]) < 4:
                fixture["typical"].append(entry)
        rng.shuffle(docs)
        return docs

    for _ in range(HEAVY_ACCOUNTS):
        yield from make_account(HEAVY_RULES_PER_ACCOUNT, HEAVY_VERSIONS_MAX, True)

    for _ in range(cfg["accounts"]):
        yield from make_account(rng.randint(cfg["rules_min"], cfg["rules_max"]), cfg["versions_max"], False)


def fixture_records(fixture: dict[str, list]) -> list[dict]:
    return [
        {"kind": kind, **entry}
        for kind in ("typical", "many_version", "heavy")
        for entry in fixture[kind]
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", choices=sorted(SCALES), default="default")
    parser.add_argument("--seed", type=int, default=int(os.environ.get("RANDOM_SEED", "42")))
    parser.add_argument("--out", default=str(Path(__file__).parent / "generated"))
    parser.add_argument(
        "--write-fixture",
        action="store_true",
        help="Write data/sample_lookups.json (only needed when regenerating the committed fixture)",
    )
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    fixture: dict[str, list] = {"typical": [], "many_version": [], "heavy": []}
    jsonl_path = out_dir / f"routing_rules_{args.scale}.jsonl"
    count = 0
    with jsonl_path.open("w") as fh:
        for doc in iter_documents(args.scale, args.seed, fixture):
            doc = dict(doc)
            doc["effectiveFrom"] = doc["effectiveFrom"].isoformat()
            doc["updatedAt"] = doc["updatedAt"].isoformat()
            fh.write(json.dumps(doc, separators=(",", ":")) + "\n")
            count += 1
            if count % 50_000 == 0:
                print(f"  generated {count:,} documents")

    if args.write_fixture:
        FIXTURE_PATH.write_text(
            json.dumps({"scale": args.scale, "seed": args.seed, "lookups": fixture_records(fixture)}, indent=2) + "\n"
        )
        print(f"Wrote fixture lookups to {FIXTURE_PATH}")
    print(f"Wrote {count:,} documents to {jsonl_path}")


if __name__ == "__main__":
    main()
