"""
Turn each experiment's analysis into a decision-ready readout: the document a product team reads before
deciding to ship.

Decision rules (applied in this order, the same for every experiment):
  1. INVALID       Sample ratio mismatch: randomisation or logging is broken, so no metric can be trusted.
  2. ITERATE       Primary metric improved significantly, but a guardrail is breached (its whole 95% CI is
                   past the allowed limit). The idea works; this version costs too much.
  3. SHIP          Primary metric improved significantly and every guardrail's CI stays inside its limit.
  4. HOLD          Primary improved but a guardrail's CI crosses its limit: not proven safe yet. Extend.
  5. DON'T SHIP    Primary metric did not improve significantly.

Reads reports/analysis/, reports/trust/ and the warehouse; writes reports/readouts/<experiment>.md,
one chart per experiment and reports/readouts/README.md (the portfolio summary).
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS = ROOT / "reports" / "analysis"
TRUST = ROOT / "reports" / "trust" / "trust.json"
OUT = ROOT / "reports" / "readouts"
WAREHOUSE = ROOT / "data" / "warehouse.duckdb"
REGISTRY = {e["id"]: e for e in yaml.safe_load((ROOT / "config" / "experiments.yml").read_text())["experiments"]}

COUNT_METRICS = {"dark_days_per_user", "topups_per_user", "revenue_per_user"}
# which way is good for the business (None = neither, e.g. more top-ups is just behaviour)
GOOD_DIRECTION = {"on_time_topup_rate": 1, "dark_days_per_user": -1, "topups_per_user": None,
                  "revenue_per_user": 1, "fees_per_revenue": -1, "upgrade_rate": 1, "sms_opt_out_rate": -1}


# ------------------------------------------------------------------------------------------------
# Decision logic
# ------------------------------------------------------------------------------------------------
def improved(est: dict, direction: str) -> bool:
    return est["ci_low"] > 0 if direction == "increase" else est["ci_high"] < 0


def guardrail_status(est: dict, max_increase: float) -> str:
    if est["ci_low"] > max_increase:
        return "breached"
    if est["ci_high"] > max_increase:
        return "not ruled out"
    return "passed"


def decide(res: dict, exp: dict) -> dict:
    primary = res["metrics"][exp["primary"]["metric"]]["cuped"]
    guards = {g["metric"]: guardrail_status(res["metrics"][g["metric"]]["cuped"], g["max_increase"])
              for g in exp["guardrails"]}
    win = improved(primary, exp["primary"]["direction"])
    if res["srm"]["srm_detected"]:
        decision, why = "INVALID", "Sample ratio mismatch: the groups are not comparable, so no result can be trusted."
    elif win and any(s == "breached" for s in guards.values()):
        decision, why = "ITERATE", "The primary metric improved, but a guardrail was clearly breached."
    elif win and all(s == "passed" for s in guards.values()):
        decision, why = "SHIP", "The primary metric improved and every guardrail held."
    elif win:
        decision, why = "HOLD", "The primary metric improved, but a guardrail risk is not yet ruled out."
    else:
        decision, why = "DON'T SHIP", "The primary metric did not improve significantly."
    return {"decision": decision, "reason": why, "primary_improved": win, "guardrails": guards}


# ------------------------------------------------------------------------------------------------
# Formatting helpers
# ------------------------------------------------------------------------------------------------
def val(x: float, name: str) -> str:
    if name == "revenue_per_user":
        return f"{x:,.0f}"
    if name in COUNT_METRICS:
        return f"{x:.2f}"
    return f"{x:.2%}"


def eff(x: float, name: str) -> str:
    if name == "revenue_per_user":
        return f"{x:+,.1f}"
    if name in COUNT_METRICS:
        return f"{x:+.2f}"
    return f"{x * 100:+.2f} pts"


def results_table(res: dict) -> str:
    lines = ["| Metric | Role | Control | Effect | 95% CI | Relative | p-value |",
             "|---|---|---|---|---|---|---|"]
    for name, r in res["metrics"].items():
        e = r["cuped"]
        p = f"{e['p_value']:.2g}"
        if "holm" in r:
            p += f" (Holm {r['holm']['p_adjusted']:.2g})"
        lines.append(f"| {r['label']} | {r['role']} | {val(e['control'], name)} | **{eff(e['effect'], name)}** | "
                     f"{eff(e['ci_low'], name)} to {eff(e['ci_high'], name)} | {e['relative_effect']:+.1%} | {p} |")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------
# Charts
# ------------------------------------------------------------------------------------------------
def forest_chart(res: dict, path: Path) -> None:
    names = list(res["metrics"])
    fig, ax = plt.subplots(figsize=(7, 0.6 * len(names) + 1.2))
    for i, n in enumerate(names):
        e = res["metrics"][n]["cuped"]
        c = e["control"]
        lo, mid, hi = e["ci_low"] / c * 100, e["effect"] / c * 100, e["ci_high"] / c * 100
        good = GOOD_DIRECTION.get(n)
        if lo < 0 < hi:
            colour = "#7f8c8d"                                   # not significant
        elif good is None:
            colour = "#2471a3"                                   # significant, neither good nor bad
        else:
            colour = "#27ae60" if np.sign(mid) == good else "#c0392b"
        ax.plot([lo, hi], [i, i], color=colour, lw=3)
        ax.scatter(mid, i, color=colour, zorder=3, s=40)
    ax.axvline(0, color="black", lw=0.8)
    ax.set_yticks(range(len(names)), [res["metrics"][n]["label"] for n in names])
    ax.invert_yaxis()
    ax.set(xlabel="Effect relative to control (%), 95% CI\ngreen = good for the business, red = bad, grey = not significant",
           title=f"{res['experiment_id']} {res['name']}")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def novelty(con, exp_id: str) -> dict:
    """Daily upgrade rate per arm by day of experiment, and the effect in week 1 vs weeks 3-4."""
    rows = con.sql(f"""
        select day_number, variant, avg(upgraded) as rate
        from marts.exp_user_day_metrics where experiment_id = '{exp_id}'
        group by 1, 2 order by 1, 2
    """).fetchall()
    days = sorted({r[0] for r in rows})
    rate = {(d, v): r for d, v, r in rows}
    t = np.array([rate[(d, "treatment")] for d in days])
    c = np.array([rate[(d, "control")] for d in days])
    return {"days": days, "treatment": t.tolist(), "control": c.tolist(),
            "daily_lift_week1": float((t[:7] - c[:7]).mean()), "daily_lift_weeks3_4": float((t[14:] - c[14:]).mean())}


def novelty_chart(nv: dict, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(7, 3.6))
    kernel = np.ones(7) / 7
    for key, colour, label in (("treatment", "#2471a3", "Banner (treatment)"), ("control", "#7f8c8d", "No banner (control)")):
        daily = np.array(nv[key]) * 100
        ax.plot(nv["days"], daily, color=colour, lw=0.8, alpha=0.35)
        ax.plot(nv["days"][6:], np.convolve(daily, kernel, "valid"), color=colour, lw=2.5, label=f"{label}, 7-day average")
    ax.set(xlabel="Day of experiment", ylabel="Customers upgrading that day (%)",
           title="EXP-03: the banner's pull fades after the first week")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


# ------------------------------------------------------------------------------------------------
# Readout text
# ------------------------------------------------------------------------------------------------
def write_readout(res: dict, exp: dict, d: dict, trust: dict, con) -> str:
    k = exp["id"]
    m = res["metrics"]
    p = m[exp["primary"]["metric"]]["cuped"]
    s = res["srm"]
    forest_chart(res, OUT / f"{k}_effects.png")

    lines = [f"# {k}: {exp['name']}", "", f"**Decision: {d['decision']}** — {d['reason']}", ""]

    # --- TL;DR, specific to each outcome
    tldr = []
    if k == "EXP-01":
        dark = m["dark_days_per_user"]["cuped"]
        tldr += [f"Reminding customers a day earlier raised the on-time top-up rate by **{eff(p['effect'], 'x')}** "
                 f"({val(p['control'], 'x')} to {val(p['control'] + p['effect'], 'x')}), CI {eff(p['ci_low'], 'x')} "
                 f"to {eff(p['ci_high'], 'x')}.",
                 f"Customers also spent fewer days in the dark ({abs(dark['effect']):.2f} fewer per customer over "
                 f"4 weeks) and SMS opt-outs did not rise.",
                 "Recommendation: roll out to all SMS-opted-in customers and keep opt-outs on the weekly dashboard."]
    elif k == "EXP-02":
        dark, fees = m["dark_days_per_user"]["cuped"], m["fees_per_revenue"]["cuped"]
        rev = m["revenue_per_user"]["cuped"]
        limit = exp["guardrails"][0]["max_increase"]
        fee_cost = fees["effect"] * (rev["control"] + rev["effect"])
        tldr += [f"1-day top-ups cut days in the dark by **{abs(dark['effect']):.2f} days** per customer "
                 f"over 4 weeks ({dark['relative_effect']:+.1%}), CI {abs(dark['ci_high']):.2f} to "
                 f"{abs(dark['ci_low']):.2f} days.",
                 f"But customers made {eff(m['topups_per_user']['cuped']['effect'], 'topups_per_user')} more top-ups each, "
                 f"and each one carries a fixed mobile-money fee: fees rose **{eff(fees['effect'], 'x')}** of revenue "
                 f"(CI {eff(fees['ci_low'], 'x')} to {eff(fees['ci_high'], 'x')}), past the {limit * 100:.1f}-point limit. "
                 f"That is about {fee_cost:,.0f} extra in fees per customer every 4 weeks, with no revenue gain "
                 f"({eff(rev['effect'], 'revenue_per_user')}, not significant).",
                 "Recommendation: keep the idea, change the design. Test a 2-day minimum, or negotiate a lower "
                 "fixed fee for small payments, then rerun."]
        seq = trust["sequential_exp02"]
        if seq.get("obf_stop_day"):
            tldr.append(f"Monitoring note: with weekly O'Brien-Fleming checks this test could have stopped on day "
                        f"{seq['obf_stop_day']} of 28 (see reports/trust/sequential_exp02.png).")
    elif k == "EXP-03":
        bv = res["srm_by_app_version"]
        audit = con.sql("select app_version, exposed_users from marts.exp_assignment_audit "
                        "where experiment_id = 'EXP-03' and variant = 'not logged'").fetchall()
        missing = sum(x[1] for x in audit)
        nv = novelty(con, k)
        novelty_chart(nv, OUT / "EXP-03_novelty.png")
        tldr += [f"The treatment group is **{s['observed_treatment_share']:.1%}** of customers instead of 50% "
                 f"(SRM p = {s['p_value']:.1g}). The shortfall is entirely in the old app (v1 SRM p = "
                 f"{bv['v1']['p_value']:.1g}; v2 p = {bv['v2']['p_value']:.2f}).",
                 f"Cause: {missing:,} old-app customers saw the banner but have no assignment record, so the "
                 "assignment service is not logging treatment on app v1. They are missing from the analysis, and "
                 "they are less engaged than average, which skews every metric.",
                 f"The banner does seem to drive upgrades, but its pull fades: the daily lift is "
                 f"{nv['daily_lift_week1'] * 100:.2f} pts in week 1 vs {nv['daily_lift_weeks3_4'] * 100:.2f} pts in "
                 "weeks 3-4, so a 4-week average overstates the long-run effect.",
                 "Recommendation: do not ship on these numbers. Fix assignment logging on app v1, rerun for at "
                 "least 6 weeks, and judge the effect on weeks 3 onward."]
    lines += ["## Summary", "", *[f"- {t}" for t in tldr], ""]

    # --- design
    lines += ["## Design", "",
              f"- **Hypothesis:** {exp['hypothesis'].strip()}",
              f"- **Change:** {exp['change']}",
              f"- **Who:** {exp['population']}; split {int(exp['split']['control'] * 100)}/"
              f"{int(exp['split']['treatment'] * 100)} by a hash of customer ID",
              f"- **When:** {exp['start']} to {exp['end']} (28 days)",
              f"- **Primary metric:** {m[exp['primary']['metric']]['label']} ({exp['primary']['direction']}), "
              f"smallest effect worth detecting {eff(exp['primary']['mde'], exp['primary']['metric']).lstrip('+')}",
              "- **Guardrails:** " + (", ".join(f"{m[g['metric']]['label']} may rise by at most "
                                                f"{eff(g['max_increase'], g['metric'])}" for g in exp["guardrails"])
                                       or "none"),
              ""]

    # --- trust
    aa = trust["aa_cuped"]["false_positive_rate"]
    lines += ["## Can we trust it?", "",
              f"- **Sample ratio:** control {s['n_control']:,} vs treatment {s['n_treatment']:,}, "
              f"p = {s['p_value']:.2g} → " + ("**FAILED**" if s["srm_detected"] else "passed"),
              f"- **Pipeline false-positive rate** (1,000 A/A tests): {aa:.1%} against a promised 5%",
              f"- **Variance reduction:** CUPED removed {p['variance_reduction']:.0%} of the primary metric's variance",
              ""]

    # --- results
    lines += ["## Results", "", "Effects are CUPED-adjusted; secondary p-values are also shown Holm-adjusted.", "",
              results_table(res), "", f"![Effects]({k}_effects.png)", ""]
    if k == "EXP-03":
        lines += ["![Novelty](EXP-03_novelty.png)", ""]

    if exp["guardrails"]:
        lines += ["## Guardrails", ""]
        for g in exp["guardrails"]:
            e = m[g["metric"]]["cuped"]
            lines.append(f"- {m[g['metric']]['label']}: {eff(e['effect'], g['metric'])} "
                         f"(CI {eff(e['ci_low'], g['metric'])} to {eff(e['ci_high'], g['metric'])}), limit "
                         f"{eff(g['max_increase'], g['metric'])} → **{d['guardrails'][g['metric']]}**")
        lines.append("")

    lines += ["---", "_Generated by experiments/readout.py from the analysis and trust reports._", ""]
    return "\n".join(lines)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    trust = json.loads(TRUST.read_text())
    con = duckdb.connect(str(WAREHOUSE), read_only=True)
    summary = []
    for k, exp in REGISTRY.items():
        res = json.loads((ANALYSIS / f"{k}.json").read_text())
        d = decide(res, exp)
        (OUT / f"{k}.md").write_text(write_readout(res, exp, d, trust, con))
        p = res["metrics"][exp["primary"]["metric"]]["cuped"]
        summary.append((k, exp["name"], d["decision"], m_label(res, exp), eff(p["effect"], exp["primary"]["metric"]),
                        d["reason"]))
        print(f"{k} {exp['name']:<16} {d['decision']:<10} {d['reason']}")

    index = ["# Experiment readouts", "",
             "| Experiment | Decision | Primary metric | Effect | Why |", "|---|---|---|---|---|"]
    index += [f"| [{k} {n}]({k}.md) | **{dec}** | {lab} | {e} | {why} |" for k, n, dec, lab, e, why in summary]
    index += ["", "Decision rules are documented at the top of experiments/readout.py.", ""]
    (OUT / "README.md").write_text("\n".join(index))
    print(f"wrote {OUT.relative_to(ROOT)}/")


def m_label(res: dict, exp: dict) -> str:
    return res["metrics"][exp["primary"]["metric"]]["label"]


if __name__ == "__main__":
    main()
