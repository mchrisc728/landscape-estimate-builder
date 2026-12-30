import pytest

import app as app_module
from app import app
from estimator.property import PropertyInfo, PropertyLookupError
from estimator.quickbooks import QuickBooksError


@pytest.fixture
def client(tmp_path, monkeypatch):
    app.config["TESTING"] = True
    # Always test against the sample rates, never a private rates.local.json
    app.config["RATES_FILE"] = str(tmp_path / "no-private-rates.json")
    app.config.pop("QUICKBOOKS_CLIENT", None)
    monkeypatch.delenv("QB_CLIENT_ID", raising=False)
    monkeypatch.delenv("QB_CLIENT_SECRET", raising=False)
    return app.test_client()


class StubQuickBooks:
    def __init__(self, connected=True, error=None):
        self.connected, self.error, self.sent = connected, error, []

    def create_estimate(self, est):
        if self.error:
            raise QuickBooksError(self.error)
        self.sent.append(est)
        return {"id": "555", "number": "1001", "new_customer": False,
                "url": "https://qbo.intuit.com/app/estimate?txnId=555"}

    def authorize_url(self):
        return "https://appcenter.intuit.com/connect/oauth2?state=abc", "abc"

    def finish_connect(self, code, realm_id):
        self.connected = True


WALL = {
    "job_type": "retaining_wall",
    "length": "24",
    "width": "4",
    "cash_discount": "5",
    "customer": "Sample Customer",
    "address": "100 Example St",
}


def test_form_lists_job_types(client):
    page = client.get("/").get_data(as_text=True)
    assert "Retaining wall" in page and "Property cleanup" in page


def test_estimate_page_shows_total(client):
    page = client.post("/estimate", data=WALL).get_data(as_text=True)
    assert "$4,800.00" in page
    assert "Cash price (5% off)" in page


def test_difficulty_and_volume_lines_render(client):
    data = dict(WALL, length="120", width="5", difficulty="hard")
    page = client.post("/estimate", data=data).get_data(as_text=True)
    assert "Site difficulty" in page
    assert "Volume discount" in page and "-$" in page


def test_form_shows_sample_rate_notice(client):
    assert "Using sample rates" in client.get("/").get_data(as_text=True)


def test_bad_input_shows_error(client):
    resp = client.post("/estimate", data={"job_type": "fence", "length": "abc"})
    assert resp.status_code == 400
    assert "isn&#39;t a number" in resp.get_data(as_text=True)


def test_pdf_download(client):
    resp = client.post("/estimate.pdf", data=WALL)
    assert resp.status_code == 200
    assert resp.mimetype == "application/pdf"
    assert resp.data.startswith(b"%PDF")
    assert "sample-customer-estimate.pdf" in resp.headers["Content-Disposition"]


def test_lot_lookup_returns_yard(client, monkeypatch):
    info = PropertyInfo("100 EXAMPLE ST", "19100", 2400, 900, "building outlines", 1, 20, 120, 2)
    monkeypatch.setattr(app_module, "lookup_property", lambda address: info)
    data = client.get("/property?address=100 Example St").get_json()
    assert data["lot_sqft"] == 2400 and data["yard_sqft"] == 1500


def test_lot_lookup_error(client, monkeypatch):
    def fail(address):
        raise PropertyLookupError("Lot lookup only covers Philadelphia addresses for now.")
    monkeypatch.setattr(app_module, "lookup_property", fail)
    resp = client.get("/property?address=1 Example St, Pittsburgh PA")
    assert resp.status_code == 404 and "Philadelphia" in resp.get_json()["error"]


def test_no_quickbooks_button_until_set_up(client):
    page = client.post("/estimate", data=WALL).get_data(as_text=True)
    assert "QuickBooks" not in page


def test_send_to_quickbooks_opens_draft(client):
    qb = app.config["QUICKBOOKS_CLIENT"] = StubQuickBooks()
    page = client.post("/estimate", data=WALL).get_data(as_text=True)
    assert "Send to QuickBooks" in page and "Nothing goes to the customer" in page
    resp = client.post("/quickbooks/estimate", data=WALL)
    assert resp.status_code == 302
    assert resp.headers["Location"] == "https://qbo.intuit.com/app/estimate?txnId=555"
    assert qb.sent[0].total == 4800


def test_quickbooks_error_shown_on_estimate(client):
    app.config["QUICKBOOKS_CLIENT"] = StubQuickBooks(error="QuickBooks error: Duplicate name")
    resp = client.post("/quickbooks/estimate", data=WALL)
    assert resp.status_code == 502
    assert "Duplicate name" in resp.get_data(as_text=True)


def test_connect_then_send_pending_estimate(client):
    qb = app.config["QUICKBOOKS_CLIENT"] = StubQuickBooks(connected=False)
    resp = client.post("/quickbooks/estimate", data=WALL)
    assert resp.headers["Location"].endswith("/quickbooks/connect")
    resp = client.get("/quickbooks/connect")
    assert resp.headers["Location"].startswith("https://appcenter.intuit.com/")
    resp = client.get("/quickbooks/callback?code=c&realmId=realm1&state=abc")
    assert resp.headers["Location"] == "https://qbo.intuit.com/app/estimate?txnId=555"
    assert qb.connected and len(qb.sent) == 1


def test_callback_rejects_wrong_state(client):
    app.config["QUICKBOOKS_CLIENT"] = StubQuickBooks(connected=False)
    client.get("/quickbooks/connect")
    resp = client.get("/quickbooks/callback?code=c&realmId=r&state=forged")
    assert resp.status_code == 400
