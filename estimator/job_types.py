"""Job types, their pricing rates and pricing settings.

Every rate, fee and percentage in this file is made up for the demo and is not
any real company's pricing. To use your own rates without committing them, copy
`rates.example.json` to `rates.local.json` (git ignores it) and edit it;
see `load_job_types`.
"""

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class JobType:
    key: str
    name: str
    unit: str  # "sqft", "lf" (linear feet) or "hour"
    rate: float  # price per unit, labor + materials combined
    material_share: float  # fraction of the rate that is materials (0-1)
    measured_by: str  # "area", "length" or "hours"
    description: str


JOB_TYPES: dict[str, JobType] = {
    "retaining_wall": JobType(
        key="retaining_wall",
        name="Retaining wall",
        unit="sqft",
        rate=50.00,
        material_share=0.30,
        measured_by="area",
        description="Segmental block wall, priced per square foot of wall face "
        "(length x height, including the buried course).",
    ),
    "patio": JobType(
        key="patio",
        name="Paver patio",
        unit="sqft",
        rate=55.00,
        material_share=0.50,
        measured_by="area",
        description="Pavers on a compacted stone base with polymeric sand joints.",
    ),
    "flagstone": JobType(
        key="flagstone",
        name="Flagstone patio or walkway",
        unit="sqft",
        rate=80.00,
        material_share=0.55,
        measured_by="area",
        description="Natural flagstone on a compacted base or set in concrete.",
    ),
    "walkway": JobType(
        key="walkway",
        name="Paver walkway",
        unit="sqft",
        rate=60.00,
        material_share=0.45,
        measured_by="area",
        description="Paver walkway on a compacted stone base.",
    ),
    "relay_pavers": JobType(
        key="relay_pavers",
        name="Re-lay existing pavers",
        unit="sqft",
        rate=20.00,
        material_share=0.20,
        measured_by="area",
        description="Lift, re-base and re-lay the existing pavers or brick.",
    ),
    "gravel": JobType(
        key="gravel",
        name="Gravel or crushed stone area",
        unit="sqft",
        rate=6.00,
        material_share=0.60,
        measured_by="area",
        description="Excavate, weed fabric, compacted base and gravel or crushed stone.",
    ),
    "fence": JobType(
        key="fence",
        name="Fence",
        unit="lf",
        rate=40.00,
        material_share=0.50,
        measured_by="length",
        description="Wood privacy fence, priced per linear foot installed.",
    ),
    "cleanup": JobType(
        key="cleanup",
        name="Property cleanup",
        unit="hour",
        rate=60.00,
        material_share=0.00,
        measured_by="hours",
        description="Crew labor for weeding, trimming, debris removal.",
    ),
}

# Optional add-ons
DEMOLITION_RATE_PER_SQFT = 5.00  # removing an existing wall, patio or walkway
FENCE_DEMOLITION_RATE_PER_LF = 4.00  # removing an existing fence
DUMP_FEE = 150.00  # flat disposal fee when demolition is included
DEFAULT_CASH_DISCOUNT = 0.05  # 5% off for cash

# Site difficulty adds a percentage to the base price (drainage, curves,
# roots, slopes, poor access).
DIFFICULTY_UPCHARGE: dict[str, float] = {
    "standard": 0.00,
    "moderate": 0.15,
    "hard": 0.30,
}

# Volume discount for large area jobs: (minimum sq ft, discount), largest first.
VOLUME_DISCOUNT_TIERS: list[tuple[float, float]] = [
    (1200, 0.12),
    (600, 0.06),
]

DEFAULT_RATES_FILE = Path(__file__).resolve().parent.parent / "rates.local.json"


def load_job_types(path: str | os.PathLike | None = None) -> tuple[dict[str, JobType], bool]:
    """Return the job types with any private rate overrides applied.

    Overrides come from `path`, else the ESTIMATOR_RATES environment variable,
    else `rates.local.json` in the project root. The file looks like
    `rates.example.json`: {"retaining_wall": {"rate": 100, "material_share": 0.5}, ...}
    Returns (job_types, overrides_were_loaded).
    """
    path = Path(path or os.environ.get("ESTIMATOR_RATES") or DEFAULT_RATES_FILE)
    if not path.is_file():
        return dict(JOB_TYPES), False
    overrides = json.loads(path.read_text(encoding="utf-8"))
    merged = dict(JOB_TYPES)
    for key, values in overrides.items():
        if key.startswith("_"):
            continue  # comments
        if key not in merged:
            raise ValueError(f"{path.name}: unknown job type {key!r}")
        allowed = {k: v for k, v in values.items() if k in ("rate", "material_share")}
        merged[key] = replace(merged[key], **allowed)
    return merged, True
