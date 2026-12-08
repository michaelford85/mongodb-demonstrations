import json
from pathlib import Path

from data.generate import SCALES, fixture_records, iter_documents


def test_deterministic_generation(tmp_path):
    fixture_a, fixture_b = {"typical": [], "many_version": [], "heavy": []}, {
        "typical": [], "many_version": [], "heavy": []
    }
    docs_a = [d for d in iter_documents("small", 42, fixture_a)]
    docs_b = [d for d in iter_documents("small", 42, fixture_b)]
    assert len(docs_a) == len(docs_b) > 0
    assert docs_a == docs_b
    assert fixture_a == fixture_b


def test_exactly_one_current_version_per_account_rule(tmp_path):
    fixture: dict[str, list] = {"typical": [], "many_version": [], "heavy": []}
    seen: dict[tuple, int] = {}
    total = 0
    for doc in iter_documents("small", 42, fixture):
        key = (doc["accountId"], doc["rule"]["id"])
        if doc["isCurrent"]:
            seen[key] = seen.get(key, 0) + 1
        total += 1
    assert total > 50_000  # small scale produces ~90k docs
    assert seen and all(count == 1 for count in seen.values())


def test_document_shape():
    fixture: dict[str, list] = {"typical": [], "many_version": [], "heavy": []}
    doc = next(iter_documents("small", 42, fixture))
    assert len(doc["accountId"]) == 10 and doc["accountId"].isalnum()
    assert doc["rule"]["id"].startswith("rule-")
    assert {"id", "name", "type", "priority", "conditions", "action"} <= set(doc["rule"].keys())
    assert isinstance(doc["payload"], dict) and doc["payload"]
    payload_bytes = len(json.dumps(doc["payload"]).encode())
    assert 300 <= payload_bytes <= 6000


def test_fixture_lookups_exist_in_generated_data():
    fixture_path = Path(__file__).resolve().parents[1] / "data" / "sample_lookups.json"
    if not fixture_path.exists():
        assert False, "committed data/sample_lookups.json missing"
    data = json.loads(fixture_path.read_text())
    fixture: dict[str, list] = {"typical": [], "many_version": [], "heavy": []}
    index: dict[tuple, int] = {}
    for doc in iter_documents(data["scale"], data["seed"], fixture):
        key = (doc["accountId"], doc["rule"]["id"])
        index[key] = index.get(key, 0) + 1
    kinds = {look["kind"] for look in data["lookups"]}
    assert {"typical", "many_version", "heavy"} <= kinds
    for look in data["lookups"]:
        key = (look["accountId"], look["ruleId"])
        assert key in index, f"fixture lookup {key} not in generated data"
        assert index[key] == look["versions"]
