"""Results of the ASHRAE 140-2007 BESTEST cases against their recorded values.

``data/bestest/expected_results.csv`` holds the values produced on 15 November 2026
(software version 0.7.0, after the 5R1C heat-capacity correction). The fast checks
establish that the record is complete and consistent with the reference ranges. One
annual case is simulated in every run that selects ``bestest`` (it needs the weather
file). The whole matrix is re-simulated when ``-m bestest_full`` is selected; it detects
any later change of a BESTEST result, in either direction. A recorded
``outside`` is a documented finding, not an accepted target.
"""
import pandas as pd
import pytest

from scripts.bestest import build_cases as bc
from scripts.bestest.run_cases import classify, load_reference, run_case, run_matrix

KEYS = ["case_id", "input_set", "model", "steps_per_hour", "output"]
ORDER = {"within": 0, "single_reference": 0, "borderline": 1, "outside": 2}


def expected() -> pd.DataFrame:
    return pd.read_csv(bc.DATA / "expected_results.csv", dtype={"case_id": str})


def test_expected_results_are_complete():
    frame = expected()
    assert not frame.duplicated(KEYS).any()
    reference = load_reference()
    combinations = {(c, o) for c, o in reference}
    for (input_set, model, steps), group in frame.groupby(["input_set", "model", "steps_per_hour"]):
        assert set(zip(group.case_id, group.output)) == combinations, (input_set, model, steps)
    assert set(frame.input_set) == set(bc.INPUT_SETS) and set(frame.model) == set(bc.MODELS)
    assert set(frame.steps_per_hour) == {1, 4}


def test_expected_statuses_follow_from_values_and_ranges():
    reference = load_reference()
    for row in expected().itertuples(index=False):
        ref = reference[(row.case_id, row.output)]
        assert classify(row.value, ref["minimum"], ref["maximum"], ref["unit"])[0] == row.status
        assert ref["unit"] == row.unit


def test_free_float_and_heating_off_cases_have_no_spurious_loads():
    frame = expected()
    off = frame[frame.case_id.isin(["650", "950"]) & frame.output.isin(["annual_heating", "peak_heating"])]
    assert (off.value == 0.0).all()


def test_recorded_summary_of_the_validation():
    """Guards the statements made in docs/bestest_validation.md (1 step per hour)."""
    frame = expected()
    hourly = frame[frame.steps_per_hour == 1]
    counts = hourly.groupby(["input_set", "model"]).status.value_counts().unstack(fill_value=0)
    assert counts.loc[("S1", "7R2C"), "outside"] == 1 and counts.loc[("S1", "7R2C"), "within"] == 40
    # 0 since the 5R1C heat-capacity correction of 15 Nov 2026 (WP17b, no surface films and both
    # faces of internal slabs; reports/wp17b_5r1c_capacity_20261115); 6 in the 0.6.0 record
    # (data/bestest/expected_results_v0.6.0.csv), all in the high-mass cases.
    assert counts.loc[("S1", "5R1C"), "outside"] == 0
    light = hourly[hourly.case_id.isin(["600", "620", "640", "650"])]
    assert not (light.status == "outside").any()          # low-mass conditioned cases: both networks, both sets


@pytest.mark.bestest
def test_case_600_reproduces_the_record(drycold, tmp_path):
    """One complete annual case through the unchanged Dynamic_RC command (a few seconds)."""
    rows = pd.DataFrame(run_case("600", "S1", "7R2C", 1, drycold, tmp_path / "case"))
    record = expected().set_index(KEYS)
    for row in rows.itertuples(index=False):
        reference = record.loc[(row.case_id, row.input_set, row.model, row.steps_per_hour, row.output)]
        assert row.value == pytest.approx(reference.value, rel=1e-6, abs=1e-6)
        assert row.status == reference.status
    assert abs(rows.value - rows.value_first_pass).max() < 0.01   # initialisation effect, MWh or kW


@pytest.mark.bestest
@pytest.mark.bestest_full
def test_full_matrix_reproduces_the_record(drycold, tmp_path):
    results = run_matrix(drycold, tmp_path / "runs", steps=(1, 4), progress=lambda *a, **k: None)
    merged = results.merge(expected(), on=KEYS, suffixes=("", "_recorded"), validate="one_to_one")
    assert len(merged) == len(expected())
    for row in merged.itertuples(index=False):
        assert row.value == pytest.approx(row.value_recorded, rel=1e-6, abs=1e-6), row[:5]
        assert ORDER[row.status] <= ORDER[row.status_recorded], row[:5]
