"""What the screens compute on the sample data, exported by apps/admin/src/data/*-export.test.ts."""

import json
from pathlib import Path
from typing import Any

FILE = Path(__file__).with_name("agreements_and_forms.json")


def expected(name: str = "agreements_and_forms") -> dict[str, Any]:
    return json.loads(FILE.with_name(f"{name}.json").read_text(encoding="utf-8"))


def without_empty(values: dict[str, Any]) -> dict[str, Any]:
    """JSON from the screens leaves out what is undefined; the API sends null."""
    return {k: v for k, v in values.items() if v is not None}
