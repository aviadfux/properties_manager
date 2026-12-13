"""The API's answers that the screens read, recorded for the admin app's tests.

apps/admin/src/data/remote-parity.test.ts serves these answers in place of the API and checks that
src/data/remote.ts turns them into what the screens expect: the same fields as the sample data layer.
Database ids become the sample's ids (c1, p16…), and ids the sample does not know become x1, x2… in the
order they appear, so the file stays readable. All data is invented (app/demo/sample.json).

If the API's answers change shape, this test fails. Record them again with:
    UPDATE_API_RESPONSES=1 .venv/Scripts/python.exe -m pytest tests/test_api_responses.py
then run the admin tests.
"""

import json
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app import clock

FILE = Path(__file__).parent / "screens" / "api_responses.json"
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

# What the screens ask for, as remote.ts asks it, with sample ids in place of database ids.
REQUESTS: list[tuple[str, dict[str, str]]] = [
    ("/customers", {}),
    ("/customers/c1", {}),
    ("/properties", {}),
    ("/properties/p16", {}),
    ("/tenants", {}),
    ("/tenants/t1", {}),
    ("/issues", {}),
    ("/issues/i1", {}),
    ("/issues/i1/professional-options", {}),
    ("/professionals", {}),
    ("/professionals/pr1", {}),
    ("/cities", {}),
    ("/service-areas", {}),
    ("/form-templates", {}),
    ("/form-templates/ft1", {}),
    ("/forms/records", {"context": "customer"}),
    ("/forms/values", {"context": "customer", "recordId": "c1", "locale": "he"}),
    ("/organization", {}),
    ("/agreements", {}),
    ("/agreements/ag1", {}),
    ("/agreements/ag1/record", {"locale": "he"}),
    ("/payment-requests", {}),
    ("/reminder-rules", {}),
    ("/todo", {}),
    ("/dashboard", {}),
    ("/search", {"q": "כהן"}),
]


def key(path: str, query: dict[str, str]) -> str:
    """The same key remote-parity.test.ts builds from a request: path, then the query sorted by name."""
    qs = "&".join(f"{k}={v}" for k, v in sorted(query.items()))
    return f"{path}?{qs}" if qs else path


def _record(demo) -> dict[str, Any]:
    known: dict[str, str] = {}
    others: dict[str, str] = {}

    def to_db(value: str) -> str:
        return demo.id(value) if re.fullmatch(r"[a-z]+\d+", value) else value

    def sample_id(value: str) -> str:
        if value in known:
            return known[value]
        try:
            known[value] = demo.sid(value)
        except KeyError:
            known[value] = others.setdefault(value, f"x{len(others) + 1}")
        return known[value]

    def ids(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: ids(v) for k, v in value.items()}
        if isinstance(value, list):
            return [ids(v) for v in value]
        if isinstance(value, str) and UUID.match(value):
            return sample_id(value)
        return value

    out = {}
    for path, query in REQUESTS:
        db_path = "/".join(to_db(part) for part in path.split("/"))
        db_query = {k: to_db(v) if k == "recordId" else v for k, v in query.items()}
        out[key(path, query)] = ids(demo.get(f"/api{db_path}", db_query))
    return out


def shape(value: Any) -> Any:
    """The fields and their kinds, with the items of a list merged: what remote.ts relies on."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        merged: Any = None
        for item in value:
            merged = _merge(merged, shape(item))
        return [merged]
    return "null" if value is None else type(value).__name__


def _merge(a: Any, b: Any) -> Any:
    if a is None or a == "null":
        return b
    if b is None or b == "null":
        return a
    if isinstance(a, dict) and isinstance(b, dict):
        return {k: _merge(a.get(k), b.get(k)) for k in sorted(a.keys() | b.keys())}
    if isinstance(a, list) and isinstance(b, list):
        return [_merge(a[0], b[0])]
    return a


def test_recorded_answers_have_the_api_shape(demo, monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 11, 5, 9, 0, tzinfo=UTC))
    # A transfer waiting for verification, so the to-do list and the requests carry one too.
    r = demo.client.post(f"/api/payment-requests/{demo.id('rq4')}/payments", json={"amountMinor": 100000, "paidOn": "2026-11-04"})
    assert r.status_code == 201, r.text
    current = _record(demo)
    if os.environ.get("UPDATE_API_RESPONSES") == "1":
        FILE.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stored = json.loads(FILE.read_text(encoding="utf-8"))
    assert list(stored) == list(current)
    for name in current:
        assert shape(stored[name]) == shape(current[name]), name


def test_no_database_ids_in_the_recording():
    text = FILE.read_text(encoding="utf-8")
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text)
    assert uuid  # ids are uuids in the database, sample ids in the file
