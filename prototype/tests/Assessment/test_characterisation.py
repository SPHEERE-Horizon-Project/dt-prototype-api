"""Spreadsheet contracts, dimensional joins and existing-calculator equivalence."""
import copy
import csv
import json
from pathlib import Path

import openpyxl
import pytest

from dt_prototype.Assessment.characterisation import (
    _standalone, prepare_characterisation, read_characterisation_workbook, run_characterisation,
)
from dt_prototype.Assessment.characterisation_cli import main
from dt_prototype.Assessment.contract import AssessmentInputError

ROOT=Path(__file__).resolve().parents[2]
EXAMPLE=ROOT/'data/examples/Asset_characterisation_example.xlsx'
TEMPLATE=ROOT/'data/examples/Asset_characterisation_inputs.xlsx'


@pytest.fixture
def data():
    return read_characterisation_workbook(EXAMPLE)


def test_example_preserves_exact_ids_and_prepares_existing_contracts(data):
    assert data['project']['building_id']=='001'
    prepared=prepare_characterisation(data)
    assert prepared['status']=='complete'
    assert set(prepared['cases'])=={'LCC','LCA','MCI'}
    assert prepared['cases']['LCC']['technologies'][4]['size_unit']=='unit'
    assert prepared['warnings']


def test_example_matches_unmodified_lcc_lca_and_mci_benchmarks(tmp_path):
    out=run_characterisation(EXAMPLE,tmp_path/'calculated',calculate=True)
    for module in ['LCC','LCA']:
        result=json.loads((out/(module.lower()+'_results.json')).read_text())
        original=json.loads((ROOT/'standalone'/module/'benchmark_case.json').read_text(encoding='utf-8'))
        for key,value in original['expected_outputs'].items():
            actual=next(v for k,v in result['intermediates'].items() if k.startswith(key+'_'))
            assert actual==pytest.approx(value,rel=1e-9,abs=1e-6)
    result=json.loads((out/'mci_results.json').read_text())
    assert result['building']['mass_kg']==4000
    assert result['building']['mci']==pytest.approx(0.49675,abs=1e-12)
    assert json.loads((out/'manifest.json').read_text())['calculation_status']=='complete'
    with pytest.raises(FileExistsError):run_characterisation(EXAMPLE,out)


def test_raw_material_mode_preserves_component_benchmark(data):
    data['project']['mci_mode']='materials'
    next(a for a in data['tables']['Assets'] if a['asset_id']=='C03')['include_mci']=False
    prepared=prepare_characterisation(data)
    assert prepared['status']=='complete'
    result=_standalone('MCI').calculate_component_mci(prepared['cases']['MCI'])
    assert result['materials'][0]['mass_kg']==1000
    assert result['materials'][0]['mci']==pytest.approx(0.775,abs=1e-12)


def test_blank_template_exports_missing_inputs_without_calculating(tmp_path):
    out=run_characterisation(TEMPLATE,tmp_path/'template',calculate=True)
    manifest=json.loads((out/'manifest.json').read_text())
    assert manifest['status']=='incomplete'
    assert manifest['calculation_status']=='not_run'
    assert not list(out.glob('*_results.json'))
    values=json.loads((out/'characterisation_inputs.json').read_text())
    assert values['tables']['LCC'][0]['cost_per_unit'] is None
    with pytest.raises(SystemExit) as error:
        main(['--inputs',str(TEMPLATE),'--output',str(tmp_path/'cli')])
    assert error.value.code==2


@pytest.mark.parametrize('sheet,cell,value',[
    ('Project','B7','=1+1'),('LCC','B7','=SUM(1,2)'),('Assets','A7',42),
    ('Project','B8',1),('LCA','A6','wrong heading'),
])
def test_formula_numeric_id_and_header_errors_are_rejected(tmp_path,sheet,cell,value):
    # Mutated disposable test fixtures are never delivered as user workbooks.
    book=openpyxl.load_workbook(EXAMPLE)
    book[sheet][cell]=value
    path=tmp_path/'invalid.xlsx';book.save(path);book.close()
    with pytest.raises(AssessmentInputError):read_characterisation_workbook(path)


@pytest.mark.parametrize('change,pattern',[
    ('duplicate_asset','duplicate'),('duplicate_lcc','duplicate'),('unknown_asset','unknown'),
    ('unit','unit'),('negative_cost','domain'),('nonfinite_factor','finite'),
    ('recovery_sum','100%'),('feedstock_zero','positive'),('invalid_score','domain'),
    ('duplicate_material','duplicate'),('boundary','boundary'),('duplicate_lca','duplicate'),
])
def test_inconsistent_characterisation_is_rejected(data,change,pattern):
    t=data['tables']
    if change=='duplicate_asset':t['Assets'].append(copy.deepcopy(t['Assets'][0]))
    elif change=='duplicate_lcc':t['LCC'].append(copy.deepcopy(t['LCC'][0]))
    elif change=='unknown_asset':t['LCC'][0]['asset_id']='not-a-known-asset'
    elif change=='unit':t['LCC'][0]['quantity_unit']='kW'
    elif change=='negative_cost':t['LCC'][0]['cost_per_unit']=-1
    elif change=='nonfinite_factor':t['LCA'][0]['factor_per_unit']=float('inf')
    elif change=='recovery_sum':t['MCI_Materials'][0].update(recycled_input_fraction=.8,reused_input_fraction=.4)
    elif change=='feedstock_zero':t['MCI_Materials'][0]['recycled_feedstock_efficiency']=0
    elif change=='invalid_score':t['MCI_Scores'][0]['mci']=1.1
    elif change=='duplicate_material':t['MCI_Materials'].append(copy.deepcopy(t['MCI_Materials'][0]))
    elif change=='boundary':t['LCA'][2]['boundary']='Different assessment stages'
    elif change=='duplicate_lca':t['LCA'].append(copy.deepcopy(t['LCA'][0]))
    with pytest.raises(AssessmentInputError,match=pattern):prepare_characterisation(data)


def test_missing_factors_stay_missing_and_zero_is_a_valid_known_value(data):
    data['tables']['LCA'][0]['factor_per_unit']=None
    prepared=prepare_characterisation(data)
    assert prepared['status']=='incomplete' and 'LCA' not in prepared['cases']
    data['tables']['LCA'][0]['factor_per_unit']=0
    assert prepare_characterisation(data)['status']=='complete'


def test_quantity_factor_applies_once_to_costs_and_physical_mass(data):
    data['tables']['Assets'][0].update(base_quantity=100,sizing_factor=1.2)
    next(a for a in data['tables']['Assets'] if a['asset_id']=='C01').update(base_quantity=2,sizing_factor=1.5)
    prepared=prepare_characterisation(data)
    case=prepared['cases']['LCC']
    row=_standalone('LCC').calculate_lcc(case)['technology_details'][0]
    assert row['size']==120
    assert row['initial_cost_eur']==pytest.approx(120*95.25)
    assert prepared['cases']['MCI']['components'][0]['mass_kg']==3000


def quantity_csv(path,data):
    fields=['assessment_id','building_id','asset_id','category_id','quantity_unit','base_quantity','sizing_factor','assessed_quantity','status','scope_action','sizing_basis','source']
    with path.open('w',newline='',encoding='utf-8') as stream:
        writer=csv.DictWriter(stream,fields);writer.writeheader()
        for a in data['tables']['Assets']:
            writer.writerow(dict(assessment_id=data['project']['assessment_id'],building_id=data['project']['building_id'],
                **{k:a[k] for k in ['asset_id','category_id','quantity_unit','base_quantity','sizing_factor','scope_action','sizing_basis','source']},
                assessed_quantity=a['base_quantity']*a['sizing_factor'],status='complete'))


def test_resolved_quantity_join_inherits_blanks_preserves_ids_and_rejects_disagreement(data,tmp_path):
    path=tmp_path/'quantities.csv';quantity_csv(path,data)
    changed=copy.deepcopy(data)
    for a in changed['tables']['Assets']:
        for f in ['base_quantity','sizing_factor','source','scope_action','sizing_basis']:a[f]=None
    prepared=prepare_characterisation(changed,path)
    assert prepared['status']=='complete'
    assert prepared['cases']['LCC']['building_id']=='001'
    assert prepared['cases']['LCC']['technologies'][0]['size']==1027.42
    changed['tables']['Assets'][0]['base_quantity']=2
    with pytest.raises(AssessmentInputError,match='disagree'):prepare_characterisation(changed,path)
    path.write_text(path.read_text().replace(',001,',',1,'))
    with pytest.raises(AssessmentInputError,match='missing exact identity'):prepare_characterisation(data,path)


def test_unselected_assets_and_blank_inactive_characterisation_do_not_block_selected_module(data):
    for a in data['tables']['Assets']:
        a['include_lcc']=a['include_lca']=False
        if not a['include_mci']:a['scope_action']=None
    for row in data['tables']['LCC']:
        row['cost_per_unit']=row['lifetime_years']=row['source']=None
    for row in data['tables']['LCA']:
        row['factor_per_unit']=row['lifetime_years']=row['boundary']=row['source']=None
    prepared=prepare_characterisation(data)
    assert prepared['status']=='complete' and set(prepared['cases'])=={'MCI'}


def test_empty_assessment_and_missing_project_price_year_are_explicit(data):
    data['project']['data_context']='project'
    assert 'price_year' in prepare_characterisation(data)['missing']['LCC']
    for a in data['tables']['Assets']:
        a['include_lcc']=a['include_lca']=a['include_mci']=False
    assert prepare_characterisation(data)['status']=='incomplete'


def test_known_source_formula_limit_is_reported_without_changing_the_calculator(data,tmp_path):
    data['project']['dhw_fuel_type']='methane'
    prepared=prepare_characterisation(data)
    with pytest.raises(ValueError,match='T595'):_standalone('LCA').calculate_lca(prepared['cases']['LCA'])
    assert any('fuel-fired DHW' in w for w in prepared['warnings'])
