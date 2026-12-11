# Design: PAYG Experimentation Platform

## 1. Context

A fictional pay-as-you-go (PAYG) solar company sells home solar kits on credit. Customers top up via mobile money; each top-up buys days of light, and the device locks when credit runs out ("going dark").

Customers manage their account in a **customer app**: check remaining credit, top up, and receive reminders. The product team wants to improve repayment behaviour through the app, and needs a trustworthy way to decide which changes to ship.

This project builds that capability end to end: event data, product metrics, an experimentation engine, and decision-ready readouts. The data is simulated, so **the true effect of every experiment is known**, and the analysis methods can be graded against ground truth.

Companion project: [payg-risk-platform](https://github.com/mitra02ayan/payg-risk-platform) (credit risk and collections targeting on the same simulated business).

## 2. Questions this project answers

1. **How healthy is the product?** Activation funnel, weekly active users, retention cohorts, top-up behaviour.
2. **Did a change work?** Effect size with confidence intervals, not just a p-value.
3. **Can we trust the result?** Sample-ratio checks, guardrail metrics, no peeking bias.
4. **Should we ship it?** A clear decision per experiment: ship, don't ship, or iterate, with reasoning.

## 3. Product metrics

| Metric | Definition | Level |
|---|---|---|
| On-time top-up rate | Share of top-ups made while the light was still on (a ratio metric) | top-up |
| Days dark per user | Days the device was locked during the experiment window | user |
| Revenue per user | Top-up revenue per assigned user over the experiment window | user |
| Top-up conversion | Users who started a top-up in the app and completed payment | funnel |
| D7 / D30 app retention | Share of a signup cohort still opening the app 7 / 30 days later | cohort |
| SMS opt-out rate | Share of users who opt out of reminders (guardrail) | user |
| Payment fees per revenue | Mobile-money fees as a share of revenue (guardrail) | ratio |

## 4. Experiments (simulated, with known true effects)

Each experiment is designed to teach a different lesson.

### EXP-01: Reminder timing (a clean win)
- **Change:** move the credit-expiry SMS from the day credit runs out to one day before, plus an in-app push.
- **Primary metric:** on-time top-up rate. **Guardrail:** SMS opt-out rate.
- **Built-in truth:** a modest positive lift; opt-outs unchanged.
- **Lesson:** the metric is a ratio (on-time top-ups / top-ups), so it needs the delta method; CUPED on the linearised metric (using each user's pre-experiment behaviour) shrinks the confidence interval, so the same test reaches a decision with fewer users.

### EXP-02: Micro top-ups (a trade-off)
- **Change:** allow 1-day top-ups instead of a 3-day minimum.
- **Primary metric:** days dark per user. **Secondary:** revenue per user, top-ups per user. **Guardrail:** payment fees per revenue (a ratio metric, analysed with the delta method), allowed to rise by at most 0.3 points.
- **Built-in truth:** days dark fall, revenue is roughly flat, and fees rise because some customers switch to many small top-ups, each paying a fixed mobile-money fee.
- **Lesson:** a "winning" primary metric isn't enough; the guardrail turns the decision into "iterate", for example by testing a 2-day minimum.

### EXP-03: Upgrade banner (an invalid test)
- **Change:** show an upgrade offer to customers in good standing.
- **Primary metric:** upgrade conversion.
- **Built-in bug:** treatment assignments are not logged for users on an old app version, causing a sample ratio mismatch (SRM). The effect also decays after the first week (novelty).
- **Lesson:** the SRM check flags the test as untrustworthy before anyone reads the lift; the daily effect curve exposes the novelty effect.

## 5. Statistical methods

| Method | Why |
|---|---|
| Two-sample difference in means with CIs | Default effect estimate |
| Delta method | Correct variance for ratio metrics (revenue per user, fees per revenue) |
| CUPED | Variance reduction using pre-experiment data |
| SRM chi-square test | Detect broken randomisation or logging |
| Sequential testing (always-valid p-values) | Allow daily monitoring without inflating false positives |
| A/A simulation | Prove the pipeline's false-positive rate is at the nominal 5% |
| Power / MDE calculator | Size experiments before launch |
| Holm correction | Control false discoveries across secondary metrics |
| Segment effects | Check whether effects differ by customer group (with caution) |

## 6. Architecture

```
simulator/  ->  data/raw (events, assignments, top-ups)
            ->  dbt (DuckDB): staging -> product marts -> experiment metric marts
            ->  experiments/ (Python stats engine) -> readouts (markdown) + metrics JSON
            ->  app/ (Streamlit): product health, experiment scorecards, trust checks, planner
CI: GitHub Actions rebuilds everything and runs the tests on every push
```

Tools: Python, DuckDB, dbt, SciPy/statsmodels, Streamlit, pytest, ruff, GitHub Actions.

### dbt models

| Layer | Models | Purpose |
|---|---|---|
| staging | `stg_users`, `stg_topups`, `stg_app_events`, `stg_notifications`, `stg_sms_opt_outs`, `stg_upgrades`, `stg_experiment_assignments`, `stg_credit_opening_balances` | Typed, cleaned raw logs; first assignment wins |
| intermediate | `int_dark_spells`, `int_sessions` | Credit gaps turned into dark periods; events rolled up into sessions |
| product marts | `mart_daily_kpis`, `mart_topup_funnel_weekly`, `mart_retention_cohorts` | Product health |
| experiment marts | `exp_user_metrics`, `exp_user_day_metrics`, `exp_assignment_audit` | Per-customer window and pre-period metrics, daily replay, SRM diagnosis |

Tests check that each top-up continues the previous credit balance, that dark periods never overlap, that the daily
table adds up to the window table, and (in pytest) that every experiment metric matches the simulator exactly.

## 7. Simulated data

`simulator/simulate.py` writes what a real company would log to `data/raw/` (users, app events, top-ups,
notifications, SMS opt-outs, upgrades, experiment assignments, opening credit balances) and keeps the
answers in `data/truth/` (customer risk profiles and true effects), which the analysis never reads.

True effects come from replaying the same simulation with everyone in control and everyone in treatment,
using the same random numbers, so the difference is exactly the effect of the change.

## 8. Build plan

1. Design doc and repo skeleton
2. Event simulator with known effects and planted bugs
3. dbt models: staging, sessions, funnel, retention, experiment metrics, tests
4. Stats engine: difference in means, delta method, CUPED, SRM, Holm; unit tests
5. Trustworthiness: A/A simulations, peeking demo, sequential testing, power/MDE
6. Automated experiment readouts with decisions
7. Streamlit dashboard
8. CI and README

## 9. Success criteria

- EXP-01 and EXP-02: the 95% CI contains the true effect; across many re-randomisations, CIs cover the truth ~95% of the time.
- SRM is detected for EXP-03.
- 1,000 A/A tests produce a false-positive rate within 4–6%.
- CUPED narrows EXP-01's CI by roughly 20%.
- Peeking daily without correction shows an inflated false-positive rate; sequential testing brings it back to ~5%.
