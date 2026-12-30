# Landscape Estimate Builder

A small Flask web app that turns job measurements into a priced estimate for
landscaping and hardscaping work, with a PDF for the customer and an optional draft
in QuickBooks Online.

> **All data here is made up.** The rates, fees, discounts, company, customers and
> addresses are invented for the demo and don't come from any real business. This is
> a clean public copy of a private project, so its commit history starts here.

## What it does

- **Prices eight job types:** retaining walls, paver patios, flagstone, walkways,
  re-laid pavers and gravel (by area), fences (by length) and cleanups (by crew hour)
- **Adjusts for the site and size:** difficulty upcharges, volume discounts,
  demolition, dump fee and delivery
- **Looks up a lot:** type a Philadelphia address and it estimates the yard size from
  free public city data
- **Writes the estimate:** a web page and a one-page PDF
- **Drafts it in QuickBooks Online:** the draft is saved as Pending and never emailed,
  so a person reviews and sends it

## What I built

I built this with [Claude Code](https://claude.com/claude-code), Anthropic's AI coding
tool: I decided what the app should do, and Claude Code wrote the code and tests. The
parts worth a look:

| Part | File |
| --- | --- |
| Pricing engine that uses `Decimal` for money, kept separate from the web app | [`estimator/pricing.py`](estimator/pricing.py) |
| Lot lookup that combines three city data sources, with a fallback when one is missing | [`estimator/property.py`](estimator/property.py) |
| QuickBooks sign-in (OAuth 2.0), token refresh and draft estimates | [`estimator/quickbooks.py`](estimator/quickbooks.py) |
| Private rates loaded from a git-ignored file | [`estimator/job_types.py`](estimator/job_types.py) |
| 64 tests that run without a network connection or any account | [`tests/`](tests) |

The QuickBooks tests use a stand-in for the QuickBooks API. To use the real one you
need your own Intuit developer keys (see below).

## Example

A 24 ft × 4 ft retaining wall with demolition and delivery, at the made-up rates:

| Item | Amount |
| --- | ---: |
| Labor (96 sq ft) | $3,360.00 |
| Materials | $1,440.00 |
| Delivery | $90.00 |
| Demolition | $480.00 |
| Dump fee | $150.00 |
| **Total** | **$5,520.00** |
| Cash price (5% off, rounded down to $10) | $5,240.00 |

The app's PDF for this job: [`docs/sample-estimate.pdf`](docs/sample-estimate.pdf).

## Run it

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate       # macOS / Linux
# .venv\Scripts\activate        # Windows
pip install -r requirements.txt
python app.py
```

Then open http://localhost:5000. To run the tests:

```bash
python -m pytest
```

## How pricing works

1. **Quantity:** area (length × width, or length × height for walls), length, or crew hours
2. **Base price:** quantity × the job type's rate, split into labor and materials
3. **Site difficulty:** moderate (+15%) or hard (+30%) on the base price
4. **Volume discount** on area jobs: 6% off at 600+ sq ft, 12% off at 1,200+ sq ft
5. **Add-ons:** delivery, demolition and dump fee
6. **Total and cash price:** the cash price takes off a set percentage and rounds down
   to the nearest $10

### Use your own rates

```bash
cp rates.example.json rates.local.json   # then edit the rates
```

`rates.local.json` is git-ignored, so real pricing stays out of the repo. Job types you
leave out keep the sample rate. The `ESTIMATOR_RATES` environment variable can point to
a different file.

## Lot lookup

For Philadelphia addresses the app asks three free city sources that need no key:

1. **AIS address search** matches the typed address to the city's parcel ids
2. **Water Department parcels** give the lot area, and **L&I building footprints** give
   the outline area of each building on the parcel
3. **OPA property assessments** add frontage, depth, stories and building type

Estimated yard = lot area minus building footprints. It still includes driveways, walks
and patios, so it's a starting point for a quote, not a site measurement. City Hall,
`1400 John F Kennedy Blvd`, is a public address you can try.

## Send to QuickBooks

The button stays hidden until you add keys. To turn it on:

1. Create an app at [developer.intuit.com](https://developer.intuit.com) with the
   **Accounting** scope, and add `http://localhost:5000/quickbooks/callback` as a
   redirect URI (development keys work with a sandbox company)
2. Put the keys in a `.env` file next to `app.py` (git-ignored):

   ```
   QB_CLIENT_ID=...
   QB_CLIENT_SECRET=...
   QB_ENVIRONMENT=sandbox        # or production
   QB_ITEM_NAME=Services         # product/service used on each line
   ```

3. Restart the app. The first click signs you in to QuickBooks. The sign-in is saved in
   `instance/` (git-ignored) and refreshed automatically.

## Project layout

```
app.py           Flask routes
estimator/       pricing, PDF, lot lookup and QuickBooks code
docs/            sample PDF
templates/       form and estimate pages
static/          styles
tests/           pytest suite
```

## Ideas for next

- Save estimates and look them up later
- Put several job types on one estimate, such as a wall and a patio
- Host it online
