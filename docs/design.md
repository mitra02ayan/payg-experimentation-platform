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
| On-time top-up rate | Share of credit expiries where the customer topped up before going dark | account-cycle |
| Days dark per account-month | Days the device was locked in a month | account-month |
| Revenue per user | Top-up amount per assigned user over the experiment window | user |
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
- **Lesson:** CUPED (using each user's pre-experiment on-time rate) shrinks confidence intervals, so the same test reaches a decision with fewer users.

### EXP-02: Micro top-ups (a trade-off)
- **Change:** allow 1-day top-ups instead of a 3-day minimum.
- **Primary metric:** days dark per account-month. **Secondary:** revenue per user (a ratio metric, analysed with the delta method). **Guardrail:** payment fees per revenue.
- **Built-in truth:** days dark fall, revenue is roughly flat, fees rise because there are more, smaller transactions.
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
            ->  dashboard/ (Streamlit): product health + experiment scorecards
CI: GitHub Actions rebuilds everything and runs the tests on every push
```

Tools: Python, DuckDB, dbt, SciPy/statsmodels, Streamlit, pytest, ruff, GitHub Actions.

## 7. Build plan

1. Design doc and repo skeleton
2. Event simulator with known effects and planted bugs
3. dbt models: staging, sessions, funnel, retention, experiment metrics, tests
4. Stats engine: difference in means, delta method, CUPED, SRM, Holm; unit tests
5. Trustworthiness: A/A simulations, peeking demo, sequential testing, power/MDE
6. Automated experiment readouts with decisions
7. Streamlit dashboard
8. CI and README

## 8. Success criteria

- Each experiment's estimated effect is within its 95% CI of the true effect (EXP-01, EXP-02).
- SRM is detected for EXP-03.
- 1,000 A/A tests produce a false-positive rate within 4–6%.
- CUPED reduces EXP-01's CI width by at least 20%.
- Peeking daily without correction shows an inflated false-positive rate; sequential testing brings it back to ~5%.
