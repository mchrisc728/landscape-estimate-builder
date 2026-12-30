"""Create a draft estimate in QuickBooks Online from an Estimate.

The estimate is saved as Pending and is never emailed: it opens in QuickBooks so
you can review it, edit it and send it yourself.

Connecting uses Intuit's OAuth 2.0 flow. Settings come from environment
variables (put them in a git-ignored .env file):

    QB_CLIENT_ID, QB_CLIENT_SECRET   from your app at developer.intuit.com
    QB_REDIRECT_URI                  default http://localhost:5000/quickbooks/callback
    QB_ENVIRONMENT                   sandbox (default) or production
    QB_ITEM_NAME                     product/service used for each line (default "Services")
"""

from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

import requests

from .pricing import Estimate

AUTHORIZE_URL = "https://appcenter.intuit.com/connect/oauth2"
TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
SCOPE = "com.intuit.quickbooks.accounting"
MINOR_VERSION = "75"
API_BASE = {
    "sandbox": "https://sandbox-quickbooks.api.intuit.com",
    "production": "https://quickbooks.api.intuit.com",
}
APP_BASE = {
    "sandbox": "https://app.sandbox.qbo.intuit.com",
    "production": "https://qbo.intuit.com",
}


class QuickBooksError(Exception):
    """Something went wrong talking to QuickBooks; the message is safe to show."""


@dataclass
class QuickBooksConfig:
    client_id: str
    client_secret: str
    redirect_uri: str = "http://localhost:5000/quickbooks/callback"
    environment: str = "sandbox"
    item_name: str = "Services"

    @classmethod
    def from_env(cls) -> "QuickBooksConfig | None":
        client_id = os.environ.get("QB_CLIENT_ID", "").strip()
        client_secret = os.environ.get("QB_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            return None
        environment = os.environ.get("QB_ENVIRONMENT", "sandbox").strip().lower()
        if environment not in API_BASE:
            raise QuickBooksError("QB_ENVIRONMENT must be sandbox or production.")
        return cls(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=os.environ.get("QB_REDIRECT_URI", cls.redirect_uri).strip(),
            environment=environment,
            item_name=os.environ.get("QB_ITEM_NAME", cls.item_name).strip(),
        )


class TokenStore:
    """Keeps the OAuth tokens and company id in a local JSON file (git-ignored)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> dict | None:
        try:
            return json.loads(self.path.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    def save(self, tokens: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(tokens, indent=2))

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


def _money(amount) -> float:
    return float(round(amount, 2))


def estimate_payload(est: Estimate, customer_id: str, item_id: str, txn_date: date | None = None) -> dict:
    """The QuickBooks Estimate body: one line per estimate line, cash price as a note."""
    lines = []
    for line in est.lines:
        amount = _money(line.amount)
        lines.append({
            "DetailType": "SalesItemLineDetail",
            "Amount": amount,
            "Description": f"{est.job.name} - {line.label}: {line.detail}" if line.detail else f"{est.job.name} - {line.label}",
            "SalesItemLineDetail": {"ItemRef": {"value": item_id}, "Qty": 1, "UnitPrice": amount},
        })

    memo = []
    if est.inputs.cash_discount:
        pct = round(est.inputs.cash_discount * 100)
        memo.append(f"Cash price: ${est.cash_price:,.0f} ({pct}% off) if paid in cash.")
    if est.inputs.notes:
        memo.append(est.inputs.notes)

    payload = {
        "CustomerRef": {"value": customer_id},
        "TxnDate": (txn_date or date.today()).isoformat(),
        "TxnStatus": "Pending",
        "EmailStatus": "NotSet",
        "Line": lines,
    }
    if memo:
        payload["CustomerMemo"] = {"value": "\n".join(memo)[:1000]}
    if est.inputs.address:
        payload["ShipAddr"] = {"Line1": est.inputs.address[:500]}
    return payload


def _quote(value: str) -> str:
    """Escape a value for a QuickBooks query string literal."""
    return value.replace("\\", "\\\\").replace("'", "\\'")


class QuickBooksClient:
    def __init__(self, config: QuickBooksConfig, store: TokenStore, http=requests):
        self.config = config
        self.store = store
        self.http = http

    # --- Connecting -----------------------------------------------------

    @property
    def connected(self) -> bool:
        tokens = self.store.load()
        return bool(tokens and tokens.get("refresh_token") and tokens.get("realm_id"))

    def authorize_url(self) -> tuple[str, str]:
        state = secrets.token_urlsafe(24)
        query = urlencode({
            "client_id": self.config.client_id,
            "response_type": "code",
            "scope": SCOPE,
            "redirect_uri": self.config.redirect_uri,
            "state": state,
        })
        return f"{AUTHORIZE_URL}?{query}", state

    def _token_request(self, data: dict) -> dict:
        resp = self.http.post(
            TOKEN_URL,
            data=data,
            auth=(self.config.client_id, self.config.client_secret),
            headers={"Accept": "application/json"},
            timeout=20,
        )
        if not resp.ok:
            raise QuickBooksError("QuickBooks didn't accept the sign-in. Connect QuickBooks again.")
        body = resp.json()
        body["expires_at"] = time.time() + int(body.get("expires_in", 3600)) - 60
        return body

    def finish_connect(self, code: str, realm_id: str) -> None:
        tokens = self._token_request({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.config.redirect_uri,
        })
        tokens["realm_id"] = realm_id
        self.store.save(tokens)

    def _access_token(self) -> tuple[str, str]:
        tokens = self.store.load()
        if not tokens or not tokens.get("realm_id"):
            raise QuickBooksError("QuickBooks isn't connected yet.")
        if time.time() >= tokens.get("expires_at", 0):
            fresh = self._token_request({
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
            })
            fresh["realm_id"] = tokens["realm_id"]
            self.store.save(fresh)
            tokens = fresh
        return tokens["access_token"], tokens["realm_id"]

    # --- API calls --------------------------------------------------------

    def _call(self, method: str, path: str, **kwargs) -> dict:
        token, realm = self._access_token()
        url = f"{API_BASE[self.config.environment]}/v3/company/{realm}/{path}"
        params = {"minorversion": MINOR_VERSION, **kwargs.pop("params", {})}
        resp = self.http.request(
            method, url, params=params, timeout=20,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            **kwargs,
        )
        if resp.status_code == 401:
            raise QuickBooksError("QuickBooks signed us out. Connect QuickBooks again.")
        if not resp.ok:
            try:
                detail = resp.json()["Fault"]["Error"][0]
                message = detail.get("Detail") or detail.get("Message")
            except (ValueError, KeyError, IndexError, TypeError):
                message = resp.text[:200]
            raise QuickBooksError(f"QuickBooks error: {message}")
        return resp.json()

    def _query(self, sql: str) -> dict:
        return self._call("GET", "query", params={"query": sql}).get("QueryResponse", {})

    def find_or_create_customer(self, name: str, address: str = "") -> tuple[str, bool]:
        """Customer id for this display name; creates the customer if there isn't one."""
        found = self._query(f"select Id from Customer where DisplayName = '{_quote(name)}'")
        if found.get("Customer"):
            return found["Customer"][0]["Id"], False
        body = {"DisplayName": name}
        if address:
            body["BillAddr"] = {"Line1": address[:500]}
        created = self._call("POST", "customer", json=body)
        return created["Customer"]["Id"], True

    def item_id(self) -> str:
        name = self.config.item_name
        found = self._query(f"select Id from Item where Name = '{_quote(name)}'")
        if not found.get("Item"):
            raise QuickBooksError(
                f"There's no product or service named \"{name}\" in QuickBooks. "
                "Create it there, or set QB_ITEM_NAME to one you have."
            )
        return found["Item"][0]["Id"]

    def create_estimate(self, est: Estimate) -> dict:
        """Create the draft; returns its id, number, link and whether the customer was new."""
        if not est.inputs.customer:
            raise QuickBooksError("Add the customer's name before sending to QuickBooks.")
        customer_id, new_customer = self.find_or_create_customer(est.inputs.customer, est.inputs.address)
        payload = estimate_payload(est, customer_id, self.item_id())
        created = self._call("POST", "estimate", json=payload)["Estimate"]
        return {
            "id": created["Id"],
            "number": created.get("DocNumber", ""),
            "url": f"{APP_BASE[self.config.environment]}/app/estimate?txnId={created['Id']}",
            "new_customer": new_customer,
        }
