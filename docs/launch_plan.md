# Launch plan: Rescue Top-up

How the rescue top-up goes from code to every customer, and what would stop it. Thresholds come from
`analysis/sizing.py`; `tests/test_plans.py` checks them.

## 1. Phases

| Phase | Who gets it | Length | Goal | Exit criteria |
|---|---|---|---|---|
| 0. Readiness | Nobody | 1–2 weeks | Everything works before customers see it | Checklist below complete |
| 1. Canary | 2% of customers in one region | 3 days | Payments, unlocks and logging work end to end | No payment errors; rescue top-ups reconcile with finance; no care spike |
| 2. Experiment (EXP-04) | 50% of the market | 28 days | Measure the effect ([experiment plan](experiment_plan.md)) | A decision under the pre-registered rules |
| 3. Rollout | 95% of the market | 2 weeks | Ship to everyone except a holdout | Guardrails stay inside the limits at full scale |
| 4. Holdout read | 5% holdout | 8 weeks | Check whether the benefit lasts or customers learn to game it | Benefit still visible at weeks 5–8; then release the holdout |
| 5. Other markets | Market by market | Per market | Repeat phases 1–3 with each market's fee schedule | Finance sign-off per market |

## 2. Readiness checklist (phase 0)

| Item | Owner |
|---|---|
| R1–R7 built behind a feature flag, per market and per group | Payments engineering |
| App and USSD show the 1-day option only while dark; tested on both app versions | App and USSD |
| "Credit finished" and rejection SMS copy approved | Messaging |
| Finance approves the fee guardrail and reconciles `is_rescue_topup` on test data | Finance |
| Care script and agent briefing delivered | Customer care, field ops |
| Assignment logging tested on **every** app version and channel (EXP-03 lost its old-app logs) | Data |
| Monitoring dashboard live: dark days, rescue top-ups, fees, lit top-ups, sample ratio | Data |

## 3. Kill criteria

Any one of these switches the flag off, or changes the rule, the same day.

| Signal | Threshold | Action |
|---|---|---|
| Payment or unlock errors on rescue top-ups | Any confirmed case of paying without unlocking | Flag off, fix, restart canary |
| Sample ratio mismatch | p < 0.001 | Pause; fix logging; restart the experiment |
| Fee guardrail | 95% interval entirely above +0.3 pts | Stop (ITERATE) |
| **Gaming:** lit top-ups per customer | Significantly below control (95% interval below 0) | Switch on R8 (one rescue per dark spell) and re-measure for 2 weeks |
| Customer care contacts about top-up amounts | Double the pre-launch weekly level | Review the copy and agent briefing; pause if it keeps rising |

**Why lit top-ups catch gaming.** The rescue top-up does not change anything while the light is on, so lit top-ups
should hold steady (simulated: +1.0%). Customers who let their light go off on purpose skip lit top-ups. If 30% of
habit-prone customers did this, lit top-ups would fall 1.6% and the dark-day benefit would drop to 0.083; at 50%,
they would fall 3.3%, a clear signal, and the benefit would drop to 0.041.

## 4. Rollback

- The feature flag turns the rule off in minutes, with no release.
- Customers who already bought a rescue day keep it; nothing is clawed back.
- After a rollback, the next "credit finished" SMS reverts to the old copy.

## 5. Stakeholders

| Group | What they need | When |
|---|---|---|
| Finance | Fee forecast, guardrail, reconciliation | Before phase 1; weekly during phase 2 |
| Customer care | Script, FAQ, escalation path | Before phase 1 |
| Field ops and agents | One-page briefing: what changed and how to explain it | Before phase 1 |
| Leadership | Decision memo using the experiment readout | End of phase 2 |
| Payments and app teams | Kill-criteria owner and on-call during the canary | Phases 1–3 |

## 6. Timeline (from approval)

| Week | Milestone |
|---|---|
| 1–2 | Phase 0: build, readiness checklist |
| 3 | Phase 1: canary |
| 4–7 | Phase 2: experiment |
| 8 | Decision and readout |
| 8–9 | Phase 3: rollout to 95% |
| 9–16 | Phase 4: holdout read |
