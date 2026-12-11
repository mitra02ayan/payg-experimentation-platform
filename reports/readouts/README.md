# Experiment readouts

| Experiment | Decision | Primary metric | Effect | Why |
|---|---|---|---|---|
| [EXP-01 Reminder timing](EXP-01.md) | **SHIP** | On-time top-up rate | +3.08 pts | The primary metric improved and every guardrail held. |
| [EXP-02 Micro top-ups](EXP-02.md) | **ITERATE** | Dark days per user | -0.16 | The primary metric improved, but a guardrail was clearly breached. |
| [EXP-03 Upgrade banner](EXP-03.md) | **INVALID** | Upgrade rate | +1.31 pts | Sample ratio mismatch: the groups are not comparable, so no result can be trusted. |

Decision rules are documented at the top of experiments/readout.py.
