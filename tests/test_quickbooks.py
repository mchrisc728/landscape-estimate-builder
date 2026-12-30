import time
from decimal import Decimal

import pytest

from estimator import JobInput, build_estimate
from estimator.quickbooks import (
    QuickBooksClient,
    QuickBooksConfig,
    QuickBooksError,
    TokenStore,
    estimate_payload,
)


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self.body = status, body
        self.ok = status < 400
        self.text = str(body)

    def json(self):
        return self.body


class FakeQuickBooks:
    """Records requests and answers like the QuickBooks API."""

    def __init__(self, customers=(), items=("Services",)):
        self.customers, self.items = list(customers), list(items)
        self.calls = []

    def post(self, url, **kwargs):  # token endpoint
        self.calls.append(("TOKEN", kwargs["data"]["grant_type"]))
        return FakeResponse(200, {"access_token": "new", "refresh_token": "r2", "expires_in": 3600})

    def request(self, method, url, params=None, json=None, **kwargs):
        path = url.split("/v3/company/realm1/")[1]
        self.calls.append((method, path, params, json))
        if path == "query":
            q = params["query"]
            if "from Customer" in q:
                hits = [{"Id": "7"}] if any(f"'{c}'" in q for c in self.customers) else []
                return FakeResponse(200, {"QueryResponse": {"Customer": hits} if hits else {}})
            hits = [{"Id": "1"}] if any(f"'{i}'" in q for i in self.items) else []
            return FakeResponse(200, {"QueryResponse": {"Item": hits} if hits else {}})
        if path == "customer":
            return FakeResponse(200, {"Customer": {"Id": "99"}})
        if path == "estimate":
            return FakeResponse(200, {"Estimate": {"Id": "555", "DocNumber": "1001"}})
        raise AssertionError(path)


def wall(**kw):
    return build_estimate(JobInput(
        "retaining_wall", length=24, width=4, include_demolition=True, delivery_fee=90,
        customer="Sample Customer", address="100 Example St", notes="Includes drainage.", **kw,
    ))


def client(tmp_path, http, expires_in=3600, env="sandbox"):
    store = TokenStore(tmp_path / "tokens.json")
    store.save({"access_token": "a", "refresh_token": "r", "realm_id": "realm1",
                "expires_at": time.time() + expires_in})
    return QuickBooksClient(QuickBooksConfig("id", "secret", environment=env), store, http)


def test_payload_is_an_unsent_draft_with_cash_note():
    est = wall(cash_discount=0.05)
    p = estimate_payload(est, "7", "1")
    assert p["TxnStatus"] == "Pending" and p["EmailStatus"] == "NotSet"
    assert p["CustomerRef"] == {"value": "7"}
    assert len(p["Line"]) == len(est.lines)
    assert sum(Decimal(str(l["Amount"])) for l in p["Line"]) == est.total
    assert p["Line"][0]["Description"].startswith("Retaining wall - Labor")
    assert "Cash price: $5,240" in p["CustomerMemo"]["value"]
    assert "Includes drainage." in p["CustomerMemo"]["value"]
    assert p["ShipAddr"] == {"Line1": "100 Example St"}


def test_discount_line_is_negative():
    est = build_estimate(JobInput("patio", length=25, width=24, customer="X"))
    amounts = [l["Amount"] for l in estimate_payload(est, "7", "1")["Line"]]
    assert min(amounts) < 0


def test_creates_estimate_for_existing_customer(tmp_path):
    http = FakeQuickBooks(customers=["Sample Customer"])
    created = client(tmp_path, http).create_estimate(wall())
    assert created == {
        "id": "555", "number": "1001", "new_customer": False,
        "url": "https://app.sandbox.qbo.intuit.com/app/estimate?txnId=555",
    }
    assert not any(c[1] == "customer" for c in http.calls)
    body = [c for c in http.calls if c[1] == "estimate"][0][3]
    assert body["CustomerRef"] == {"value": "7"}


def test_creates_missing_customer(tmp_path):
    http = FakeQuickBooks()
    created = client(tmp_path, http, env="production").create_estimate(wall())
    assert created["new_customer"] is True
    assert created["url"].startswith("https://qbo.intuit.com/app/estimate")
    new = [c for c in http.calls if c[1] == "customer"][0][3]
    assert new == {"DisplayName": "Sample Customer", "BillAddr": {"Line1": "100 Example St"}}


def test_refreshes_expired_token(tmp_path):
    http = FakeQuickBooks(customers=["Sample Customer"])
    qb = client(tmp_path, http, expires_in=-10)
    qb.create_estimate(wall())
    assert http.calls[0] == ("TOKEN", "refresh_token")
    assert qb.store.load()["access_token"] == "new"
    assert qb.store.load()["realm_id"] == "realm1"


def test_missing_item_explains_fix(tmp_path):
    with pytest.raises(QuickBooksError, match="QB_ITEM_NAME"):
        client(tmp_path, FakeQuickBooks(items=[])).create_estimate(wall())


def test_customer_name_required(tmp_path):
    est = build_estimate(JobInput("patio", length=10, width=10))
    with pytest.raises(QuickBooksError, match="customer"):
        client(tmp_path, FakeQuickBooks()).create_estimate(est)


def test_quotes_are_escaped_in_queries(tmp_path):
    http = FakeQuickBooks()
    est = build_estimate(JobInput("patio", length=10, width=10, customer="O'Example"))
    client(tmp_path, http).create_estimate(est)
    assert "'O\\'Example'" in http.calls[0][2]["query"]


def test_not_connected(tmp_path):
    qb = QuickBooksClient(QuickBooksConfig("id", "secret"), TokenStore(tmp_path / "none.json"))
    assert not qb.connected
    with pytest.raises(QuickBooksError, match="isn't connected"):
        qb.create_estimate(wall())


def test_authorize_url_has_state():
    qb = QuickBooksClient(QuickBooksConfig("id", "secret"), TokenStore("unused.json"))
    url, state = qb.authorize_url()
    assert url.startswith("https://appcenter.intuit.com/connect/oauth2?")
    assert f"state={state}" in url and "com.intuit.quickbooks.accounting" in url
