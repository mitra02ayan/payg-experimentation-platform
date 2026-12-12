# Experiment plan: EXP-04 Rescue Top-up

Pre-registered before launch. Numbers come from `analysis/sizing.py` (simulated data, the companion project's planner); `tests/test_plans.py` checks them.

## 1. Hypothesis

Allowing a 1-day top-up only when the light is already off reduces dark days for customers who go dark, without
raising mobile-money fees by more than 0.3 pts of revenue.

## 2. Design

| | |
|---|---|
| Unit | Customer |
| Population | All active customers on the start date (25,778 in the simulated market) |
| Split | 50 / 50, by a hash of customer ID (same mechanism as EXP-01 to EXP-03) |
| Duration | 28 days, with weeks 1–2 and 3–4 reported separately to check whether the effect fades |
| Treatment | PRD rules R1–R7. R8 (one rescue per dark spell) is **off**, so gaming can be measured |

## 3. Metrics

| Role | Metric | Analysis |
|---|---|---|
| **Primary** | Dark days per customer, **ever-dark stratum** | CUPED on pre-period dark days, Welch test |
| Secondary | Dark days per customer, whole market | CUPED |
| Secondary | Rescue top-ups per dark customer; days from going dark to the next top-up | Difference in means |
| Guardrail | Fees as a share of revenue: at most +0.3 pts | Delta method, CUPED |
| Guardrail | Revenue after fees per customer: no significant drop | CUPED |
| Guardrail (gaming) | Top-ups made while the light is on, per customer | Difference in means |
| Guardrail | SMS opt-outs; customer care contacts about top-up amounts | Difference in proportions |

**Why the primary metric uses a stratum.** Randomisation covers everyone, but the rescue top-up can only change
anything for customers who go dark. The **ever-dark stratum** is customers with at least one dark day in the 28 days
before launch: 40% of customers and 91% of dark days. It is defined only from pre-launch data and fixed before
launch, so it cannot be cherry-picked after the results come in. The whole-market effect is reported as a secondary
metric.

## 4. Sample size and power

Two-sided α = 0.05, target power 80%, CUPED (from the planner in the companion project):

| Analysis | Customers available | Expected effect (simulated) | Smallest detectable effect | Power |
|---|---|---|---|---|
| **Ever-dark stratum (primary)** | 10,206 | −0.354 dark days | 0.338 | **84%** |
| Whole market | 25,778 | −0.145 dark days | 0.148 | 78% |

With the whole market as the primary metric, the test would be slightly underpowered (78%), even with CUPED.
Concentrating on the customers the change can affect gives 84% power with the same customers and the same 28 days.

**Fee guardrail precision.** The 95% interval for the fee change will be about ±0.044 pts. With the simulated effect
of +0.24 pts, there is a 74% chance the interval's upper end clears the +0.3-pt limit. When it does not, the rule
below says HOLD and extend, not ship.

**Gaming signal.** Without gaming, top-ups made while the light is on should not fall (simulated: +1.0%). If 30% of
habit-prone customers waited for the light to go off, they would fall 1.6%; at 50%, 3.3%, which a 50/50 test detects
(z = −3.1).

## 5. Monitoring during the test

| Check | When | Action |
|---|---|---|
| Sample ratio (chi-square on assignment counts, overall and by channel) | Daily | p < 0.001: pause, fix logging, restart |
| `is_rescue_topup` logged and reconciling with payments | Daily, first week | Pause until fixed |
| Primary metric, O'Brien–Fleming boundaries (4 weekly looks) | Days 7, 14, 21, 28 | Stop early only if \|z\| crosses 4.05, 2.86, 2.34, 2.02 |
| Fee guardrail | Weekly | Stop if the interval's lower end is above +0.3 pts |
| Lit top-ups per customer | Weekly | See the kill criteria in the [launch plan](launch_plan.md) |

Looking at the primary metric daily and stopping at the first p < 0.05 would push the false-positive rate to 16.3%
(measured in the companion project); the weekly O'Brien–Fleming design keeps it at 3.4%.

## 6. Decision rules (applied in this order)

1. **INVALID:** sample ratio mismatch. Fix and rerun.
2. **STOP, GAMING:** lit top-ups per customer are significantly below control. Switch on R8 and rerun.
3. **ITERATE:** primary improved, but the fee guardrail is clearly breached (whole interval above +0.3 pts).
4. **SHIP:** primary improved, the fee interval stays at or below +0.3 pts, and revenue after fees did not drop significantly.
5. **HOLD:** primary improved, but the fee interval crosses +0.3 pts. Extend by 2 weeks and re-read.
6. **DON'T SHIP:** primary did not improve.

## 7. Analysis plan

- Intention to treat: everyone assigned is analysed in their group, whether or not they ever went dark.
- CUPED covariate: the same metric over the 28 days before launch.
- Secondary metrics are Holm-adjusted; guardrails are judged on their 95% intervals.
- The readout uses the companion project's automated readout format.
