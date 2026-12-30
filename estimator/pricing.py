"""Turns job measurements into a priced estimate.

Pricing steps, in order:
1. Quantity: area (length x width/height), length, or crew hours.
2. Base price: quantity x the job type's rate, split into labor and materials
   by the job type's material share.
3. Site difficulty: moderate or hard sites add a percentage of the base.
4. Volume discount: large area jobs get a percentage off base + difficulty.
5. Add-ons: delivery, demolition of an existing structure, dump fee.
6. Total, and a cash price (total less the cash discount, rounded down to $10).
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from .job_types import (
    DEFAULT_CASH_DISCOUNT,
    DEMOLITION_RATE_PER_SQFT,
    DIFFICULTY_UPCHARGE,
    DUMP_FEE,
    FENCE_DEMOLITION_RATE_PER_LF,
    JOB_TYPES,
    VOLUME_DISCOUNT_TIERS,
    JobType,
)


class EstimateError(ValueError):
    """Raised when the job details can't be priced."""


@dataclass
class JobInput:
    job_type: str
    length: float = 0.0  # feet
    width: float = 0.0  # feet (wall height for retaining walls)
    hours: float = 0.0
    difficulty: str = "standard"
    include_demolition: bool = False
    delivery_fee: float = 0.0
    cash_discount: float = DEFAULT_CASH_DISCOUNT
    customer: str = ""
    address: str = ""
    notes: str = ""


@dataclass
class LineItem:
    label: str
    detail: str
    amount: Decimal


@dataclass
class Estimate:
    job: JobType
    inputs: JobInput
    quantity: Decimal
    lines: list[LineItem] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum((line.amount for line in self.lines), Decimal("0"))

    @property
    def cash_price(self) -> Decimal:
        """Total less the cash discount, rounded down to the nearest $10."""
        discounted = self.total * (Decimal("1") - Decimal(str(self.inputs.cash_discount)))
        return (discounted // 10) * 10

    @property
    def unit_price(self) -> Decimal:
        """Effective price per unit, all-in."""
        if self.quantity == 0:
            return Decimal("0")
        return money(self.total / self.quantity)


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def pct(value: float) -> str:
    return f"{round(value * 100)}%"


def measure(job: JobType, inputs: JobInput) -> Decimal:
    """Quantity in the job's unit (sqft, linear feet or hours)."""
    if job.measured_by == "area":
        if inputs.length <= 0 or inputs.width <= 0:
            raise EstimateError("Enter a length and a width/height greater than 0.")
        return money(Decimal(str(inputs.length)) * Decimal(str(inputs.width)))
    if job.measured_by == "length":
        if inputs.length <= 0:
            raise EstimateError("Enter a length greater than 0.")
        return money(inputs.length)
    if inputs.hours <= 0:
        raise EstimateError("Enter the number of crew hours.")
    return money(inputs.hours)


def volume_discount_rate(job: JobType, quantity: Decimal) -> float:
    if job.measured_by != "area":
        return 0.0
    for min_sqft, rate in VOLUME_DISCOUNT_TIERS:
        if quantity >= Decimal(str(min_sqft)):
            return rate
    return 0.0


def build_estimate(inputs: JobInput, job_types: dict[str, JobType] | None = None) -> Estimate:
    job_types = job_types if job_types is not None else JOB_TYPES
    job = job_types.get(inputs.job_type)
    if job is None:
        raise EstimateError(f"Unknown job type: {inputs.job_type!r}")
    if not 0 <= inputs.cash_discount < 1:
        raise EstimateError("Cash discount must be between 0% and 99%.")
    if inputs.delivery_fee < 0:
        raise EstimateError("Delivery fee can't be negative.")
    if inputs.difficulty not in DIFFICULTY_UPCHARGE:
        raise EstimateError(f"Unknown site difficulty: {inputs.difficulty!r}")
    if inputs.include_demolition and job.measured_by == "hours":
        raise EstimateError("Demolition isn't available for hourly jobs.")

    # 1-2. Quantity and base price, split into labor and materials
    quantity = measure(job, inputs)
    base = money(quantity * Decimal(str(job.rate)))
    materials = money(base * Decimal(str(job.material_share)))
    labor = base - materials

    unit_label = {"sqft": "sq ft", "lf": "linear ft", "hour": "hours"}[job.unit]
    estimate = Estimate(job=job, inputs=inputs, quantity=quantity)
    estimate.lines.append(
        LineItem("Labor", f"{quantity} {unit_label} of {job.name.lower()}", labor)
    )
    if materials:
        estimate.lines.append(LineItem("Materials", job.description, materials))

    # 3. Site difficulty
    upcharge = DIFFICULTY_UPCHARGE[inputs.difficulty]
    difficulty_amount = money(base * Decimal(str(upcharge)))
    if difficulty_amount:
        estimate.lines.append(
            LineItem(
                "Site difficulty",
                f"{inputs.difficulty.capitalize()} site (+{pct(upcharge)}): drainage, "
                "slopes, curves, roots or limited access",
                difficulty_amount,
            )
        )

    # 4. Volume discount on large area jobs
    discount = volume_discount_rate(job, quantity)
    if discount:
        amount = -money((base + difficulty_amount) * Decimal(str(discount)))
        estimate.lines.append(
            LineItem("Volume discount", f"{pct(discount)} off for {quantity} sq ft", amount)
        )

    # 5. Add-ons
    if inputs.delivery_fee:
        estimate.lines.append(
            LineItem("Delivery", "Material delivery to site", money(inputs.delivery_fee))
        )
    if inputs.include_demolition:
        if job.measured_by == "length":
            demo = money(quantity * Decimal(str(FENCE_DEMOLITION_RATE_PER_LF)))
            detail = "Remove existing fence and haul away"
        else:
            demo = money(quantity * Decimal(str(DEMOLITION_RATE_PER_SQFT)))
            detail = "Remove existing structure and haul away"
        estimate.lines.append(LineItem("Demolition", detail, demo))
        estimate.lines.append(LineItem("Dump fee", "Disposal of demolished material", money(DUMP_FEE)))
    return estimate
