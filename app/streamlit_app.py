"""
PAYG experimentation dashboard.

    streamlit run app/streamlit_app.py      (or: make dashboard)

Four tabs: product health, experiment scorecards, trust checks, and a planner for sizing the next experiment.
Reads the dbt warehouse and the JSON reports written by `make pipeline`; it never recomputes the analysis.
"""
from __future__ import annotations

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
import data as D  # noqa: E402

# Colours: one blue for "the metric", grey for reference, and business-impact colours on effect charts.
BLUE, GREY, GOOD, BAD, NEUTRAL = "#257de0", "#9c9c9c", "#008a17", "#ec4647", "#6a4ce2"
IMPACT = {"good": GOOD, "bad": BAD, "neutral": NEUTRAL, "not significant": GREY}
DECISION_STYLE = {"SHIP": "success", "ITERATE": "warning", "HOLD": "warning", "DON'T SHIP": "error", "INVALID": "error"}

st.set_page_config(page_title="PAYG experimentation", layout="wide")


@st.cache_resource
def con():
    return D.connect()


@st.cache_data
def load_product():
    c = con()
    return D.daily_kpis(c), D.funnel(c), D.retention(c)


@st.cache_data
def load_baseline(metric: str) -> dict:
    return D.metric_baseline(con(), metric)


def pct(x: float, d: int = 1) -> str:
    return f"{x * 100:.{d}f}%"


def fmt_value(x: float, metric: str) -> str:
    if metric in ("on_time_topup_rate", "fees_per_revenue", "upgrade_rate", "sms_opt_out_rate"):
        return pct(x, 2)
    return f"{x:,.0f}" if metric == "revenue_per_user" else f"{x:,.2f}"


def fmt_effect(x: float, metric: str) -> str:
    if metric in ("on_time_topup_rate", "fees_per_revenue", "upgrade_rate", "sms_opt_out_rate"):
        return f"{x * 100:+.2f} pts"
    return f"{x:+,.1f}" if metric == "revenue_per_user" else f"{x:+.3f}"


# ------------------------------------------------------------------------------------------------
st.title("PAYG experimentation platform")
st.caption("Synthetic pay-as-you-go solar customers, Jan–Jun 2025. Every number below is produced by "
           "`make pipeline` from simulated data with known true effects.")
tab_health, tab_exp, tab_trust, tab_plan = st.tabs(
    ["Product health", "Experiments", "Can we trust it?", "Plan an experiment"])

# ------------------------------------------------------------------------------------------------
with tab_health:
    kpis, fun, ret = load_product()
    st.subheader("Last 28 days vs the 28 before")
    cols = st.columns(4)
    for col, (name, label, is_rate, good_up) in zip(cols, [
            ("customers", "Active customers", False, True),
            ("app_dau", "Daily app users", False, True),
            ("on_time_topup_rate", "On-time top-up rate", True, True),
            ("dark_rate", "Customers without power", True, False)], strict=True):
        now, before = D.kpi_change(kpis, name)
        delta = f"{(now - before) * 100:+.1f} pts" if is_rate else f"{(now / before - 1) * 100:+.1f}%"
        col.metric(label, pct(now) if is_rate else f"{now:,.0f}", delta,
                   delta_color="normal" if good_up else "inverse")

    windows = pd.DataFrame([{"start": pd.Timestamp(e["start"]), "end": pd.Timestamp(e["end"]), "name": k}
                            for k, e in D.REGISTRY.items()])
    shade = alt.Chart(windows).mark_rect(opacity=0.08, color=BLUE).encode(x="start:T", x2="end:T")
    shade_lbl = alt.Chart(windows).mark_text(align="left", dx=4, dy=8, baseline="top", color=GREY).encode(
        x="start:T", y=alt.value(0), text="name:N")

    def daily_chart(col: str, title: str, fmt: str = ".0%") -> alt.LayerChart:
        df = kpis[["day", col]].copy()
        df["7-day average"] = df[col].rolling(7, min_periods=1).mean()
        base = alt.Chart(df).encode(x=alt.X("day:T", title=None))
        daily = base.mark_line(color=GREY, strokeWidth=1, opacity=0.5).encode(
            y=alt.Y(f"{col}:Q", title=None, axis=alt.Axis(format=fmt)))
        avg = base.mark_line(color=BLUE, strokeWidth=2).encode(
            y="7-day average:Q",
            tooltip=[alt.Tooltip("day:T"), alt.Tooltip(f"{col}:Q", format=".1%", title="day"),
                     alt.Tooltip("7-day average:Q", format=".1%")])
        return (shade + shade_lbl + daily + avg).properties(title=title, height=240)

    c1, c2 = st.columns(2)
    c1.altair_chart(daily_chart("on_time_topup_rate", "On-time top-up rate (shaded: experiment windows)"),
                    width="stretch")
    c2.altair_chart(daily_chart("dark_rate", "Share of customers without power"), width="stretch")

    c3, c4 = st.columns(2)
    f = fun.melt(id_vars="week_start", value_vars=["view_rate", "start_rate", "payment_success_rate"],
                 var_name="step", value_name="rate")
    f["step"] = f["step"].map({"view_rate": "Session → viewed balance", "start_rate": "Viewed → started top-up",
                               "payment_success_rate": "Started → payment succeeded"})
    c3.altair_chart(alt.Chart(f).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=30)).encode(
        x=alt.X("week_start:T", title=None),
        y=alt.Y("rate:Q", axis=alt.Axis(format="%"), title=None, scale=alt.Scale(zero=False)),
        color=alt.Color("step:N", scale=alt.Scale(range=["#257de0", "#f47230", "#00b894"]),
                        legend=alt.Legend(orient="bottom", title=None, labelLimit=260)),
        tooltip=["week_start:T", "step:N", alt.Tooltip("rate:Q", format=".1%")],
    ).properties(title="In-app top-up funnel, weekly", height=260), width="stretch")

    r = ret[ret["week_n"] > 0].copy()
    r["cohort"] = r["cohort_week"].dt.strftime("%d %b")
    c4.altair_chart(alt.Chart(r).mark_rect(stroke="white", strokeWidth=1).encode(
        x=alt.X("week_n:O", title="Weeks since signup"),
        y=alt.Y("cohort:O", title="Signup week", sort=None),
        color=alt.Color("retention_rate:Q", scale=alt.Scale(scheme="blues", domain=[0, 1]),
                        legend=alt.Legend(format="%", title="Still using app")),
        tooltip=["cohort:O", "week_n:O", "cohort_size:Q", alt.Tooltip("retention_rate:Q", format=".1%")],
    ).properties(title="App retention by signup cohort", height=260), width="stretch")

# ------------------------------------------------------------------------------------------------
with tab_exp:
    summary = []
    for k, e in D.REGISTRY.items():
        dec = D.decide(D.analysis(k), e)
        summary.append({"Experiment": f"{k} {e['name']}", "Decision": dec["decision"], "Why": dec["reason"]})
    st.dataframe(pd.DataFrame(summary), hide_index=True, width="stretch")

    exp_id = st.selectbox("Experiment", list(D.REGISTRY), format_func=lambda k: f"{k}: {D.REGISTRY[k]['name']}")
    exp, res = D.REGISTRY[exp_id], D.analysis(exp_id)
    dec = D.decide(res, exp)
    getattr(st, DECISION_STYLE[dec["decision"]])(f"**{dec['decision']}**: {dec['reason']}")
    st.markdown(f"**Hypothesis:** {exp['hypothesis']}")

    srm = res["srm"]
    a, b, c, d = st.columns(4)
    a.metric("Customers", f"{srm['n_control'] + srm['n_treatment']:,}")
    b.metric("Treatment share", pct(srm["observed_treatment_share"]), f"planned {pct(srm['expected_treatment_share'], 0)}",
             delta_color="off", delta_arrow="off")
    c.metric("Sample ratio check", "FAILED" if srm["srm_detected"] else "passed", f"p = {srm['p_value']:.2g}",
             delta_color="off", delta_arrow="off")
    d.metric("Window", f"{pd.Timestamp(res['start']):%d %b} – {pd.Timestamp(res['end']):%d %b}", "28 days",
             delta_color="off", delta_arrow="off")
    if srm["srm_detected"]:
        by_v = pd.DataFrame([{"App version": v, "Control": s["n_control"], "Treatment": s["n_treatment"],
                              "Treatment share": pct(s["observed_treatment_share"]), "p-value": f"{s['p_value']:.2g}"}
                             for v, s in res["srm_by_app_version"].items()])
        st.markdown("**Where the mismatch comes from:** split by app version")
        st.dataframe(by_v, hide_index=True)

    tbl = D.effects_table(res)
    view = pd.DataFrame({
        "Metric": tbl["label"], "Role": tbl["role"],
        "Control": [fmt_value(v, m) for v, m in zip(tbl["control"], tbl["metric"], strict=True)],
        "Treatment": [fmt_value(v, m) for v, m in zip(tbl["treatment"], tbl["metric"], strict=True)],
        "Effect (CUPED)": [fmt_effect(v, m) for v, m in zip(tbl["effect"], tbl["metric"], strict=True)],
        "95% CI": [f"{fmt_effect(lo, m)} to {fmt_effect(hi, m)}"
                   for lo, hi, m in zip(tbl["ci_low"], tbl["ci_high"], tbl["metric"], strict=True)],
        "p": [f"{p:.2g}" for p in tbl["p_value"]],
        "Holm p": ["" if pd.isna(p) else f"{p:.2g}" for p in tbl["holm_p"]],
        "CI narrower with CUPED": [pct(x, 0) for x in tbl["ci_narrower"]],
        "Business impact": tbl["impact"]})
    st.dataframe(view, hide_index=True, width="stretch")

    rel = tbl.assign(lo=tbl["relative"] * tbl["ci_low"] / tbl["effect"], hi=tbl["relative"] * tbl["ci_high"] / tbl["effect"])
    base = alt.Chart(rel).encode(y=alt.Y("label:N", title=None, sort=list(rel["label"])))
    forest = (alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=GREY).encode(x="x:Q")
              + base.mark_rule(strokeWidth=2).encode(
                  x=alt.X("lo:Q", title="Relative effect vs control (95% CI)", axis=alt.Axis(format="%")), x2="hi:Q",
                  color=alt.Color("impact:N", scale=alt.Scale(domain=list(IMPACT), range=list(IMPACT.values())),
                                  legend=alt.Legend(orient="bottom", title="Business impact")))
              + base.mark_point(filled=True, size=90).encode(
                  x="relative:Q", color="impact:N",
                  tooltip=["label:N", alt.Tooltip("relative:Q", format="+.1%"), alt.Tooltip("lo:Q", format="+.1%"),
                           alt.Tooltip("hi:Q", format="+.1%"), "impact:N"]))
    st.altair_chart(forest.properties(height={"step": 44}), width="stretch")
    if exp["guardrails"]:
        st.markdown("**Guardrails:** " + "; ".join(
            f"{D.METRICS[g]['label']}: {s}" for g, s in dec["guardrails"].items()))

    with st.expander("Full written readout"):
        body = D.readout_md(exp_id).split("\n", 1)[1]
        st.markdown("\n".join(line for line in body.splitlines() if not line.startswith("![")))

# ------------------------------------------------------------------------------------------------
with tab_trust:
    t = D.trust()
    st.markdown("Four checks on the method itself, run on the simulated customers.")
    a, b, c, d = st.columns(4)
    a.metric("A/A false positives", pct(t["aa_cuped"]["false_positive_rate"]), "target 5%", delta_color="off", delta_arrow="off")
    b.metric("Peeking daily", pct(t["peeking"]["fpr_peeking_daily"]), "stop at first p < 0.05", delta_color="off", delta_arrow="off")
    c.metric("O'Brien–Fleming weekly", pct(t["peeking"]["fpr_obrien_fleming_weekly"]), "valid early looks",
             delta_color="off", delta_arrow="off")
    d.metric("mSPRT daily", pct(t["peeking"]["fpr_msprt_daily"]), "always valid, conservative", delta_color="off", delta_arrow="off")

    pk = pd.DataFrame({"days": range(1, len(t["peeking"]["fpr_by_days_peeked"]) + 1),
                       "rate": t["peeking"]["fpr_by_days_peeked"]})
    line = alt.Chart(pk).mark_line(color=BAD, strokeWidth=2).encode(
        x=alt.X("days:Q", title="Days checked (stop at first p < 0.05)"),
        y=alt.Y("rate:Q", title="False-positive rate", axis=alt.Axis(format="%")),
        tooltip=["days:Q", alt.Tooltip("rate:Q", format=".1%")])
    target = alt.Chart(pd.DataFrame({"y": [0.05]})).mark_rule(color=GREY, strokeDash=[4, 4]).encode(y="y:Q")
    tl = alt.Chart(pd.DataFrame({"y": [0.05], "x": [28], "t": ["5% target"]})).mark_text(
        align="right", dy=-6, color=GREY).encode(x="x:Q", y="y:Q", text="t:N")
    c1, c2 = st.columns(2)
    c1.altair_chart((line + target + tl).properties(title="Peeking every day inflates false positives", height=280),
                    width="stretch")

    sq = t["sequential_exp02"]
    sdf = pd.DataFrame({"day": sq["day"], "|z|": [abs(z) for z in sq["z"]]})
    bounds = pd.DataFrame({"day": sq["obf_look_days"], "bound": sq["obf_bounds"]})
    zl = alt.Chart(sdf).mark_line(color=BLUE, strokeWidth=2).encode(
        x=alt.X("day:Q", title="Day of EXP-02"), y=alt.Y("|z|:Q", title="|z| for dark days (CUPED)"),
        tooltip=["day:Q", alt.Tooltip("|z|:Q", format=".2f")])
    bl = alt.Chart(bounds).mark_point(shape="diamond", size=90, filled=True, color=BAD).encode(
        x="day:Q", y="bound:Q", tooltip=["day:Q", alt.Tooltip("bound:Q", format=".2f", title="stop if |z| above")])
    bt = alt.Chart(bounds.head(1)).mark_text(align="left", dx=8, color=BAD).encode(
        x="day:Q", y="bound:Q", text=alt.value("stop boundary"))
    c2.altair_chart((zl + bl + bt).properties(
        title=f"O'Brien–Fleming stops EXP-02 on day {sq['obf_stop_day']}", height=280),
        width="stretch")

    st.markdown("**Power: what CUPED buys**")
    st.dataframe(pd.DataFrame([{
        "Experiment": p["experiment_id"], "Needed per arm (raw)": f"{p['n_per_arm_needed_raw']:,}",
        "Needed per arm (CUPED)": f"{p['n_per_arm_needed_cuped']:,}", "Had per arm": f"{p['n_per_arm_actual']:,.0f}",
        "Power raw": pct(p["power_raw"], 0), "Power CUPED": pct(p["power_cuped"], 0)} for p in t["power"]]),
        hide_index=True)

# ------------------------------------------------------------------------------------------------
with tab_plan:
    st.markdown("Size the next experiment. Spread and pre-period correlation come from the latest control group "
                "that measured the metric.")
    metric = st.selectbox("Primary metric", ["dark_days_per_user", "on_time_topup_rate", "revenue_per_user",
                                             "upgrade_rate", "topups_per_user"],
                          format_func=lambda m: D.METRICS[m]["label"])
    base = load_baseline(metric)
    is_rate = metric in ("on_time_topup_rate", "upgrade_rate")
    c1, c2, c3, c4 = st.columns(4)
    if is_rate:
        effect = c1.number_input("Smallest effect worth detecting (pts)", 0.05, 20.0, 1.0, 0.05) / 100
    else:
        default = {"dark_days_per_user": 0.2, "revenue_per_user": 50.0, "topups_per_user": 0.1}[metric]
        effect = c1.number_input("Smallest effect worth detecting", 0.001, 10_000.0, default)
    share = c2.slider("Share in treatment", 0.1, 0.5, 0.5, 0.05)
    alpha = c3.selectbox("Significance level", [0.01, 0.05, 0.10], index=1)
    power = c4.selectbox("Power", [0.8, 0.9], index=0)
    eligible = st.number_input("Eligible customers", 1_000, 1_000_000, base["eligible"], 1_000,
                               help=f"Default: customers enrolled in {base['source']}")

    p = D.plan(base, effect, share, alpha, power, eligible)
    st.caption(f"Baseline {fmt_value(base['mean'], metric)} · per-customer SD {base['sd']:.3g} · "
               f"pre-period correlation {base['rho']:.2f} (from {base['source']} control)")
    a, b, c = st.columns(3)
    a.metric("Customers needed, no CUPED", f"{p['raw']['needed']:,}", pct(p["raw"]["share_of_eligible"], 0) + " of eligible",
             delta_color="off", delta_arrow="off")
    b.metric("Customers needed, with CUPED", f"{p['cuped']['needed']:,}",
             pct(p["cuped"]["share_of_eligible"], 0) + " of eligible", delta_color="off", delta_arrow="off")
    c.metric("Smallest detectable effect using everyone (CUPED)", fmt_effect(p["cuped"]["mde_with_all"], metric).lstrip("+"))
    if not p["cuped"]["feasible"]:
        st.error("Not enough eligible customers even with CUPED. Target a larger effect, widen eligibility, "
                 "or measure a less noisy metric.")
    elif not p["raw"]["feasible"]:
        st.warning("Only feasible with CUPED: plan the analysis with pre-period adjustment from day one.")
    else:
        st.success("Feasible without CUPED; CUPED would let you run on fewer customers or detect a smaller effect.")

    curve = D.power_curve(base, eligible, share, alpha, max(effect * 2.5, p["raw"]["mde_with_all"] * 1.5))
    chart = alt.Chart(curve).mark_line(strokeWidth=2).encode(
        x=alt.X("effect:Q", title="True effect" + (" (share)" if is_rate else "")),
        y=alt.Y("power:Q", axis=alt.Axis(format="%"), title="Chance of detecting it"),
        color=alt.Color("analysis:N", scale=alt.Scale(domain=["Without CUPED", "With CUPED"], range=[GREY, BLUE]),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=["analysis:N", alt.Tooltip("effect:Q", format=".4g"), alt.Tooltip("power:Q", format=".0%")])
    rule = alt.Chart(pd.DataFrame({"x": [effect]})).mark_rule(strokeDash=[4, 4], color=GREY).encode(x="x:Q")
    st.altair_chart((chart + rule).properties(title=f"Power with {eligible:,} customers", height=300),
                    width="stretch")
