import os
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"


@pytest.fixture(scope="session")
def con():
    if not (RAW / "app_events.parquet").exists():
        if os.getenv("REQUIRE_DATA"):  # set in CI: missing data is a failure, not a skip
            pytest.fail("raw data missing: the simulator did not run")
        pytest.skip("raw data not generated; run `make simulate` first")
    c = duckdb.connect()
    for f in RAW.glob("*.parquet"):
        c.execute(f"create view {f.stem} as select * from read_parquet('{f}')")
    return c


WAREHOUSE = ROOT / "data" / "warehouse.duckdb"


@pytest.fixture(scope="session")
def wh():
    if not WAREHOUSE.exists():
        if os.getenv("REQUIRE_DATA"):
            pytest.fail("warehouse missing: dbt did not run")
        pytest.skip("warehouse not built; run `make dbt` first")
    return duckdb.connect(str(WAREHOUSE), read_only=True)
