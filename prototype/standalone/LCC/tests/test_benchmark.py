import json
import math
from copy import deepcopy
from pathlib import Path
import sys
import unittest
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lcc.model import LCCInputError, calculate_lcc


class BenchmarkTests(unittest.TestCase):
    def test_source_cached_outputs_within_agreed_tolerance(self):
        root = Path(__file__).resolve().parents[1]
        case = json.loads((root / "benchmark_case.json").read_text(encoding="utf-8"))
        result = calculate_lcc(case)
        values = result["intermediates"]
        for cell, reference in case["expected_outputs"].items():
            actual = next(value for key, value in values.items() if key.startswith(cell + "_"))
            self.assertTrue(math.isclose(actual, reference, rel_tol=1e-9, abs_tol=1e-6), cell)

    def test_explicit_sizing_is_exposed_without_changing_benchmark(self):
        root = Path(__file__).resolve().parents[1]
        case = json.loads((root / "benchmark_case.json").read_text(encoding="utf-8"))
        result = calculate_lcc(case)
        heat_pump = next(row for row in result["technology_details"] if row["asset_id"] == "heat_pump_system")
        self.assertEqual(heat_pump["base_size"], 3)
        self.assertEqual(heat_pump["sizing_factor"], 1)
        self.assertEqual(heat_pump["size"], 3)

        invalid = deepcopy(case)
        invalid["technologies"][0]["sizing_factor"] = 1.1
        with self.assertRaises(LCCInputError):
            calculate_lcc(invalid)

    def test_invalid_rates_fail_before_real_discount_division(self):
        root = Path(__file__).resolve().parents[1]
        case = json.loads((root / "benchmark_case.json").read_text(encoding="utf-8"))
        for field in ("market_inflation_rate", "market_interest_rate_nominal", "product_inflation_rate"):
            with self.subTest(field=field):
                invalid = deepcopy(case)
                invalid["assumptions"][field] = -1
                with self.assertRaises(LCCInputError):
                    calculate_lcc(invalid)

    def test_default_demolition_convention_is_the_source_one(self):
        root = Path(__file__).resolve().parents[1]
        case = json.loads((root / "benchmark_case.json").read_text(encoding="utf-8"))
        explicit = deepcopy(case)
        explicit["assumptions"]["demolition_cost_discounting"] = "undiscounted"
        self.assertEqual(calculate_lcc(case)["intermediates"], calculate_lcc(explicit)["intermediates"])
        self.assertEqual(calculate_lcc(case)["demolition_cost_discounting"], "undiscounted")

    def test_en15459_end_of_period_demolition_discounting(self):
        """EN 15459-1:2017 5.3.4.2: disposal cost referred to year 0 from year n."""
        root = Path(__file__).resolve().parents[1]
        case = json.loads((root / "benchmark_case.json").read_text(encoding="utf-8"))
        source = calculate_lcc(case)
        en_case = deepcopy(case)
        en_case["assumptions"]["demolition_cost_discounting"] = "end_of_period"
        en = calculate_lcc(en_case)
        rate = source["intermediates"]["T509_real_discount_rate"]
        factor = (1 + rate) ** -case["assumptions"]["project_lifetime_years"]
        undiscounted = sum(row["demolition_cost_eur"] for row in source["technology_details"])
        for old, new in zip(source["technology_details"], en["technology_details"]):
            self.assertTrue(math.isclose(new["demolition_cost_eur"], old["demolition_cost_eur"] * factor, rel_tol=1e-12, abs_tol=1e-12))
            self.assertEqual(new["demolition_discount_factor"], factor)
        drop = source["intermediates"]["T560_global_cost_eur"] - en["intermediates"]["T560_global_cost_eur"]
        self.assertTrue(math.isclose(drop, undiscounted * (1 - factor), rel_tol=1e-12))
        self.assertTrue(math.isclose(undiscounted, 19027.36056, rel_tol=1e-9))
        self.assertTrue(math.isclose(en["intermediates"]["T560_global_cost_eur"], 717050.002313, rel_tol=1e-11))
        unchanged = ("T540_initial_investment_eur", "T542_annual_maintenance_eur", "T547_net_energy_cost_eur_per_year", "T559_annualized_operation_cost_eur")
        for key in unchanged:
            self.assertEqual(en["intermediates"][key], source["intermediates"][key])

    def test_replacements_when_product_inflation_equals_discount_rate(self):
        """y = ((1+g)/(1+r))^T = 1: the source closed form is 0/0; the sum is N * replacement cost."""
        root = Path(__file__).resolve().parents[1]
        case = json.loads((root / "benchmark_case.json").read_text(encoding="utf-8"))
        a = case["assumptions"]
        a["product_inflation_rate"] = (a["market_interest_rate_nominal"] - a["market_inflation_rate"]) / (1 + a["market_inflation_rate"])
        result = calculate_lcc(case)
        self.assertEqual(result["intermediates"]["T517_product_escalation_discount_factor"], 1.0)
        replaced = [row for row in result["technology_details"] if row["replacement_count"] > 0 and row["replacement_cost_eur"] > 0]
        self.assertTrue(replaced)
        for row in result["technology_details"]:
            self.assertTrue(math.isclose(row["replacement_present_value_eur"], row["replacement_count"] * row["replacement_cost_eur"], rel_tol=1e-15))
        # continuity: a rate 1e-12 away gives the same value to ~1e-10 relative
        near = deepcopy(case)
        near["assumptions"]["product_inflation_rate"] += 1e-12
        for exact, close in zip(result["technology_details"], calculate_lcc(near)["technology_details"]):
            self.assertTrue(math.isclose(exact["replacement_present_value_eur"], close["replacement_present_value_eur"], rel_tol=1e-9, abs_tol=1e-9))

    def test_replacement_factor_equals_explicit_sum(self):
        from lcc.model import _replacement_factor

        for life, count, g, r in [(15, 1, 0.02, 0.0294), (12, 2, 0.0, 0.05), (8, 3, 0.03, 0.01), (10, 4, -0.01, 0.02), (20, 2, 0.0294117647, 0.0294117647)]:
            explicit = sum(((1 + g) / (1 + r)) ** (k * life) for k in range(1, count + 1))
            self.assertTrue(math.isclose(_replacement_factor(life, count, g, r), explicit, rel_tol=1e-12), (life, count, g, r))
        self.assertEqual(_replacement_factor(40, 0, 0.02, 0.02), 0.0)

    def test_unknown_demolition_convention_is_rejected(self):
        root = Path(__file__).resolve().parents[1]
        case = json.loads((root / "benchmark_case.json").read_text(encoding="utf-8"))
        case["assumptions"]["demolition_cost_discounting"] = "discounted"
        with self.assertRaises(LCCInputError):
            calculate_lcc(case)

    def test_renovation_only_cli_exports_empty_detail(self):
        from lcc.cli import main
        root = Path(__file__).resolve().parents[1]
        case = json.loads((root / "benchmark_case.json").read_text(encoding="utf-8"))
        case["technologies"] = []
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / "case.json", Path(directory) / "results"
            source.write_text(json.dumps(case), encoding="utf-8")
            main(["--input", str(source), "--output", str(output)])
            self.assertEqual(json.loads((output / "manifest.json").read_text())["status"], "complete")
            self.assertEqual(len((output / "technology_costs.csv").read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
