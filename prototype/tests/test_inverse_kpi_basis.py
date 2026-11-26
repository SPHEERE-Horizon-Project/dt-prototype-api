"""Amendment A3 (16 Nov 2026): inverse and M&V KPI rows take ``basis`` from the source type of their series.

Same synthetic M&V case as tests/test_mv_kpis.py (5p_monthly fit, a 10 % saving in the
reporting period, a normalisation run), with the series declared simulated or measured.
"""
from __future__ import annotations

import json
import shutil

import pandas as pd
import pytest

from dt_prototype.Inverse_models.data import load_json
from dt_prototype.postprocessing.engine import calculate
from tests.test_mv_kpis import BILLS, _inverse_config, _run, _settings, one

SERIES = "synthetic-building/import"
INVERSE_KPIS = {"E2", "E3", "E4", "E5", "E6", "C4", "EC4", "OR5", "R5"}


def _config(observations, source_type, operation="fit", model_dir=None):
    config = _inverse_config(observations, operation, model_dir)
    config["source"]["series"][SERIES]["source_type"] = source_type
    return config


def _case(folder, fit_type, period_type):
    """Fit run with ``fit_type``; reporting and normalisation runs with ``period_type``."""
    bills = pd.read_csv(BILLS, dtype=str, keep_default_na=False)
    bills[bills.split == "train"].to_csv(folder / "baseline.csv", index=False)
    fit = _run(folder, "fit", _config(folder / "baseline.csv", fit_type))
    reporting = bills[bills.split == "validation"].copy()
    reporting["energy_kWh"] = [repr(float(v) * 0.9) for v in reporting.energy_kWh]
    reporting["split"] = "test"
    reporting.to_csv(folder / "reporting.csv", index=False)
    report = _run(folder, "report", _config(folder / "reporting.csv", period_type, "evaluate", fit))
    normal = bills[bills.split == "validation"].copy()
    normal["energy_kWh"] = ""
    normal["split"] = "predict"
    normal.to_csv(folder / "normal.csv", index=False)
    normalisation = _run(folder, "normal", _config(folder / "normal.csv", period_type, "predict", fit))
    return fit, report, normalisation


def _kpis(folder, fit, report, normalisation):
    _, _, kpis, _, _ = calculate(_settings(folder, fit, report, normalisation))
    rows = kpis[kpis.kpi_id.isin(INVERSE_KPIS)]
    assert set(rows.kpi_id) == INVERSE_KPIS
    return rows


@pytest.mark.parametrize("source_type", ["simulated", "measured"])
def test_every_inverse_row_says_the_source_type_of_its_series(tmp_path, source_type):
    rows = _kpis(tmp_path, *_case(tmp_path, source_type, source_type))
    assert set(rows.basis) == {source_type}


def test_a_simulated_fit_with_a_measured_reporting_period(tmp_path):
    rows = _kpis(tmp_path, *_case(tmp_path, "simulated", "measured"))
    assert one(rows, "E4", "inverse_fit", period="train", resolution="native").basis == "simulated"
    assert one(rows, "E3", "mv").basis == "measured"
    from_fit = rows[rows.source_run_id == "fit"]
    assert {"E4", "E5", "E6"} <= set(from_fit.kpi_id) and set(from_fit.basis) == {"simulated"}
    from_periods = rows[rows.source_run_id.isin(["report", "normal"])]
    assert set(from_periods.kpi_id) == {"E2", "E3", "C4", "EC4", "OR5", "R5"}
    assert set(from_periods.basis) == {"measured"}
    assert len(from_fit) + len(from_periods) == len(rows)


def test_values_do_not_depend_on_the_label(tmp_path):
    simulated = _kpis(tmp_path / "s", *_case(_folder(tmp_path / "s"), "simulated", "simulated"))
    measured = _kpis(tmp_path / "m", *_case(_folder(tmp_path / "m"), "measured", "measured"))
    columns = [c for c in simulated.columns if c != "basis"]
    pd.testing.assert_frame_equal(simulated[columns].reset_index(drop=True), measured[columns].reset_index(drop=True))


def test_a_series_without_source_type_stops_the_calculation(tmp_path):
    fit, _, _ = _case(tmp_path, "simulated", "simulated")
    copy = tmp_path / "fit_copy"
    shutil.copytree(fit, copy)
    manifest = load_json(copy / "manifest.json")
    del manifest["series"][SERIES]["source_type"]
    (copy / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match=r"inverse run fit: series synthetic-building/import needs source_type"):
        calculate(_settings(tmp_path, copy, select=["E4"]))


def _folder(path):
    path.mkdir()
    return path
