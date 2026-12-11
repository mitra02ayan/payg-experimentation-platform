# PAYG Experimentation Platform

[![CI](https://github.com/mitra02ayan/payg-experimentation-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/mitra02ayan/payg-experimentation-platform/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![dbt](https://img.shields.io/badge/dbt-duckdb-orange)
![Streamlit](https://img.shields.io/badge/dashboard-Streamlit-red)

Product analytics and A/B testing for the customer app of a **pay-as-you-go (PAYG) solar business**. Customers buy a solar kit on credit and top up through mobile money; each top-up buys days of light, and the kit locks ("goes dark") when credit runs out.

The platform answers the four questions a product team asks before shipping a change:

1. **How healthy is the product?** Daily KPIs, the in-app top-up funnel and retention cohorts.
2. **Did the change work?** Effect sizes with confidence intervals, using CUPED and the delta method.
3. **Can we trust the result?** Sample-ratio checks, A/A tests, guardrails and valid early stopping.
4. **Should we ship it?** A written readout per experiment with a rule-based decision: ship, iterate, hold, don't ship or invalid.

> **All data is synthetic.** A simulator generates a fictional business: 30,000 customers, ~511k top-ups, ~771k app events and three experiments. No real company data, schemas or business rules are used. Because the data is simulated, the **true effect of every experiment is known**, so the analysis is graded against ground truth.

---

## Results

| Experiment | What changed | Decision | Why |
|---|---|---|---|
| [EXP-01 Reminder timing](reports/readouts/EXP-01.md) | Expiry SMS a day earlier, plus an in-app push | **SHIP** | On-time top-ups **+3.1 pts** (75.6% → 78.7%); fewer dark days; SMS opt-outs unchanged |
| [EXP-02 Micro top-ups](reports/readouts/EXP-02.md) | 1-day top-ups allowed (was a 3-day minimum) | **ITERATE** | Dark days fall, but mobile-money fees rise **0.52 pts** of revenue against a 0.3-pt limit, with no revenue gain |
| [EXP-03 Upgrade banner](reports/readouts/EXP-03.md) | Upgrade offer on the app home screen | **INVALID** | Sample ratio mismatch (p = 1e-07): old-app treatment customers were never logged. The lift also fades after week 1 |

**Graded against the truth:**
- On the two valid experiments, **8/8** 95% confidence intervals contain the true effect.
- On EXP-03, the SRM-biased revenue estimate (+92) misses the true +25. That is why the platform refuses to read an experiment that fails the sample-ratio check.

**What the method buys:**
- **CUPED** (adjusting for each customer's pre-experiment behaviour) cuts the customers needed to detect a 0.2-day change in dark days from **23,393 to 7,106 per arm**.
  - Without it, EXP-02 had only 55% power, so it would likely have been read as "no effect".
  - With it, power was 97%.
- **A/A tests:** across 1,000 random re-splits of control customers, the pipeline flags a false positive **4.1%** of the time (target 5%).
- **Peeking:** checking results daily and stopping at the first p < 0.05 inflates false positives to **16.3%**.
  - An O'Brien–Fleming design with four weekly looks keeps the rate at **3.4%**.
  - It still stops EXP-02 early, on day 21 of 28.

### Dashboard

`make dashboard` opens an interactive Streamlit app with four tabs.

| Product health | Experiment scorecard |
|---|---|
| ![Product health tab](docs/images/dashboard_health.png) | ![Experiments tab](docs/images/dashboard_experiments.png) |

| Can we trust it? | Plan the next experiment |
|---|---|
| ![Trust tab](docs/images/dashboard_trust.png) | ![Planner tab](docs/images/dashboard_planner.png) |

The planner sizes a new test from real control-group data, with and without CUPED. Its numbers match the trust report exactly.

### Readout charts

| EXP-02: effects coloured by business impact | EXP-03: the banner's lift fades (novelty) | Peeking inflates false positives |
|---|---|---|
| ![EXP-02 effects](reports/readouts/EXP-02_effects.png) | ![EXP-03 novelty](reports/readouts/EXP-03_novelty.png) | ![Peeking](reports/trust/peeking.png) |

---

## How it works

```
simulator/simulate.py      30,000 customers, 180 days: top-ups, credit, app events, SMS, upgrades, assignments
        │                  (true effects computed by replaying the same random numbers in an all-control and an all-treatment world)
        ▼
data/raw/*.parquet         what a real company would log            data/truth/   answers, never read by the analysis
        │
        ▼
dbt (DuckDB)               staging → sessions, dark spells → product marts + experiment marts   (45 models and tests)
        │
        ▼
experiments/analyze.py     SRM, Welch t-test, delta method, CUPED (incl. ratio metrics), Holm
experiments/grade.py       estimates vs true effects
experiments/trust.py       A/A tests, peeking, mSPRT, O'Brien–Fleming, power / MDE
experiments/readout.py     rule-based decision + written readout per experiment
        │
        ▼
app/streamlit_app.py       dashboard: product health, scorecards, trust checks, experiment planner
```

### Statistical methods

| Method | Used for |
|---|---|
| Welch difference in means | Per-customer metrics (dark days, revenue, top-ups, upgrades) |
| Delta method | Ratio metrics (on-time rate = on-time top-ups / top-ups; fees / revenue), whose variance a naive t-test gets wrong |
| CUPED | Variance reduction from pre-period behaviour, including linearised CUPED for ratio metrics |
| Sample ratio mismatch test | Chi-square on assignment counts, broken down by app version to find the cause |
| Holm correction | Secondary metrics, so several of them can't produce a lucky "win" |
| A/A simulation | Checks that the false-positive rate really is 5% |
| mSPRT and O'Brien–Fleming | Valid ways to look at results before the end |
| Power / MDE | Sample size before a test, achieved power after |

### Data quality

- **dbt tests:** each top-up continues the previous credit balance, dark spells never overlap, the daily replay adds up to the window totals, and keys are unique.
- **pytest (41 tests):** every experiment metric in the warehouse matches the simulator **exactly**.
- The statistics are unit-tested on known cases.
- Each decision rule is tested.
- The dashboard is rendered headlessly in every view.

## Quick start

```bash
git clone https://github.com/mitra02ayan/payg-experimentation-platform.git
cd payg-experimentation-platform
python3.12 -m venv .venv && source .venv/bin/activate
make install
make pipeline      # simulate → dbt build → analyse → grade → trust checks → readouts (~1 min)
make test          # 41 tests
make dashboard     # http://localhost:8501
```

| Command | What it does |
|---|---|
| `make simulate` | Generate raw data and the hidden ground truth |
| `make dbt` | Build and test all dbt models |
| `make analyze` | Estimate every experiment's effects |
| `make grade` | Compare estimates with the true effects |
| `make trust` | A/A tests, peeking, sequential designs, power |
| `make readout` | Write the decision readouts |
| `make lint` / `make test` | ruff / pytest |

**CI:** GitHub Actions rebuilds everything from scratch on every push and weekly. It runs lint and every test, then posts the decisions, the estimate-vs-truth table and the trust checks to the job summary.

## Repository layout

```
config/experiments.yml   experiment registry: hypothesis, dates, metrics, guardrail limits, minimum effects
simulator/               synthetic business with known effects and planted bugs
dbt/                     staging, intermediate, product and experiment marts, data tests
experiments/             stats engine, grading, trust checks, readouts
app/                     Streamlit dashboard (data.py holds the tested logic)
reports/                 analysis JSON, trust checks, readouts and charts
tests/                   pytest suite
docs/design.md           design document
```

## Limitations

- The data is simulated. Effects, noise and behaviour are realistic by construction, not measured.
- Customers are randomised individually. Spillovers (for example, agents serving both groups) are not modelled.
- The planner assumes the eligible population is enrolled at the start, as in these experiments. It does not model gradual enrolment.

Companion project: [payg-risk-platform](https://github.com/mitra02ayan/payg-risk-platform). It covers credit risk and collections targeting on the same kind of simulated PAYG business.

## License

MIT
