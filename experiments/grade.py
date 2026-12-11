"""
Grade the analysis against the simulator's ground truth (data/truth/true_effects.json).

This is only possible because the data is simulated: in real life the true effect is never known.
Prints, for every metric, the estimate, its 95% CI, the true effect and whether the CI covers it,
plus how much CUPED narrowed each interval. Writes reports/analysis/grading.json.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRUTH = json.loads((ROOT / "data" / "truth" / "true_effects.json").read_text())["experiments"]
ANALYSIS = ROOT / "reports" / "analysis"


def main() -> None:
    rows = []
    print(f"{'exp':<8}{'metric':<22}{'estimate':>11}{'95% CI':>24}{'truth':>11}{'covered':>9}{'CI narrower':>13}  note")
    for path in sorted(ANALYSIS.glob("EXP-*.json")):
        res = json.loads(path.read_text())
        k = res["experiment_id"]
        for name, r in res["metrics"].items():
            e, raw = r["cuped"], r["raw"]
            truth = TRUTH[k]["true_effect"][name]
            covered = e["ci_low"] <= truth <= e["ci_high"]
            narrower = 1 - (e["ci_high"] - e["ci_low"]) / (raw["ci_high"] - raw["ci_low"])
            note = "SRM: result not trustworthy" if res["srm"]["srm_detected"] else ""
            rows.append({"experiment_id": k, "metric": name, "estimate": e["effect"], "ci_low": e["ci_low"],
                         "ci_high": e["ci_high"], "true_effect": truth, "covered": covered,
                         "cuped_ci_narrower_by": narrower, "srm": res["srm"]["srm_detected"]})
            print(f"{k:<8}{name:<22}{e['effect']:>11.4f}  [{e['ci_low']:>9.4f}, {e['ci_high']:>9.4f}]"
                  f"{truth:>11.4f}{'yes' if covered else 'NO':>9}{narrower:>12.0%}  {note}")
    valid = [r for r in rows if not r["srm"]]
    print(f"\nvalid experiments: {sum(r['covered'] for r in valid)}/{len(valid)} CIs contain the true effect")
    (ANALYSIS / "grading.json").write_text(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
