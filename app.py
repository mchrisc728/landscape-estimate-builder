"""Flask web app: fill in a job, get a priced estimate and a PDF."""

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, redirect, render_template, request, session, url_for

from estimator import DIFFICULTY_UPCHARGE, EstimateError, JobInput, build_estimate, load_job_types
from estimator.pdf import render_pdf
from estimator.property import PropertyLookupError, lookup_property
from estimator.quickbooks import QuickBooksClient, QuickBooksConfig, QuickBooksError, TokenStore

# QuickBooks keys and other settings live in a git-ignored .env next to this file
load_dotenv(Path(__file__).with_name(".env"))

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)


def _job_types():
    """Job types with private rates (rates.local.json) applied, re-read each request."""
    return load_job_types(app.config.get("RATES_FILE"))


def _quickbooks() -> QuickBooksClient | None:
    """A QuickBooks client, or None when QB_CLIENT_ID / QB_CLIENT_SECRET aren't set."""
    if "QUICKBOOKS_CLIENT" in app.config:  # tests inject a client
        return app.config["QUICKBOOKS_CLIENT"]
    config = QuickBooksConfig.from_env()
    if config is None:
        return None
    token_file = app.config.get("QB_TOKEN_FILE") or Path(app.instance_path) / "quickbooks_tokens.json"
    return QuickBooksClient(config, TokenStore(token_file))


def _number(form, name: str) -> float:
    raw = form.get(name, "").strip().replace(",", "").replace("$", "")
    if not raw:
        return 0.0
    try:
        return float(raw)
    except ValueError:
        raise EstimateError(f"'{raw}' isn't a number.")


def _inputs_from_form(form) -> JobInput:
    return JobInput(
        job_type=form.get("job_type", ""),
        length=_number(form, "length"),
        width=_number(form, "width"),
        hours=_number(form, "hours"),
        difficulty=form.get("difficulty", "standard"),
        include_demolition=form.get("include_demolition") == "on",
        delivery_fee=_number(form, "delivery_fee"),
        cash_discount=_number(form, "cash_discount") / 100,
        customer=form.get("customer", "").strip(),
        address=form.get("address", "").strip(),
        notes=form.get("notes", "").strip(),
    )


def _render_form(values, error=None, status=200):
    job_types, private = _job_types()
    return (
        render_template(
            "form.html",
            job_types=job_types.values(),
            difficulties=DIFFICULTY_UPCHARGE,
            private_rates=private,
            values=values,
            error=error,
        ),
        status,
    )


def _render_estimate(est, values, qb_error=None, status=200):
    qb = _quickbooks()
    return (
        render_template(
            "estimate.html",
            est=est,
            values=values,
            qb_configured=qb is not None,
            qb_connected=bool(qb and qb.connected),
            qb_error=qb_error,
        ),
        status,
    )


@app.get("/")
def form():
    return _render_form({})


@app.post("/estimate")
def estimate():
    try:
        est = build_estimate(_inputs_from_form(request.form), _job_types()[0])
    except EstimateError as exc:
        return _render_form(request.form, str(exc), 400)
    return _render_estimate(est, request.form)


@app.post("/estimate.pdf")
def estimate_pdf():
    try:
        est = build_estimate(_inputs_from_form(request.form), _job_types()[0])
    except EstimateError as exc:
        return Response(str(exc), status=400)
    name = (est.inputs.customer or "estimate").replace(" ", "-").lower()
    return Response(
        render_pdf(est),
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}-estimate.pdf"'},
    )


@app.get("/property")
def property_lookup():
    """Lot size, building footprint and estimated yard for a Philadelphia address."""
    try:
        info = lookup_property(request.args.get("address", ""))
    except PropertyLookupError as exc:
        return jsonify(error=str(exc)), 404
    return jsonify(info.to_dict())


# --- QuickBooks -----------------------------------------------------------------

NOT_SET_UP = "QuickBooks isn't set up yet: add QB_CLIENT_ID and QB_CLIENT_SECRET to .env (see the README)."


def _send_to_quickbooks(form):
    """Create the draft estimate in QuickBooks and open it there for review."""
    est = build_estimate(_inputs_from_form(form), _job_types()[0])
    try:
        created = _quickbooks().create_estimate(est)
    except QuickBooksError as exc:
        return _render_estimate(est, form, str(exc), 502)
    return redirect(created["url"])


@app.post("/quickbooks/estimate")
def quickbooks_estimate():
    qb = _quickbooks()
    if qb is None:
        return Response(NOT_SET_UP, status=400)
    try:
        build_estimate(_inputs_from_form(request.form), _job_types()[0])
    except EstimateError as exc:
        return _render_form(request.form, str(exc), 400)
    if not qb.connected:
        # Sign in to QuickBooks first, then create this estimate on the way back.
        session["pending_estimate"] = request.form.to_dict()
        return redirect(url_for("quickbooks_connect"))
    return _send_to_quickbooks(request.form)


@app.get("/quickbooks/connect")
def quickbooks_connect():
    qb = _quickbooks()
    if qb is None:
        return Response(NOT_SET_UP, status=400)
    url, state = qb.authorize_url()
    session["qb_state"] = state
    return redirect(url)


@app.get("/quickbooks/callback")
def quickbooks_callback():
    qb = _quickbooks()
    if qb is None:
        return Response(NOT_SET_UP, status=400)
    if request.args.get("error"):
        return Response("QuickBooks connection was cancelled.", status=400)
    state = request.args.get("state")
    if not state or state != session.pop("qb_state", None):
        return Response("That sign-in link expired. Try connecting again.", status=400)
    try:
        qb.finish_connect(request.args.get("code", ""), request.args.get("realmId", ""))
    except QuickBooksError as exc:
        return Response(str(exc), status=502)
    pending = session.pop("pending_estimate", None)
    if pending:
        return _send_to_quickbooks(pending)
    return redirect(url_for("form"))


if __name__ == "__main__":
    app.run(debug=True, port=5000)
