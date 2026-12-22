"""Israel's localities and the streets of each, from the government's open data (data.gov.il), so that a
street named after a person ("הרצל", "בן גוריון") is known to be a street, and a city to be a city.

The lists are public data, kept in the repository (app/redaction/places.json, refreshed with
`uv run python -m app.cli places-update`), so reading a contract never depends on the site. Names are
compared after `normalize`: quotes and dashes unified, spaces collapsed.
"""

import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from functools import cache
from pathlib import Path

PLACES_FILE = Path(__file__).with_name("places.json")
API = "https://data.gov.il/api/3/action/datastore_search"
STREETS_RESOURCE = "9ad3862c-8391-4b2f-84a4-2d4c68625f4b"  # רשימת רחובות בישראל - מתעדכן (dataset 321)
LOCALITIES_RESOURCE = "5c78e9fa-c2e2-4771-93ff-7f400a12f7ba"  # רשימת ישובים בישראל - מתעדכן (citiesandsettelments)
LOCALITY_ITSELF = 9000  # in the streets list, the row that names the locality, not a street

_QUOTES = str.maketrans({"״": '"', "”": '"', "“": '"', "׳": "'", "’": "'", "`": "'", "–": "-", "—": "-", "־": "-"})


def normalize(name: str) -> str:
    return re.sub(r"\s+", " ", name.translate(_QUOTES)).strip(" -")


def _written_forms(official: str) -> set[str]:
    """How contracts write a locality besides its official name: "תל אביב" for "תל אביב - יפו", "קריית" for
    "קרית", a dash as a space ("מודיעין מכבים רעות")."""
    forms = {official, official.replace("-", " "), official.replace(" - ", "-")}
    if " - " in official:
        forms.add(official.split(" - ")[0])
    forms |= {f.replace(" ", "-") for f in forms if " - " not in f}  # "תל-אביב", "רמת-גן"
    forms |= {f.replace("קרית", "קריית") for f in forms}
    return {normalize(re.sub(r"\s+", " ", f)) for f in forms}


@dataclass(frozen=True)
class Places:
    localities: dict[str, str]  # as written → official name
    streets: dict[str, frozenset[str]]  # official locality → its streets
    all_streets: frozenset[str]

    def locality(self, name: str) -> str | None:
        """The official name of a locality as a contract writes it, or None."""
        return self.localities.get(normalize(name))

    def is_locality(self, name: str) -> bool:
        return self.locality(name) is not None

    def is_street(self, name: str, locality: str | None = None) -> bool:
        n = normalize(name)
        official = self.locality(locality) if locality else None
        if official in self.streets:
            return n in self.streets[official]
        return n in self.all_streets


@cache
def places() -> Places:
    data = json.loads(PLACES_FILE.read_text(encoding="utf-8"))
    streets = {loc: frozenset(names) for loc, names in data["streets"].items()}
    localities = {form: official for official in data["localities"] for form in _written_forms(official)}
    return Places(localities, streets, frozenset(n for names in streets.values() for n in names))


# ---------- refreshing the lists (development only, then committed) ----------


def _records(resource: str) -> list[dict]:
    out, offset = [], 0
    while True:
        query = urllib.parse.urlencode({"resource_id": resource, "limit": 32000, "offset": offset})
        with urllib.request.urlopen(f"{API}?{query}", timeout=60) as r:  # noqa: S310 — a fixed https address
            result = json.load(r)["result"]
        out += result["records"]
        offset += len(result["records"])
        if not result["records"] or offset >= result["total"]:
            return out


def build() -> dict:
    """Downloads both lists and returns what places.json holds."""
    localities = sorted({normalize(r["שם_ישוב"]) for r in _records(LOCALITIES_RESOURCE) if normalize(r["שם_ישוב"])})
    streets: dict[str, set[str]] = {}
    for r in _records(STREETS_RESOURCE):
        locality, street = normalize(r["שם_ישוב"]), normalize(r["שם_רחוב"])
        if locality and street and int(r["סמל_רחוב"]) != LOCALITY_ITSELF:
            streets.setdefault(locality, set()).add(street)
    return {
        "source": "data.gov.il: רשימת ישובים בישראל, רשימת רחובות בישראל (Israel's open government data)",
        "localities": localities,
        "streets": {loc: sorted(names) for loc, names in sorted(streets.items())},
    }


def write(data: dict) -> None:
    PLACES_FILE.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
