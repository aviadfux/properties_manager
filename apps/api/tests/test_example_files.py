"""Example contracts made for this repository with invented people, numbers and addresses (tests/files), read
the way an upload is: each as a Word file and as the PDF of the same document, which must import the same
details. The PDFs were saved from Google Docs, which stores Hebrew words in reading order, each drawn
backwards (app/core/pdf.py)."""

from pathlib import Path

import pytest

FILES = Path(__file__).with_name("files")


def _read(demo, name: str, kind: str) -> dict:
    r = demo.client.post("/api/contracts/read", params={"fileName": name, "kind": kind}, content=(FILES / name).read_bytes())
    assert r.status_code == 200, r.text
    return r.json()[kind]


def _values(found: dict | None) -> dict:
    """What was read, without where it was read from."""
    return {k: v["value"] for k, v in (found or {}).items() if isinstance(v, dict) and "value" in v}


@pytest.mark.parametrize("name", ["lease-example.docx", "lease-example.pdf"])
def test_a_lease_imports_its_tenant_landlord_property_and_terms(demo, name):
    lease = _read(demo, name, "lease")
    [tenant] = lease["tenants"]
    assert _values(tenant) == {
        "kind": "individual",
        "name": "בני שכירה",
        "taxId": "204593423",
        "phone": "+972509905806",
        "address": "הנמל 5, אשקלון",
    }
    assert _values(lease["landlord"]) == {"kind": "individual", "name": "פלוני אלמוני", "taxId": "302593422", "address": "יוסי בנאי 76 ראש העין"}
    [prop] = lease["properties"]
    assert prop["parts"] == {"address": "הנמל 5", "city": "אשקלון", "unit": "516", "floor": 5, "rooms": 2}
    assert _values(lease["terms"]) == {"startDate": "2026-11-17", "endDate": "2027-11-16", "monthlyRentMinor": 340000}
    # The example's IDs are made up and fail the check digit, which the screens point out.
    assert lease["warnings"] == ["invalid_tax_id"]


@pytest.mark.parametrize("name", ["agreement-example.docx", "agreement-example.pdf"])
def test_a_management_agreement_imports_its_owner_property_and_fee(demo, name):
    # The company's details stand first in the agreement; they must not be taken for the owner's.
    agreement = _read(demo, name, "agreement")
    assert _values(agreement["customer"]) == {
        "kind": "individual",
        "name": "פלוני אלמוני",
        "taxId": "302593422",
        "phone": "+972528803804",
        "billingAddress": "יוסי בנאי 76 ראש העין",
    }
    [prop] = agreement["properties"]
    assert prop["parts"] == {"address": "הנמל 5", "city": "אשקלון", "unit": "516", "block": "6095", "parcel": "136", "floor": 5, "rooms": 2}
    assert _values(agreement["terms"]) == {
        "startDate": "2026-10-16",
        "feeModel": "percent_with_minimum",
        "feePercent": 8.5,
        "feeMinor": 40000,
        "plusVat": True,
        "billingFrequency": "quarterly",
    }
    assert agreement["coOwners"] == [] and agreement["warnings"] == ["invalid_tax_id"]
