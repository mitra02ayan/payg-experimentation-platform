"""
Customer-app simulator for the PAYG experimentation platform.

Simulates a fictional pay-as-you-go solar business day by day: customers top up credit to keep their
light on, open the customer app, receive expiry reminders and occasionally upgrade their kit.
Three experiments from config/experiments.yml run on top of this behaviour.

Because the data is simulated, the TRUE effect of every experiment is known. It is measured with
common random numbers: the same simulation is replayed with everyone in control and with everyone
in treatment, and the difference in each metric is the ground truth that the analysis is graded on.

Outputs
  data/raw/    what a real company would log (users, app events, top-ups, notifications,
               opt-outs, upgrades, experiment assignments, opening credit balances)
  data/truth/  hidden from analysis: customer risk profiles and true experiment effects

Usage
  python simulator/simulate.py
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = yaml.safe_load((ROOT / "config" / "experiments.yml").read_text())
SIM = CONFIG["simulation"]
START = date.fromisoformat(str(SIM["start_date"]))
N_DAYS = int(SIM["days"])

# Behavioural profiles (hidden). Probabilities are for one day.
#   p_early: top up the day before credit runs out (without a reminder)
#   p_due:   top up on the last day of credit
#   p_dark:  top up on a day when the light is already off
#   afford:  mean number of days of credit the customer can afford when they try to pay
PROFILES = {
    "reliable": dict(share=0.55, p_early=0.20, p_due=0.80, p_dark=0.60, afford=14.0),
    "irregular": dict(share=0.28, p_early=0.08, p_due=0.50, p_dark=0.35, afford=6.0),
    "struggling": dict(share=0.17, p_early=0.03, p_due=0.30, p_dark=0.20, afford=3.0),
}
PRODUCTS = {  # product_id: (name, daily rate, upgrade target)
    "P1": ("Lantern Pro", 25, "P2"),
    "P2": ("Home 40", 55, "P3"),
    "P3": ("Home 120 + Radio", 85, "P4"),
    "P4": ("Home 400 + TV", 150, None),
}
REGIONS = ["Nairobi", "Rift Valley", "Western", "Coast", "Central", "Eastern"]
FEE_FIXED, FEE_PCT = 20.0, 0.01  # mobile-money fee paid by the company per transaction

# Effect sizes on the logit scale
SMS_SAME_DAY = 0.5       # expiry-day SMS, control
SMS_DAY_BEFORE = 1.3     # EXP-01 treatment: SMS the day before
PUSH_DAY_BEFORE = 0.5    # EXP-01 treatment: in-app push the day before
RESIDUAL_DUE_DAY = 0.3   # EXP-01 treatment: reminder still remembered on the expiry day
OPT_OUT_PER_SMS = 0.0015
APP_CHURN_MEAN_DAYS = 100.0  # average time before a customer stops using the app
NEW_USER_CURIOSITY = 1.5     # extra app-open propensity (logit) in the first weeks, fading with tenure
SMALL_TOPUP_HABIT = {"reliable": 0.04, "irregular": 0.15, "struggling": 0.25}  # EXP-02 behaviour change
# EXP-02 treatment rule. Defaults are the tested version (1-day minimum for everyone). Downstream projects can
# replay other rules: min_lit / min_dark = smallest top-up while the light is on / off; habit_scale scales the
# small-top-up habit; wait_for_dark = share of habit-prone customers who skip a lit top-up to wait for a cheaper
# dark one (only matters when min_dark < min_lit).
DEFAULT_TOPUP_POLICY = {"min_lit": 1, "min_dark": 1, "habit_scale": 1.0, "wait_for_dark": 0.0}
BANNER_LIFT_START, BANNER_DECAY_DAYS, BANNER_LIFT_FLOOR = 0.045, 4.0, 0.005  # EXP-03 novelty effect
BASE_UPGRADE_PER_SESSION = 0.0020
SRM_DROP_RATE = 0.35     # EXP-03 bug: share of treated old-app users whose assignment is never logged

EXPERIMENTS = {e["id"]: e for e in CONFIG["experiments"]}


def day_index(d) -> int:
    return (date.fromisoformat(str(d)) - START).days


WINDOWS = {k: (day_index(e["start"]), day_index(e["end"])) for k, e in EXPERIMENTS.items()}


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def logit(p):
    return np.log(p / (1 - p))


def hash_unit(key: str) -> float:
    """Deterministic pseudo-random number in [0, 1) from a string, as an assignment service would use."""
    return int(hashlib.md5(key.encode()).hexdigest()[:8], 16) / 16**8


# --------------------------------------------------------------------------------------------
# Customers
# --------------------------------------------------------------------------------------------
def build_users(seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n_old, n_new = int(SIM["existing_customers"]), int(SIM["new_signups"])
    n = n_old + n_new
    names = list(PROFILES)
    profile = rng.choice(names, size=n, p=[PROFILES[p]["share"] for p in names])
    signup_day = np.concatenate([
        -rng.integers(30, 560, n_old),            # signed up before the simulation window
        np.sort(rng.integers(0, 151, n_new)),     # new customers during the window
    ])
    product = rng.choice(list(PRODUCTS), size=n, p=[0.30, 0.35, 0.25, 0.10])
    app_version = np.where(rng.random(n) < 0.25, "v1", "v2")
    users = pd.DataFrame({
        "user_id": [f"U{i:06d}" for i in range(1, n + 1)],
        "signup_day": signup_day,
        "region": rng.choice(REGIONS, size=n),
        "product_id": product,
        "app_version": app_version,
        "sms_opt_in": rng.random(n) < 0.85,
        "profile": profile,
        "skill": rng.normal(0, 1.0, n),        # persistent personal propensity to pay on time
        "engagement": rng.normal(0, 1.0, n),   # persistent propensity to open the app
    })
    users["signup_date"] = [START + timedelta(days=int(d)) for d in users["signup_day"]]
    return users


# --------------------------------------------------------------------------------------------
# One simulated world
# --------------------------------------------------------------------------------------------
@dataclass
class World:
    """mode per experiment: 'random' (real A/B test), 'control' or 'treatment' (everyone)."""
    modes: dict
    log_events: bool = False
    topups: list = field(default_factory=list)
    events: list = field(default_factory=list)
    notifications: list = field(default_factory=list)
    opt_outs: list = field(default_factory=list)
    upgrades: list = field(default_factory=list)
    assignments: dict = field(default_factory=dict)   # exp_id -> (population idx, treated bool array)
    topup_policy: dict | None = None                  # EXP-02 treatment rule, see DEFAULT_TOPUP_POLICY
    dark: np.ndarray | None = None                    # day x user, light off at end of day


def run_world(users: pd.DataFrame, world: World, seed: int) -> World:
    n = len(users)
    prof = users["profile"].to_numpy()
    skill = users["skill"].to_numpy()
    p = {k: np.array([PROFILES[x][k] for x in prof]) for k in ("p_early", "p_due", "p_dark", "afford")}
    lg_early = logit(p["p_early"]) + skill
    lg_due = logit(p["p_due"]) + skill
    lg_dark = logit(p["p_dark"]) + skill
    afford_lam = p["afford"] * np.exp(0.25 * skill)
    pol = {**DEFAULT_TOPUP_POLICY, **(world.topup_policy or {})}
    p_small = np.array([SMALL_TOPUP_HABIT[x] for x in prof]) * pol["habit_scale"]
    v1 = users["app_version"].to_numpy() == "v1"
    open_lg = logit(0.06) + 0.8 * users["engagement"].to_numpy() - 0.5 * v1
    p_app_channel = np.where(v1, 0.45, 0.75)
    signup_day = users["signup_day"].to_numpy()

    product = users["product_id"].to_numpy().copy()
    rate_of = {k: v[1] for k, v in PRODUCTS.items()}
    daily_rate = np.array([rate_of[x] for x in product], dtype=float)
    upgradeable = np.array([PRODUCTS[x][2] is not None for x in product])
    opted_in = users["sms_opt_in"].to_numpy().copy()
    upgraded = np.zeros(n, bool)

    # opening credit: existing customers hold 0-10 days, new customers get 7 days with their deposit
    rng0 = np.random.default_rng([seed, 999])
    credit_end = np.where(signup_day < 0, rng0.integers(-3, 11, n) - 1, -10_000)
    # app engagement fades: new customers are curious for the first weeks, and each customer eventually
    # drifts away from the app (to USSD) after an exponentially distributed time
    app_churn_day = signup_day + rng0.exponential(APP_CHURN_MEAN_DAYS, n)
    world.opening_credit_end = credit_end.copy()
    world.dark = np.zeros((N_DAYS, n), bool)
    treated = {k: np.zeros(n, bool) for k in EXPERIMENTS}
    session_seq = 0

    for d in range(N_DAYS):
        rng = np.random.default_rng([seed, d])          # common random numbers across worlds
        U = rng.random((14, n))
        afford = rng.poisson(afford_lam)

        new = signup_day == d
        credit_end[new] = d + 6
        active = signup_day <= d

        # experiment assignment on the start day
        for k, (s, _) in WINDOWS.items():
            if d != s:
                continue
            if k == "EXP-01":
                pop = active & opted_in
            elif k == "EXP-02":
                pop = active.copy()
            else:
                recent_dark = world.dark[max(0, d - 28):d].any(axis=0)
                pop = active & ~recent_dark & upgradeable & ~upgraded
            idx = np.flatnonzero(pop)
            mode = world.modes[k]
            if mode == "random":
                t = np.array([hash_unit(f"{k}:{users.user_id.iat[i]}") < 0.5 for i in idx])
            else:
                t = np.full(len(idx), mode == "treatment")
            treated[k][idx] = t
            world.assignments[k] = (idx, t)

        on = {k: (WINDOWS[k][0] <= d <= WINDOWS[k][1]) for k in EXPERIMENTS}
        t1 = treated["EXP-01"] & on["EXP-01"]
        t2 = treated["EXP-02"] & on["EXP-02"]
        t3 = treated["EXP-03"] & on["EXP-03"]

        days_left = credit_end - d
        lit = active & (days_left >= 0)
        dark_now = active & (days_left < 0)
        tomorrow = lit & (days_left == 1)
        today = lit & (days_left == 0)

        # reminders
        sms_ok = active & opted_in
        sms_before = tomorrow & sms_ok & t1
        push_before = tomorrow & t1
        sms_today = today & sms_ok & ~t1

        lg = np.full(n, -np.inf)
        far = lit & (days_left >= 2)
        lg[far] = lg_early[far] - 1.5
        lg[tomorrow] = lg_early[tomorrow] + SMS_DAY_BEFORE * sms_before[tomorrow] + PUSH_DAY_BEFORE * push_before[tomorrow]
        lg[today] = lg_due[today] + SMS_SAME_DAY * sms_today[today] + RESIDUAL_DUE_DAY * t1[today]
        lg[dark_now] = lg_dark[dark_now]
        attempt = active & (U[0] < sigmoid(lg))

        min_days = np.where(t2, np.where(dark_now, pol["min_dark"], pol["min_lit"]), 3)
        if pol["wait_for_dark"] > 0 and pol["min_dark"] < pol["min_lit"]:
            # some habit-prone customers skip a lit top-up and let the light go off to buy a smaller one
            u_wait = np.random.default_rng([seed, d, 101]).random(n)
            attempt &= ~(t2 & lit & (u_wait < p_small * pol["wait_for_dark"]))
        success = attempt & (afford >= min_days)
        tenure = d - signup_day
        app_churned = d >= app_churn_day
        via_app = attempt & (U[1] < np.where(app_churned, 0.10, p_app_channel))

        if success.any():
            i = np.flatnonzero(success)
            days = np.minimum(afford[i], 30)
            # EXP-02 treatment: once 1-day top-ups exist, some customers switch to paying in small amounts
            habit = t2[i] & (U[12][i] < p_small[i]) & (min_days[i] < 3)
            days = np.where(habit, np.minimum(days, np.maximum(min_days[i], 1 + (U[13][i] < 0.4))), days)
            before = credit_end[i].copy()
            after = np.maximum(before, d - 1) + days
            amount = days * daily_rate[i]
            fee = FEE_FIXED + FEE_PCT * amount
            credit_end[i] = after
            world.topups.append((i, np.full(len(i), d), via_app[i], days, amount, fee, before, after, U[2][i]))

        # opt-outs from SMS received today
        sms_any = sms_before | sms_today
        out = sms_any & (U[3] < OPT_OUT_PER_SMS)
        opted_in &= ~out
        j = np.flatnonzero(out)
        if len(j):
            world.opt_outs.append((j, np.full(len(j), d), U[5][j]))
        if world.log_events:
            for mask, chan, tpl in ((sms_before, "sms", "expiry_tomorrow"), (push_before, "push", "expiry_tomorrow"),
                                    (sms_today, "sms", "expiry_today")):
                j = np.flatnonzero(mask)
                if len(j):
                    world.notifications.append((j, np.full(len(j), d), chan, tpl, U[4][j]))

        # app sessions
        curiosity = NEW_USER_CURIOSITY * np.exp(-np.clip(tenure, 0, None) / 10.0)
        open_lg_today = open_lg + curiosity - 2.5 * app_churned + 1.0 * tomorrow + 1.0 * today + 1.3 * dark_now
        open_today = active & (U[6] < sigmoid(open_lg_today))
        session = open_today | via_app | new  # every new customer opens the app on signup day
        banner = session & t3 & ~upgraded
        days_in = d - WINDOWS["EXP-03"][0]
        banner_p = BANNER_LIFT_START * np.exp(-max(days_in, 0) / BANNER_DECAY_DAYS) + BANNER_LIFT_FLOOR
        good_standing = lit & upgradeable & ~upgraded
        p_up = BASE_UPGRADE_PER_SESSION + banner * banner_p
        upgrade = session & good_standing & (U[7] < p_up)
        if upgrade.any():
            j = np.flatnonzero(upgrade)
            frm = product[j].copy()
            product[j] = [PRODUCTS[x][2] for x in frm]
            daily_rate[j] = [rate_of[x] for x in product[j]]
            upgradeable[j] = [PRODUCTS[x][2] is not None for x in product[j]]
            upgraded[j] = True
            world.upgrades.append((j, np.full(len(j), d), frm, product[j].copy(), U[8][j]))

        if world.log_events:
            j = np.flatnonzero(session)
            sid = np.arange(session_seq, session_seq + len(j))
            session_seq += len(j)
            world.events.append(dict(
                u=j, d=d, sid=sid, start=U[9][j], view=U[10][j] < 0.85, topup=via_app[j],
                ok=success[j], banner=banner[j], upgrade=upgrade[j],
            ))

        world.dark[d] = active & (credit_end < d)
    world.treated = treated
    return world


# --------------------------------------------------------------------------------------------
# Metrics (same definitions the analysis layer uses)
# --------------------------------------------------------------------------------------------
def topups_frame(world: World) -> pd.DataFrame:
    cols = ["u", "day", "via_app", "days", "amount", "fee", "before", "after", "r"]
    if not world.topups:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame({c: np.concatenate([t[k] for t in world.topups]) for k, c in enumerate(cols)})


def window_metrics(world: World, exp_id: str, idx: np.ndarray) -> dict:
    s, e = WINDOWS[exp_id]
    tp = topups_frame(world)
    tp = tp[(tp.day >= s) & (tp.day <= e) & tp.u.isin(idx)]
    on_time = (tp.before >= tp.day).sum()
    n = len(idx)
    upg = set()
    for j, dd, *_ in world.upgrades:
        m = (dd >= s) & (dd <= e)
        upg.update(j[m].tolist())
    outs = set()
    for j, dd, _ in world.opt_outs:
        m = (dd >= s) & (dd <= e)
        outs.update(j[m].tolist())
    return {
        "on_time_topup_rate": float(on_time / max(len(tp), 1)),
        "dark_days_per_user": float(world.dark[s:e + 1][:, idx].sum() / n),
        "topups_per_user": float(len(tp) / n),
        "revenue_per_user": float(tp.amount.sum() / n),
        "fees_per_revenue": float(tp.fee.sum() / max(tp.amount.sum(), 1)),
        "upgrade_rate": float(len(upg & set(idx.tolist())) / n),
        "sms_opt_out_rate": float(len(outs & set(idx.tolist())) / n),
    }


# --------------------------------------------------------------------------------------------
# Writing the raw data
# --------------------------------------------------------------------------------------------
def ts(day: np.ndarray, frac: np.ndarray, base_hour: float = 6.0, span_hours: float = 16.0) -> pd.Series:
    secs = (np.asarray(day) * 86400 + (base_hour * 3600 + np.asarray(frac) * span_hours * 3600)).astype("int64")
    return pd.Series(pd.Timestamp(START) + pd.to_timedelta(secs, unit="s"))


def write_raw(users: pd.DataFrame, world: World, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    uid = users["user_id"].to_numpy()
    counts = {}

    def save(name, df):
        df.to_parquet(out / f"{name}.parquet", index=False)
        counts[name] = len(df)

    save("users", users[["user_id", "signup_date", "region", "product_id", "app_version", "sms_opt_in"]]
         .rename(columns={"product_id": "product_id_at_signup", "sms_opt_in": "sms_opt_in_at_signup"}))

    oc = world.opening_credit_end
    m = users["signup_day"].to_numpy() < 0
    save("credit_opening_balances", pd.DataFrame({
        "user_id": uid[m], "as_of_date": START - timedelta(days=1),
        "credit_end_date": [START + timedelta(days=int(x)) for x in oc[m]],
    }))

    tp = topups_frame(world).sort_values(["day", "r"]).reset_index(drop=True)
    save("topups", pd.DataFrame({
        "topup_id": [f"T{i:08d}" for i in range(1, len(tp) + 1)],
        "user_id": uid[tp.u.to_numpy()],
        "topup_ts": ts(tp.day, tp.r),
        "channel": np.where(tp.via_app, "app", "ussd"),
        "days_bought": tp.days.astype(int),
        "amount": tp.amount.round(2),
        "fee": tp.fee.round(2),
        "credit_end_before": [START + timedelta(days=int(x)) if x > -1000 else None for x in tp.before],
        "credit_end_after": [START + timedelta(days=int(x)) for x in tp.after],
    }))

    rows = [(j, dd, c, t, r) for j, dd, c, t, r in world.notifications]
    nt = pd.DataFrame({
        "user_id": np.concatenate([uid[r[0]] for r in rows]),
        "sent_ts": pd.concat([ts(r[1], r[4], 8.0, 1.0) for r in rows], ignore_index=True),
        "channel": np.concatenate([np.full(len(r[0]), r[2]) for r in rows]),
        "template": np.concatenate([np.full(len(r[0]), r[3]) for r in rows]),
    }).sort_values("sent_ts").reset_index(drop=True)
    nt.insert(0, "notification_id", [f"N{i:08d}" for i in range(1, len(nt) + 1)])
    save("notifications", nt)

    save("sms_opt_outs", pd.DataFrame({
        "user_id": np.concatenate([uid[j] for j, _, _ in world.opt_outs]),
        "opted_out_ts": pd.concat([ts(dd, r, 9.0, 12.0) for _, dd, r in world.opt_outs], ignore_index=True),
    }))

    save("upgrades", pd.DataFrame({
        "user_id": np.concatenate([uid[j] for j, *_ in world.upgrades]),
        "upgrade_ts": pd.concat([ts(dd, r) for _, dd, _, _, r in world.upgrades], ignore_index=True),
        "from_product_id": np.concatenate([f for _, _, f, _, _ in world.upgrades]),
        "to_product_id": np.concatenate([t for _, _, _, t, _ in world.upgrades]),
    }))

    # app events: one session = app_open, then optional view_balance / banner / top-up / upgrade
    parts = []
    av = users["app_version"].to_numpy()
    for ev in world.events:
        u, sid = ev["u"], ev["sid"]
        t0 = ts(np.full(len(u), ev["d"]), ev["start"]).to_numpy()
        sec = np.timedelta64(1, "s")

        steps = [
            (np.ones(len(u), bool), "app_open", 0),
            (ev["view"], "view_balance", 8),
            (ev["banner"], "upgrade_banner_view", 12),
            (ev["topup"], "start_topup", 20),
            (ev["topup"] & ev["ok"], "topup_success", 75),
            (ev["topup"] & ~ev["ok"], "topup_failed", 75),
            (ev["upgrade"], "upgrade_started", 120),
        ]
        for mask, name, offset_s in steps:
            if mask.any():
                parts.append(pd.DataFrame({"session_id": sid[mask], "user_id": uid[u[mask]],
                                           "event_ts": t0[mask] + offset_s * sec, "event_name": name,
                                           "app_version": av[u[mask]]}))
    events = pd.concat(parts, ignore_index=True).sort_values(["event_ts", "session_id"]).reset_index(drop=True)
    events["session_id"] = "S" + events["session_id"].astype(str).str.zfill(8)
    events.insert(0, "event_id", "E" + pd.Series(np.arange(1, len(events) + 1)).astype(str).str.zfill(9))
    save("app_events", events)

    # experiment assignments, including the EXP-03 logging bug
    rows = []
    v1 = av == "v1"
    for k, (idx, t) in world.assignments.items():
        keep = np.ones(len(idx), bool)
        if k == "EXP-03":
            lost = np.array([hash_unit(f"log:{uid[i]}") < SRM_DROP_RATE for i in idx])
            keep = ~(t & v1[idx] & lost)
        rows.append(pd.DataFrame({
            "experiment_id": k, "user_id": uid[idx[keep]],
            "variant": np.where(t[keep], "treatment", "control"),
            "assigned_ts": pd.Timestamp(START + timedelta(days=WINDOWS[k][0])),
        }))
    save("experiment_assignments", pd.concat(rows, ignore_index=True))
    return counts


# --------------------------------------------------------------------------------------------
def main() -> None:
    seed = int(SIM["seed"])
    users = build_users(seed)
    base = {k: "control" for k in EXPERIMENTS}

    observed = run_world(users, World(modes={k: "random" for k in EXPERIMENTS}, log_events=True), seed)
    control = run_world(users, World(modes=dict(base)), seed)

    truth = {"note": "True effects from replaying the simulation with everyone in control vs treatment "
                     "(common random numbers). Hidden from the analysis layer; used only for grading.",
             "experiments": {}}
    for k in EXPERIMENTS:
        treat = run_world(users, World(modes={**base, k: "treatment"}), seed)
        idx = control.assignments[k][0]
        mc, mt = window_metrics(control, k, idx), window_metrics(treat, k, idx)
        obs_idx, obs_t = observed.assignments[k]
        truth["experiments"][k] = {
            "population": int(len(idx)),
            "control_world": mc,
            "treatment_world": mt,
            "true_effect": {m: mt[m] - mc[m] for m in mc},
            "observed_arms": {
                "control": window_metrics(observed, k, obs_idx[~obs_t]),
                "treatment": window_metrics(observed, k, obs_idx[obs_t]),
            },
        }

    counts = write_raw(users, observed, ROOT / "data" / "raw")
    truth_dir = ROOT / "data" / "truth"
    truth_dir.mkdir(parents=True, exist_ok=True)
    users[["user_id", "profile", "skill", "engagement"]].to_parquet(truth_dir / "user_profiles.parquet", index=False)
    (truth_dir / "true_effects.json").write_text(json.dumps(truth, indent=2))

    print("rows written:", json.dumps(counts))
    hdr = f"{'experiment':<8} {'metric':<20} {'control':>10} {'treatment':>10} {'true effect':>12}"
    print(hdr)
    for k, e in truth["experiments"].items():
        exp = EXPERIMENTS[k]
        for m in [exp["primary"]["metric"], *exp["secondary"], *[g["metric"] for g in exp["guardrails"]]]:
            print(f"{k:<8} {m:<20} {e['control_world'][m]:>10.4f} {e['treatment_world'][m]:>10.4f} "
                  f"{e['true_effect'][m]:>+12.4f}")
    a3 = pd.read_parquet(ROOT / "data" / "raw" / "experiment_assignments.parquet")
    print("assignment counts:\n", a3.groupby(["experiment_id", "variant"]).size().unstack())


if __name__ == "__main__":
    t0 = datetime.now()
    main()
    print(f"done in {(datetime.now() - t0).total_seconds():.1f}s")
