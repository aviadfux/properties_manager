"""Green Invoice (morning): the few calls the system makes. Checked against morning's OpenAPI file
(developers.morning.co/docs/openapi.bundled.json, version 2.0.0, read 2026-12-13):

- Token: POST {idp}/idp/v1/oauth/token {grant_type: client_credentials, client_id, client_secret}
  -> {accessToken, tokenType: Bearer, expiresAt (Unix seconds)}; valid for one hour.
- Then  Authorization: Bearer <accessToken>  on the API at {base} (/documents, /clients/search, ...).
- POST /documents -> 201 {id, number, url: {origin, he, en}, client: {id}, ...}.
- There is no idempotency key: the caller writes its own reference into the description and searches
  for it (POST /documents/search) before any retry (app/invoicing.py).

Plain urllib (no new dependency). Tests pass a fake `transport`. Errors keep the provider's code and a
short message, never the request (which holds the customer's details).
"""

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

ENVIRONMENTS = {
    "production": {"api": "https://api.greeninvoice.co.il/api/v1", "idp": "https://api.morning.co"},
    "sandbox": {"api": "https://sandbox.d.greeninvoice.co.il/api/v1", "idp": "https://api.sandbox.morning.dev"},
}

INVOICE_RECEIPT = 320
RECEIPT = 400
PAYMENT_BANK_TRANSFER = 4
PAYMENT_OTHER = 11
ITEM_VAT_INCLUDED = 1
ITEM_VAT_EXEMPT = 2

TIMEOUT_SECONDS = 20

# (method, url, headers, body) -> (status, body)
Transport = Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]]


class GreenInvoiceError(Exception):
    """`code`: what the screens show — not_authorized, no_api_access, unreachable, refused, invalid_response.
    `detail`: the provider's own code and message, shortened (no customer details)."""

    def __init__(self, code: str, detail: str = "", status: int = 0):
        super().__init__(code)
        self.code, self.detail, self.status = code, detail[:200], status

    @property
    def uncertain(self) -> bool:
        """The request may have reached the provider: a document may exist. Search before retrying."""
        return self.code in ("unreachable", "invalid_response") or self.status >= 500


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)  # noqa: S310 (fixed https URLs)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            return response.status, response.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise GreenInvoiceError("unreachable", type(e).__name__) from e


_tokens: dict[tuple[str, str], tuple[str, float]] = {}  # (environment, key id) -> (token, expires at)


@dataclass
class GreenInvoice:
    environment: str
    key_id: str
    key_secret: str
    transport: Transport = urllib_transport

    def __post_init__(self) -> None:
        if self.environment not in ENVIRONMENTS:
            raise ValueError("unknown environment")
        self.urls = ENVIRONMENTS[self.environment]

    # ----- transport -----

    def _send(self, method: str, url: str, body: Any = None, token: str | None = None) -> tuple[int, Any]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        status, raw = self.transport(method, url, headers, data)
        try:
            return status, (json.loads(raw) if raw else None)
        except ValueError as e:
            raise GreenInvoiceError("invalid_response", f"HTTP {status}", status) from e

    def token(self, *, fresh: bool = False) -> str:
        key = (self.environment, self.key_id)
        cached = _tokens.get(key)
        if cached and not fresh and cached[1] - 60 > time.time():
            return cached[0]
        body = {"grant_type": "client_credentials", "client_id": self.key_id, "client_secret": self.key_secret}
        status, data = self._send("POST", f"{self.urls['idp']}/idp/v1/oauth/token", body)
        if status != 200 or not isinstance(data, dict) or not data.get("accessToken"):
            error = data.get("error", "") if isinstance(data, dict) else ""
            code = "no_api_access" if error == "unauthorized_client" else "not_authorized" if status in (400, 401) else "refused"
            raise GreenInvoiceError(code, f"{status} {error}".strip(), status)
        _tokens[key] = (data["accessToken"], float(data.get("expiresAt") or time.time() + 3600))
        return data["accessToken"]

    def call(self, method: str, path: str, body: Any = None) -> Any:
        status, data = self._send(method, f"{self.urls['api']}{path}", body, self.token())
        if status == 401:  # expired early: one new token, one more try
            status, data = self._send(method, f"{self.urls['api']}{path}", body, self.token(fresh=True))
        if status >= 400:
            code = "not_authorized" if status in (401, 403) else "refused"
            detail = f"{data.get('errorCode', status)} {data.get('errorMessage', '')}" if isinstance(data, dict) else str(status)
            raise GreenInvoiceError(code, detail.strip(), status)
        return data

    # ----- what the system uses -----

    def check(self) -> None:
        """A token, and one harmless read: the keys work and the plan includes API access."""
        self.call("POST", "/documents/search", {"page": 1, "pageSize": 1})

    def find_clients(self, name: str) -> list[dict[str, Any]]:
        data = self.call("POST", "/clients/search", {"name": name, "active": True, "page": 1, "pageSize": 10})
        return list(data.get("items") or []) if isinstance(data, dict) else []

    def find_documents(self, description: str, from_date: str) -> list[dict[str, Any]]:
        data = self.call("POST", "/documents/search", {"description": description, "fromDate": from_date, "page": 1, "pageSize": 10})
        return list(data.get("items") or []) if isinstance(data, dict) else []

    def create_document(self, body: dict[str, Any]) -> dict[str, Any]:
        data = self.call("POST", "/documents", body)
        if not isinstance(data, dict) or not data.get("id"):
            raise GreenInvoiceError("invalid_response", "no document id")
        return data
