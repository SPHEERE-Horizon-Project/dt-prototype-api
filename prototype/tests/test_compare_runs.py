"""scripts/compare_runs.py: exact run-folder comparison used by later work packages."""
from __future__ import annotations

import gzip
import json
import shutil

import pandas as pd
import pytest

from scripts.compare_runs import compare_runs, compare_tables, main, read_table, relative_tables


def _write_run(root):
    (root / "Dynamic_RC 5R1C").mkdir(parents=True)
    pd.DataFrame({
        "building_id": ["001", "002"], "month": [1, 2],
        "heating_kWh": [1234.5678901234, 0.0], "cooling_kWh": [float("nan"), 12.0],
        "label": ["a", "b"],
    }).to_csv(root / "energy_annual.csv", index=False)
    pd.DataFrame({"zone_id": ["Z1"], "U_W_m2K": [0.2]}).to_csv(root / "Dynamic_RC 5R1C" / "zones.csv", index=False)
    with gzip.open(root / "interval.csv.gz", "wt", encoding="utf-8", newline="") as stream:
        stream.write("time,power_W\n2023-01-01T00:00,10.5\n2023-01-01T01:00,-3\n")
    (root / "manifest.json").write_text(json.dumps({"path": str(root)}), encoding="utf-8")
    return root


@pytest.fixture()
def run(tmp_path):
    return _write_run(tmp_path / "reference")


def test_run_compared_with_itself_is_identical(run):
    report = compare_runs(run, run)
    assert report["status"] == "identical"
    assert report["tables_compared"] == 3
    assert report["byte_identical_tables"] == 3
    assert report["max_abs_difference"] == 0.0
    assert report["only_in_reference"] == report["only_in_candidate"] == []


def test_copy_is_identical_and_manifests_are_ignored(run, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(run, copy)
    (copy / "manifest.json").write_text("{}", encoding="utf-8")
    report = compare_runs(run, copy)
    assert report["status"] == "identical"
    assert report["max_abs_difference"] == 0.0


def test_injected_numeric_change_is_detected_with_its_size(run, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(run, copy)
    table = read_table(copy / "energy_annual.csv")
    table.loc[0, "heating_kWh"] = "1234.5679901234"
    table.to_csv(copy / "energy_annual.csv", index=False)
    report = compare_runs(run, copy)
    assert report["status"] == "different"
    assert report["differing_tables"] == ["energy_annual.csv"]
    entry = report["files"]["energy_annual.csv"]
    assert not entry["byte_identical"]
    assert entry["columns"]["heating_kWh"] == pytest.approx(1e-4, rel=1e-6)
    assert entry["columns"]["month"] == 0.0
    assert report["max_abs_difference"] == pytest.approx(1e-4, rel=1e-6)
    assert compare_runs(run, copy, tolerance=1e-3)["status"] == "identical"


def test_rewritten_identical_values_agree_without_byte_identity(run, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(run, copy)
    text = (copy / "energy_annual.csv").read_text(encoding="utf-8").replace("12.0", "12")
    (copy / "energy_annual.csv").write_text(text, encoding="utf-8")
    report = compare_runs(run, copy)
    assert report["files"]["energy_annual.csv"]["byte_identical"] is False
    assert report["status"] == "identical"


def test_change_inside_compressed_interval_table_is_detected(run, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(run, copy)
    with gzip.open(copy / "interval.csv.gz", "wt", encoding="utf-8", newline="") as stream:
        stream.write("time,power_W\n2023-01-01T00:00,10.5\n2023-01-01T01:00,-2\n")
    report = compare_runs(run, copy)
    assert report["differing_tables"] == ["interval.csv.gz"]
    assert report["files"]["interval.csv.gz"]["columns"]["power_W"] == 1.0


def test_gzip_write_time_does_not_count_as_a_difference(run, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(run, copy)
    text = gzip.open(run / "interval.csv.gz", "rb").read()
    with open(copy / "interval.csv.gz", "wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=1) as stream:
            stream.write(text)
    assert (copy / "interval.csv.gz").read_bytes() != (run / "interval.csv.gz").read_bytes()
    report = compare_runs(run, copy)
    assert report["files"]["interval.csv.gz"]["byte_identical"] is True
    assert report["status"] == "identical"


def test_inventory_differences_are_listed(run, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(run, copy)
    (copy / "Dynamic_RC 5R1C" / "zones.csv").unlink()
    pd.DataFrame({"x": [1]}).to_csv(copy / "extra.csv", index=False)
    report = compare_runs(run, copy)
    assert report["status"] == "different"
    assert report["only_in_reference"] == ["Dynamic_RC 5R1C/zones.csv"]
    assert report["only_in_candidate"] == ["extra.csv"]
    assert relative_tables(copy) == ["energy_annual.csv", "extra.csv", "interval.csv.gz"]


def test_text_blank_and_schema_differences_are_issues():
    base = pd.DataFrame({"id": ["001", "002"], "v": ["1", ""]})
    assert compare_tables(base, base.assign(id=["001", "1"]))["issues"] == ["id: 1 text cell(s) differ, first at row 1"]
    assert compare_tables(base, base.assign(v=["1", "0"]))["issues"] == ["v: blank cells differ"]
    assert compare_tables(base, base[["v", "id"]])["issues"] == ["column order differs"]
    assert compare_tables(base, base.iloc[:1])["issues"] == ["row count differs: 2 vs 1"]
    assert compare_tables(base, base.assign(v=["1", "inf"]))["issues"] == ["v: blank cells differ"]
    infinite = pd.DataFrame({"v": ["1", "inf"]})
    assert compare_tables(infinite, infinite.assign(v=["1", "-inf"]))["issues"] == ["v: infinite values differ"]


def test_identifier_with_leading_zeros_is_compared_as_text(run, tmp_path):
    copy = tmp_path / "copy"
    shutil.copytree(run, copy)
    table = read_table(copy / "energy_annual.csv")
    table.loc[0, "building_id"] = "1"
    table.to_csv(copy / "energy_annual.csv", index=False)
    report = compare_runs(run, copy)
    entry = report["files"]["energy_annual.csv"]
    assert report["status"] == "different"
    assert entry["issues"] == ["building_id: 1 text cell(s) differ, first at row 0"]
    assert "building_id" not in entry["columns"]


def test_command_writes_report_and_sets_exit_code(run, tmp_path, capsys):
    out = tmp_path / "report.json"
    assert main(["--reference", str(run), "--candidate", str(run), "--output", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "identical"
    with pytest.raises(SystemExit):
        main(["--reference", str(run), "--candidate", str(run), "--output", str(out)])
    copy = tmp_path / "copy"
    shutil.copytree(run, copy)
    (copy / "extra.csv").write_text("a\n1\n", encoding="utf-8")
    assert main(["--reference", str(run), "--candidate", str(copy)]) == 1
    capsys.readouterr()


def test_missing_folder_and_negative_tolerance_are_rejected(run, tmp_path):
    with pytest.raises(FileNotFoundError):
        compare_runs(run, tmp_path / "absent")
    with pytest.raises(ValueError):
        compare_runs(run, run, tolerance=-1.0)
