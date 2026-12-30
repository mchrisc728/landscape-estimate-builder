import json
from decimal import Decimal

import pytest

from estimator import EstimateError, JobInput, build_estimate, load_job_types


def line(est, label):
    return next(l for l in est.lines if l.label == label)


def test_retaining_wall_area_and_split():
    est = build_estimate(JobInput("retaining_wall", length=24, width=4))
    assert est.quantity == Decimal("96")
    # 96 sqft x $50 = $4,800; 30% materials
    assert est.total == Decimal("4800.00")
    assert line(est, "Materials").amount == Decimal("1440.00")
    assert line(est, "Labor").amount + line(est, "Materials").amount == est.total


def test_cash_price_rounds_down_to_ten():
    est = build_estimate(JobInput("patio", length=11, width=14, cash_discount=0.05))
    # 154 sqft x $55 = $8,470 -> 5% off = $8,046.50 -> $8,040
    assert est.total == Decimal("8470.00")
    assert est.cash_price == Decimal("8040")


def test_demolition_and_delivery_add_lines():
    est = build_estimate(
        JobInput("walkway", length=20, width=4, include_demolition=True, delivery_fee=90)
    )
    labels = [l.label for l in est.lines]
    assert labels == ["Labor", "Materials", "Delivery", "Demolition", "Dump fee"]
    # 80 sqft x $60 = 4,800 + 90 delivery + 80 x $5 demo + 150 dump
    assert est.total == Decimal("5440.00")


def test_fence_priced_by_length():
    est = build_estimate(JobInput("fence", length=100))
    assert est.quantity == Decimal("100.00")
    assert est.total == Decimal("4000.00")


def test_fence_demolition_is_per_linear_foot():
    est = build_estimate(JobInput("fence", length=100, include_demolition=True))
    # 100 ft x $4/ft demo + $150 dump, not priced as fence face area
    assert line(est, "Demolition").amount == Decimal("400.00")
    assert est.total == Decimal("4550.00")


def test_cleanup_is_labor_only():
    est = build_estimate(JobInput("cleanup", hours=16))
    assert [l.label for l in est.lines] == ["Labor"]
    assert est.total == Decimal("960.00")


@pytest.mark.parametrize(
    "difficulty, upcharge",
    [("standard", Decimal("0")), ("moderate", Decimal("1500.00")), ("hard", Decimal("3000.00"))],
)
def test_site_difficulty_upcharge(difficulty, upcharge):
    # 200 sqft wall: base 200 x $50 = $10,000; +0% / +15% / +30% of base
    est = build_estimate(JobInput("retaining_wall", length=50, width=4, difficulty=difficulty))
    base = Decimal("10000.00")
    if upcharge:
        assert line(est, "Site difficulty").amount == upcharge
    else:
        assert "Site difficulty" not in [l.label for l in est.lines]
    assert est.total == base + upcharge


@pytest.mark.parametrize(
    "length, width, discount",
    [(20, 24, Decimal("0")), (25, 24, Decimal("0.06")), (40, 30, Decimal("0.12"))],
)
def test_volume_discount_tiers(length, width, discount):
    est = build_estimate(JobInput("patio", length=length, width=width))
    base = Decimal(length * width) * Decimal("55")
    if discount:
        assert line(est, "Volume discount").amount == -(base * discount)
    else:
        assert "Volume discount" not in [l.label for l in est.lines]
    assert est.total == base * (1 - discount)


def test_volume_discount_applies_after_difficulty():
    est = build_estimate(JobInput("retaining_wall", length=120, width=5, difficulty="moderate"))
    # 600 sqft x $50 = 30,000; +15% = 34,500; -6% = 32,430
    assert line(est, "Volume discount").amount == Decimal("-2070.00")
    assert est.total == Decimal("32430.00")


def test_volume_discount_only_for_area_jobs():
    est = build_estimate(JobInput("fence", length=1200))
    assert "Volume discount" not in [l.label for l in est.lines]


@pytest.mark.parametrize("job_type", ["flagstone", "relay_pavers", "gravel"])
def test_new_job_types_price_by_area(job_type):
    est = build_estimate(JobInput(job_type, length=10, width=10))
    assert est.quantity == Decimal("100.00")
    assert est.total > 0


def test_private_rates_override(tmp_path):
    rates = tmp_path / "rates.json"
    rates.write_text(json.dumps({"_comment": "x", "patio": {"rate": 90, "material_share": 0.5}}))
    job_types, private = load_job_types(rates)
    assert private
    assert job_types["patio"].rate == 90
    assert job_types["retaining_wall"].rate == 50  # untouched
    est = build_estimate(JobInput("patio", length=10, width=10), job_types)
    assert est.total == Decimal("9000.00")
    assert line(est, "Materials").amount == Decimal("4500.00")


def test_missing_rates_file_falls_back_to_samples(tmp_path):
    job_types, private = load_job_types(tmp_path / "nope.json")
    assert not private and job_types["patio"].rate == 55


def test_rates_file_rejects_unknown_job_type(tmp_path):
    rates = tmp_path / "rates.json"
    rates.write_text(json.dumps({"pool": {"rate": 10}}))
    with pytest.raises(ValueError, match="pool"):
        load_job_types(rates)


@pytest.mark.parametrize(
    "inputs, message",
    [
        (JobInput("retaining_wall", length=0, width=3), "length"),
        (JobInput("fence", length=-5), "length"),
        (JobInput("cleanup"), "hours"),
        (JobInput("pool"), "Unknown job type"),
        (JobInput("patio", length=10, width=10, cash_discount=1.5), "Cash discount"),
        (JobInput("cleanup", hours=4, include_demolition=True), "Demolition"),
        (JobInput("patio", length=10, width=10, difficulty="extreme"), "difficulty"),
    ],
)
def test_invalid_inputs_raise(inputs, message):
    with pytest.raises(EstimateError, match=message):
        build_estimate(inputs)
