"""Literal spreadsheet characterisation and export to existing standalone contracts.

No thermal, valuation or MCI equations are implemented here. Optional calculation
delegates to the unchanged standalone modules in a source checkout.
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import math
from pathlib import Path

from .characterisation_schema import HEADER_ROW, PROJECT_FIELDS, SCHEMA_VERSION, SCOPES, TABLES, UNITS
from .contract import AssessmentInputError

ROOT = Path(__file__).resolve().parents[3]


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _text(value, label, *, identifier=False):
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not value.strip():
        raise AssessmentInputError(f"{label}: expected text")
    if identifier and value != value.strip():
        raise AssessmentInputError(f"{label}: use an exact text ID without surrounding whitespace")
    return value.strip()


def _number(value, label, *, minimum=None, positive=False, maximum=None):
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise AssessmentInputError(f"{label}: expected a finite numeric cell")
    value = float(value)
    if (minimum is not None and value < minimum) or (positive and value <= 0) or (maximum is not None and value > maximum):
        raise AssessmentInputError(f"{label}: numeric value outside its documented domain")
    return value


def _flag(value, label):
    if value is None or value == "":
        return None
    if value not in (0, 1, False, True, "0", "1"):
        raise AssessmentInputError(f"{label}: select 0 or 1")
    return value in (1, True, "1")


def read_characterisation_workbook(path):
    """Read only literal input tables; formula caches and documentation are ignored."""
    try:
        import openpyxl
    except ImportError as error:
        raise AssessmentInputError("Excel characterisation needs dt-prototype[asset-inputs]") from error
    book = openpyxl.load_workbook(Path(path), read_only=True, data_only=False, keep_links=False)
    try:
        def literal(cell, label):
            if cell.data_type in {"f", "e"} or (isinstance(cell.value, str) and cell.value.startswith("=")):
                raise AssessmentInputError(f"{label}: input must be a literal value, not a formula/error")
            return cell.value

        required = {"Project", *TABLES}
        if required - set(book.sheetnames):
            raise AssessmentInputError(f"missing input sheet(s): {sorted(required-set(book.sheetnames))}")
        project_sheet = book["Project"]
        if tuple(project_sheet.cell(HEADER_ROW, c).value for c in range(1, 6)) != ("Parameter", "Value", "Unit", "Meaning", "Source"):
            raise AssessmentInputError("Project: headers must match the characterisation template")
        definitions = {item[1]: item for item in PROJECT_FIELDS}
        project, sources = {}, {}
        for row in project_sheet.iter_rows(min_row=HEADER_ROW+1):
            if not any(c.value is not None and c.value != "" for c in row):
                continue
            label = literal(row[0], f"Project!{row[0].coordinate}")
            if label not in definitions:
                raise AssessmentInputError(f"Project: unknown parameter {label!r}")
            key, _, unit, kind, _ = definitions[label]
            if key in project:
                raise AssessmentInputError(f"Project: duplicate parameter {label}")
            if row[2].value != unit:
                raise AssessmentInputError(f"Project {label}: unit must remain {unit!r}")
            raw = literal(row[1], f"Project!{row[1].coordinate}")
            project[key] = (_number(raw, label) if kind in {"number", "fraction"}
                            else _text(raw, label, identifier=key in {"assessment_id", "building_id"}))
            sources[key] = _text(literal(row[4], f"Project!{row[4].coordinate}"), f"Project {label} source")
        if set(project) != {d[0] for d in PROJECT_FIELDS}:
            raise AssessmentInputError("Project: missing parameter row(s); blank values are allowed, deleted definitions are not")
        tables = {}
        for name, columns in TABLES.items():
            sheet = book[name]
            if tuple(sheet.cell(HEADER_ROW, c).value for c in range(1, len(columns)+1)) != tuple(c[1] for c in columns):
                raise AssessmentInputError(f"{name}: headers must match the characterisation template")
            records = []
            for cells in sheet.iter_rows(min_row=HEADER_ROW+1):
                if not any(c.value is not None and c.value != "" for c in cells):
                    continue
                if any(c.value is not None and c.value != "" for c in cells[len(columns):]):
                    raise AssessmentInputError(f"{name} row {cells[0].row}: unexpected extra input column")
                record = {}
                for definition, cell in zip(columns, cells):
                    key, _, _, kind, _ = definition
                    raw = literal(cell, f"{name}!{cell.coordinate}")
                    label = f"{name}!{cell.coordinate} ({key})"
                    record[key] = (_flag(raw, label) if kind == "flag" else _number(raw, label)
                                   if kind in {"number", "fraction"} else _text(raw, label, identifier=key.endswith("_id")))
                record["_row"] = cells[0].row
                records.append(record)
            tables[name] = records
        return {"schema_version": SCHEMA_VERSION, "project": project, "project_sources": sources, "tables": tables}
    finally:
        book.close()


def _attach_quantities(data, path):
    project = data["project"]
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    required = {"assessment_id", "building_id", "asset_id", "category_id", "quantity_unit", "base_quantity", "sizing_factor", "assessed_quantity", "status"}
    if not rows or required - set(rows[0]):
        raise AssessmentInputError("resolved quantities CSV does not have the required contract")
    indexed = {}
    for row in rows:
        key = (row["assessment_id"], row["building_id"], row["asset_id"])
        if key in indexed:
            raise AssessmentInputError(f"duplicate resolved quantity identity {key}")
        indexed[key] = row
    for asset in data["tables"]["Assets"]:
        key = (project["assessment_id"], project["building_id"], asset["asset_id"])
        if not any(asset["include_"+m] for m in ["lcc", "lca", "mci"]):
            continue
        if key not in indexed:
            raise AssessmentInputError(f"resolved quantities: missing exact identity {key}")
        row = indexed[key]
        if row["status"] != "complete" or row["quantity_unit"] != asset["quantity_unit"] or row["category_id"] != asset["category_id"]:
            raise AssessmentInputError(f"resolved quantities: incomplete or mismatched unit/category for {key}")
        if row.get("scope_action"):
            if row["scope_action"] not in SCOPES or (asset["scope_action"] is not None and asset["scope_action"] != row["scope_action"]):
                raise AssessmentInputError(f"resolved quantities: mismatched scope action for {key}")
            asset["scope_action"] = row["scope_action"]
        for field in ["base_quantity", "sizing_factor", "assessed_quantity"]:
            try:
                value = float(row[field])
            except (TypeError, ValueError) as error:
                raise AssessmentInputError(f"invalid resolved quantity {key} {field}") from error
            _number(value, f"{key} {field}", minimum=0, positive=field == "sizing_factor")
            if field == "assessed_quantity":
                expected = float(row["base_quantity"])*float(row["sizing_factor"])
                if not math.isfinite(expected) or abs(value-expected) > 1e-6+1e-9*abs(expected):
                    raise AssessmentInputError(f"resolved quantities: inconsistent assessed quantity for {key}")
                continue
            if asset[field] is not None and abs(asset[field]-value) > 1e-6+1e-9*abs(value):
                raise AssessmentInputError(f"workbook and resolved quantities disagree for {key} {field}")
            asset[field] = value
        if asset["sizing_basis"] is None:
            asset["sizing_basis"] = row.get("sizing_basis") or row.get("quantity_basis")
        if asset["source"] is None:
            asset["source"] = row.get("source")


def prepare_characterisation(data, quantities_path=None):
    """Validate inputs and prepare complete module cases; missing is never zero."""
    import copy
    data = copy.deepcopy(data)
    if quantities_path:
        _attach_quantities(data, quantities_path)
    p, tables = data["project"], data["tables"]
    missing = {name: [] for name in ["Project", "LCC", "LCA", "MCI"]}
    warnings = []

    def need(value, label, module):
        if value is None or value == "":
            missing[module].append(label)
        return value

    for name in ["assessment_id", "building_id", "description", "data_context", "currency", "mci_mode"]:
        need(p[name], name, "Project")
    if p["data_context"] not in {None, "project", "legacy_benchmark"}:
        raise AssessmentInputError("data_context must be project or legacy_benchmark")
    if p["currency"] not in {None, "EUR"}:
        raise AssessmentInputError("the existing standalone LCC contract supports EUR only")
    if p["mci_mode"] not in {None, "materials", "scores"}:
        raise AssessmentInputError("MCI mode must be materials or scores")
    year = p["price_year"]
    if year is not None and (year != int(year) or not 1 <= year <= 9999):
        raise AssessmentInputError("price_year must be an integer from 1 to 9999")
    if p["data_context"] == "legacy_benchmark":
        warnings.append("Legacy benchmark container: module examples are not a matched real-building design; original price year is undeclared.")
    for key in ["study_period_years", "net_floor_area_m2"]:
        _number(p[key], key, positive=True)
    for key in ["market_interest_rate_nominal", "market_inflation_rate", "product_inflation_rate", "electricity_inflation_rate", "maintenance_inflation_rate"]:
        if p[key] is not None and p[key] <= -1:
            raise AssessmentInputError(f"{key} must be greater than -100%")
    for key, _, _, kind, _ in PROJECT_FIELDS:
        if kind in {"number", "fraction"} and key not in {"price_year", "market_interest_rate_nominal", "market_inflation_rate", "product_inflation_rate", "electricity_inflation_rate", "maintenance_inflation_rate"}:
            _number(p[key], key, minimum=0)

    assets = {}
    for asset in tables["Assets"]:
        aid = asset["asset_id"]
        if not aid or aid in assets:
            raise AssessmentInputError(f"Assets: missing or duplicate exact Asset ID {aid!r}")
        if asset["quantity_unit"] not in UNITS:
            raise AssessmentInputError(f"{aid}: use a supported quantity unit without implicit conversion")
        if asset["scope_action"] not in SCOPES | {None}:
            raise AssessmentInputError(f"{aid}: invalid scope action")
        _number(asset["base_quantity"], aid+" base_quantity", minimum=0)
        _number(asset["sizing_factor"], aid+" sizing_factor", positive=True)
        for field in ["include_lcc", "include_lca", "include_mci"]:
            need(asset[field], f"{aid}.{field}", "Project")
        if any(asset["include_"+m] for m in ["lcc", "lca", "mci"]):
            for field in ["asset_name", "category_id", "building_layer", "scope_action"]:
                need(asset[field], f"{aid}.{field}", "Project")
        if asset["base_quantity"] is not None and asset["sizing_factor"] is not None:
            asset["assessed_quantity"] = _number(asset["base_quantity"]*asset["sizing_factor"], aid+" assessed quantity", minimum=0)
        else:
            asset["assessed_quantity"] = None
        assets[aid] = asset
    if not assets:
        missing["Project"].append("at least one declared asset")
    selected = {m: [a for a in assets.values() if a["include_"+m.lower()]] for m in ["LCC", "LCA", "MCI"]}
    if not any(selected.values()):
        missing["Project"].append("at least one selected assessment module/asset")
    for module, rows in selected.items():
        for a in rows:
            for field in ["base_quantity", "sizing_factor", "sizing_basis", "source"]:
                need(a[field], f"{a['asset_id']}.{field}", module)
    for module in ["LCC", "LCA"]:
        if selected[module]:
            for key in ["study_period_years", "net_floor_area_m2"]:
                need(p[key], key, module)
    if selected["LCC"] and p["data_context"] != "legacy_benchmark":
        need(p["price_year"], "price_year", "LCC")

    def owner(row, table):
        aid = row["asset_id"]
        if aid not in assets:
            raise AssessmentInputError(f"{table} row {row['_row']}: unknown Asset ID {aid!r}")
        if row.get("quantity_unit") != assets[aid]["quantity_unit"]:
            raise AssessmentInputError(f"{table} {aid}: factor quantity unit must exactly match Assets")
        return assets[aid]

    lcc = {}
    for row in tables["LCC"]:
        a = owner(row, "LCC"); aid = a["asset_id"]
        if aid in lcc:
            raise AssessmentInputError(f"duplicate LCC asset {aid}")
        for key in ["cost_per_unit", "replacement_cost_fraction", "maintenance_rate_per_year"]:
            _number(row[key], f"LCC {aid}.{key}", minimum=0)
        _number(row["lifetime_years"], f"LCC {aid} lifetime", positive=True)
        if a["include_lcc"]:
            for key in ["cost_per_unit", "lifetime_years", "replacement_cost_fraction", "maintenance_rate_per_year", "source"]:
                need(row[key], f"LCC {aid}.{key}", "LCC")
        lcc[aid] = row
    for a in selected["LCC"]:
        need(lcc.get(a["asset_id"]), "LCC row "+a["asset_id"], "LCC")

    definitions, lca, renovation, lives = {}, {}, {}, {}
    for row in tables["LCA"]:
        aid, indicator = row["asset_id"], row["indicator_id"]
        _number(row["factor_per_unit"], f"LCA {aid} factor")
        if not indicator:
            raise AssessmentInputError("LCA: every literal row needs an Indicator ID")
        if aid != "@renovation":
            a = owner(row, "LCA")
            _number(row["lifetime_years"], f"LCA {aid} lifetime", positive=True)
            expected_basis = "per_installation"
        else:
            if row["quantity_unit"] != "m2":
                raise AssessmentInputError("@renovation LCA quantity unit must be m2")
            expected_basis = "per_m2_once"
        if row["factor_basis"] != expected_basis:
            raise AssessmentInputError(f"LCA {aid}: factor basis must be {expected_basis}")
        key = (aid, indicator)
        if key in lca:
            raise AssessmentInputError(f"duplicate LCA asset/indicator {key}; stages are not summed automatically")
        lca[key] = row
        if aid != "@renovation" and not a["include_lca"]:
            continue
        identity = (row["indicator_name"], row["result_unit"], row["boundary"])
        previous = definitions.get(indicator, (None, None, None))
        if any(old is not None and new is not None and old != new for old,new in zip(previous,identity)):
            raise AssessmentInputError(f"LCA {indicator}: name, result unit and boundary must agree")
        definitions[indicator] = tuple(old if old is not None else new for old,new in zip(previous,identity))
        if aid != "@renovation" and row["lifetime_years"] is not None:
            if aid in lives and lives[aid] != row["lifetime_years"]:
                raise AssessmentInputError(f"LCA {aid}: service life must agree across indicators")
            lives[aid] = row["lifetime_years"]
        if aid == "@renovation":
            renovation[indicator] = row
    if selected["LCA"]:
        if not definitions:
            missing["LCA"].append("at least one declared indicator")
        for indicator in definitions:
            for aid in [a["asset_id"] for a in selected["LCA"]]+["@renovation"]:
                row = lca.get((aid, indicator))
                if row is None:
                    missing["LCA"].append(f"LCA row {aid}/{indicator}");continue
                for key in ["indicator_name", "result_unit", "boundary", "factor_per_unit", "source"]:
                    need(row[key], f"LCA {aid}/{indicator}.{key}", "LCA")
                if aid != "@renovation":need(row["lifetime_years"], f"LCA {aid}.lifetime_years", "LCA")

    materials, scores, seen = {}, {}, set()
    fraction_fields = [c[0] for c in TABLES["MCI_Materials"] if c[3] == "fraction"]
    for row in tables["MCI_Materials"]:
        a = owner(row, "MCI_Materials"); aid = a["asset_id"]
        key = (aid, row["material_id"])
        if row["material_id"] is not None and key in seen:
            raise AssessmentInputError(f"duplicate MCI asset/material {key}")
        seen.add(key)
        for f in fraction_fields:_number(row[f], f"MCI {aid}.{f}", minimum=0, maximum=1)
        for f in ["mass_per_unit_kg", "service_life_years", "industry_average_life_years", "use_intensity", "industry_average_use_intensity"]:
            _number(row[f], f"MCI {aid}.{f}", positive=True)
        for first, second in [("recycled_input_fraction", "reused_input_fraction"), ("collected_for_recycling_fraction", "collected_for_reuse_fraction")]:
            if row[first] is not None and row[second] is not None and row[first]+row[second] > 1+1e-12:
                raise AssessmentInputError(f"MCI {aid}: {first} + {second} must not exceed 100%")
        if (row["recycled_input_fraction"] or 0) > 0 and row["recycled_feedstock_efficiency"] == 0:
            raise AssessmentInputError(f"MCI {aid}: recycled feedstock efficiency must be positive for recycled input")
        materials.setdefault(aid, []).append(row)
    for row in tables["MCI_Scores"]:
        a = owner(row, "MCI_Scores"); aid = a["asset_id"]
        if aid in scores:raise AssessmentInputError(f"duplicate MCI score {aid}")
        _number(row["mass_per_unit_kg"], "MCI mass "+aid, positive=True)
        _number(row["mci"], "MCI score "+aid, minimum=0, maximum=1)
        scores[aid] = row
    for a in selected["MCI"]:
        aid = a["asset_id"]
        if a["assessed_quantity"] == 0:
            warnings.append(f"MCI {aid}: zero assessed quantity is excluded from physical mass weighting")
            continue
        rows = materials.get(aid, []) if p["mci_mode"] == "materials" else [scores[aid]] if aid in scores else []
        if not rows:missing["MCI"].append("MCI data "+aid)
        for row in rows:
            for key in row:
                if key not in {"_row", "asset_id"}:need(row[key], f"MCI {aid}.{key}", "MCI")

    fuel_rows = {}
    for row in tables["Fuel_Factors"]:
        fuel = row["fuel_type"]
        if not fuel or fuel.casefold() in fuel_rows:raise AssessmentInputError("missing or duplicate Fuel type")
        for key in ["lower_heating_value_kwh_per_unit", "primary_energy_factor", "carbon_factor_kgco2_per_kwh"]:
            _number(row[key], fuel+" "+key, minimum=0)
        fuel_rows[fuel.casefold()] = row
    lcc_project = ["market_interest_rate_nominal", "market_inflation_rate", "product_inflation_rate", "electricity_inflation_rate", "maintenance_inflation_rate", "export_price_eur_per_kwh", "import_price_eur_per_kwh", "demolition_cost_fraction", "other_installation_cost_eur_per_m2", "renovation_area_m2", "exported_electricity_kwh", "imported_electricity_kwh", "baseline_electricity_bill_eur", "baseline_fuel_bill_eur"]
    lca_project = ["electricity_primary_energy_factor", "electricity_carbon_kgco2_per_kwh", "baseline_electricity_kwh", "heating_fuel_type", "dhw_fuel_type", "heating_fuel_quantity", "dhw_fuel_quantity"]
    for module, keys in [("LCC", lcc_project), ("LCA", lca_project)]:
        if selected[module]:
            for key in keys:
                need(p[key], key, module)
                need(data["project_sources"][key], key+" source", module)
    if selected["LCA"]:
        for key in ["heating_fuel_type", "dhw_fuel_type"]:
            if p[key] and p[key].casefold() != "electricity-no fuel":
                row = fuel_rows.get(p[key].casefold())
                if row is None:missing["LCA"].append("Fuel_Factors row "+p[key])
                else:
                    for f in row:
                        if f != "_row":need(row[f], p[key]+" "+f, "LCA")
        if p["dhw_fuel_type"] and p["dhw_fuel_type"].casefold() != "electricity-no fuel":
            warnings.append("The unchanged standalone LCA rejects its documented fuel-fired DHW source-formula branch.")

    cases = {}
    def technology(a):
        return dict(code=a["asset_id"], asset_id=a["asset_id"], name=a["asset_name"], category_id=a["category_id"],
                    building_layer=a["building_layer"], scope_action=a["scope_action"], base_size=a["base_quantity"],
                    sizing_factor=a["sizing_factor"], size=a["assessed_quantity"], size_unit=a["quantity_unit"], sizing_basis=a["sizing_basis"])
    base = dict(schema_version="1.0", case_id=f"{p['assessment_id']}/{p['building_id']}",
                assessment_id=p["assessment_id"], building_id=p["building_id"], price_year=p["price_year"], data_context=p["data_context"])
    if selected["LCC"] and not missing["LCC"] and not missing["Project"]:
        techs = []
        for a in selected["LCC"]:
            r = lcc[a["asset_id"]];item = technology(a)
            item.update({k:r[k] for k in ["cost_per_unit", "lifetime_years", "replacement_cost_fraction", "maintenance_rate_per_year"]})
            item.update(cost_unit="EUR/"+a["quantity_unit"], source=r["source"]);techs.append(item)
        assumptions = {k:p[k] for k in lcc_project[:8]}
        assumptions["project_lifetime_years"] = p["study_period_years"]
        cases["LCC"] = dict(**base, assumptions=assumptions,
            renovation=dict(other_installation_cost_eur_per_m2=p["other_installation_cost_eur_per_m2"], area_m2=p["renovation_area_m2"], net_floor_area_m2=p["net_floor_area_m2"]),
            annual_energy={k:p[k] for k in ["exported_electricity_kwh", "imported_electricity_kwh", "baseline_electricity_bill_eur", "baseline_fuel_bill_eur"]}, technologies=techs)
    if selected["LCA"] and not missing["LCA"] and not missing["Project"]:
        defs = [dict(id=i,name=v[0],unit=v[1],factor_unit=v[1]+" per declared quantity unit",boundary=v[2]) for i,v in definitions.items()]
        techs = []
        for a in selected["LCA"]:
            item = technology(a);item["lifetime_years"] = lives[a["asset_id"]]
            item["indicator_factors"] = {i:lca[a["asset_id"],i]["factor_per_unit"] for i in definitions};techs.append(item)
        cases["LCA"] = dict(**base, project=dict(lifetime_years=p["study_period_years"],net_floor_area_m2=p["net_floor_area_m2"]),
            indicator_definitions=defs, technologies=techs, renovation=dict(indicator_factors={i:renovation[i]["factor_per_unit"] for i in definitions}),
            electricity_factors=dict(primary_energy_factor=p["electricity_primary_energy_factor"],carbon_kgco2_per_kwh=p["electricity_carbon_kgco2_per_kwh"]),
            pre_retrofit=dict(heating_fuel_type=p["heating_fuel_type"],dhw_fuel_type=p["dhw_fuel_type"],electricity_kwh=p["baseline_electricity_kwh"],heating_fuel_quantity=p["heating_fuel_quantity"],dhw_fuel_quantity=p["dhw_fuel_quantity"]),
            fuel_factors=[{k:v for k,v in r.items() if k!="_row"} for r in fuel_rows.values()])
    if selected["MCI"] and not missing["MCI"] and not missing["Project"]:
        entries = []
        for a in selected["MCI"]:
            if a["assessed_quantity"] == 0:continue
            aid = a["asset_id"]
            if p["mci_mode"] == "materials":
                for row in materials[aid]:
                    item = {k:v for k,v in row.items() if k not in {"asset_id", "quantity_unit", "mass_per_unit_kg", "_row"}}
                    item.update(component_id=aid,component_name=a["asset_name"],mass_kg=row["mass_per_unit_kg"]*a["assessed_quantity"]);entries.append(item)
            else:
                row = scores[aid]
                entries.append(dict(component_id=aid,component_name=a["asset_name"],building_layer=a["building_layer"],mass_kg=row["mass_per_unit_kg"]*a["assessed_quantity"],mci=row["mci"],source=row["source"]))
        if entries:cases["MCI"] = dict(**base, **{"materials" if p["mci_mode"] == "materials" else "components":entries})
        else:missing["MCI"].append("positive selected physical mass; no building MCI is defined for an empty inventory")
    return dict(inputs=data, cases=cases, missing=missing, warnings=warnings,
                status="incomplete" if any(missing.values()) else "complete",
                selected_assets={m:[a["asset_id"] for a in rows] for m,rows in selected.items()})


def _standalone(module):
    paths = {"LCC":("LCC", "lcc"), "LCA":("LCA", "lca"), "MCI":("Circularity", "circularity")}
    folder, package = paths[module]
    path = ROOT/"standalone"/folder/"src"/package/"model.py"
    if not path.is_file():
        raise AssessmentInputError("--calculate requires the source checkout with standalone calculators; exported JSON remains portable")
    spec = importlib.util.spec_from_file_location("_dt_characterisation_"+package,path)
    loaded = importlib.util.module_from_spec(spec);spec.loader.exec_module(loaded)
    return loaded


def run_characterisation(inputs_path, output, quantities_path=None, *, calculate=False):
    out = Path(output)
    if out.exists():raise FileExistsError(f"Refusing to overwrite {out}")
    prepared = prepare_characterisation(read_characterisation_workbook(inputs_path), quantities_path)
    out.mkdir(parents=True)
    def dump(path, data):
        path.write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    dump(out/"characterisation_inputs.json",prepared["inputs"])
    for name,rows in prepared["inputs"]["tables"].items():
        fields=[c[0] for c in TABLES[name]]+(["assessed_quantity"] if name=="Assets" else [])
        with (out/(name.lower()+".csv")).open("w",newline="",encoding="utf-8") as stream:
            writer=csv.DictWriter(stream,fields,extrasaction="ignore");writer.writeheader();writer.writerows(rows)
    for module,case in prepared["cases"].items():dump(out/(module.lower()+"_case.json"),case)
    manifest = dict(schema_version=SCHEMA_VERSION,status=prepared["status"],missing=prepared["missing"],
                    warnings=prepared["warnings"],selected_assets=prepared["selected_assets"],
                    source_sha256=_sha(inputs_path),quantities_sha256=_sha(quantities_path) if quantities_path else None,
                    exported_cases=sorted(prepared["cases"]),calculation_requested=calculate,calculation_status="not_run",
                    scope="Standalone calculator inputs/results for declared assets. No thermal/plant changes; no automatic Assessment result CSV or whole-life operational join.")
    dump(out/"manifest.json",manifest)
    if calculate and prepared["status"]=="complete":
        try:
            for module,case in prepared["cases"].items():
                backend=_standalone(module)
                if module=="LCC":result=backend.calculate_lcc(case)
                elif module=="LCA":result=backend.calculate_lca(case)
                elif "materials" in case:
                    result=backend.calculate_component_mci(case)
                    for row in result["components"]:
                        row["building_layer"]=next(a["building_layer"] for a in prepared["inputs"]["tables"]["Assets"] if a["asset_id"]==row["component_id"])
                    result["building_result"]=backend.aggregate_building_mci(dict(components=result["components"]))
                else:result=backend.aggregate_building_mci(case)
                dump(out/(module.lower()+"_results.json"),result)
            manifest["calculation_status"]="complete"
        except (ValueError,KeyError,OverflowError) as error:
            manifest.update(status="failed",calculation_status="failed",error=str(error));dump(out/"manifest.json",manifest)
            raise
        dump(out/"manifest.json",manifest)
    return out
