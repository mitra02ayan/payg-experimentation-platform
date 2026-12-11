"""Export experiment dates from config/experiments.yml to the dbt seed, so dbt and Python share one registry."""
import csv
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
cfg = yaml.safe_load((ROOT / "config" / "experiments.yml").read_text())
out = ROOT / "dbt" / "seeds" / "experiments.csv"
with out.open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["experiment_id", "experiment_name", "start_date", "end_date", "primary_metric"])
    for e in cfg["experiments"]:
        w.writerow([e["id"], e["name"], e["start"], e["end"], e["primary"]["metric"]])
print(f"wrote {out.relative_to(ROOT)}")
