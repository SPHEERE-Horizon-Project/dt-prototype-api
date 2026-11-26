"""WP6: method registry and inverse backend table (no behaviour change)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from dt_prototype.common import solvers
from dt_prototype.common.solvers import (ENGINE_CHOICES, FORWARD_ENGINES, METHODS, PRODUCTS, RC_MODELS, ROLES,
                                         comparison_selections, get_method, main, methods, registry_markdown)

ROOT = Path(__file__).resolve().parents[1]


def test_registry_invariants():
    ids = [m.id for m in METHODS]
    assert len(ids) == len(set(ids))
    assert {m.role for m in METHODS} <= set(ROLES)
    for method in METHODS:
        assert set(method.provides) <= set(PRODUCTS), method.id
        assert method.requires and method.provides
    kpi_streams = {"energy.annual", "energy.monthly", "energy.interval", "service.annual", "energy.manifest",
                   "thermal.dynamic", "inverse.predictions", "inverse.metrics", "inverse.parameters"}
    from dt_prototype.postprocessing.catalogue import STREAMS
    assert kpi_streams <= set(STREAMS) and set(PRODUCTS) - {"thermal.monthly"} <= set(STREAMS)


def test_existing_names_and_order_are_unchanged():
    assert FORWARD_ENGINES == ("Dynamic_RC", "Monthly_SS", "Monthly_SS_simplified", "Monthly_SS_VBDD")
    assert ENGINE_CHOICES == ("all", *FORWARD_ENGINES)
    assert RC_MODELS == ("5R1C", "7R2C")
    assert [(s.engine, s.model) for s in comparison_selections(energy=False)] == [
        ("Dynamic_RC", "5R1C"), ("Dynamic_RC", "7R2C"), ("Monthly_SS", None),
        ("Monthly_SS_simplified", None), ("Monthly_SS_VBDD", None)]
    assert tuple(m.id for m in methods(role="forward")) == FORWARD_ENGINES


def test_roles_runtimes_and_planned_entries():
    assert get_method("Energy_carriers").role == "conversion"
    inverse = methods(role="inverse", status="implemented")
    # The original backends keep their names, order and runtimes; later work packages may add more.
    assert [m.id for m in inverse][:3] == ["5p_monthly", "opendsm_billing", "opendsm_hourly"]
    assert [m.runtime for m in inverse][:3] == ["main", "worker", "worker"]
    planned = {m.id for m in methods(status="planned")}
    assert planned == set()
    # TOWT is superseded: the OpenDSM hourly and daily baselines replace it (20 November 2026).
    towt = get_method("towt")
    assert (towt.status, towt.replaced_by) == ("superseded", ("opendsm_hourly", "opendsm_daily"))
    assert all(get_method(m).status == "implemented" for m in towt.replaced_by)
    cp_daily = get_method("cp_daily")
    assert (cp_daily.status, cp_daily.replaced_by) == ("superseded", ("opendsm_daily",))
    calibration = [get_method(name) for name in ("signature_calibration", "sampled_calibration")]
    assert {(m.status, m.role) for m in calibration} == {("implemented", "hybrid")}
    with pytest.raises(ValueError):
        get_method("magic")


def test_inverse_backends_come_from_the_registry():
    from dt_prototype.Inverse_models.backends import INVERSE_BACKENDS
    from dt_prototype.Inverse_models.data import BACKENDS
    assert {"5p_monthly", "opendsm_billing", "opendsm_hourly"} <= BACKENDS
    assert set(INVERSE_BACKENDS) == BACKENDS
    for backend_id, entry in INVERSE_BACKENDS.items():
        assert entry.runtime == get_method(backend_id).runtime
    assert INVERSE_BACKENDS["5p_monthly"].run is not None


@pytest.mark.parametrize("model, expected", [
    ("5p_monthly", "5p_monthly"),
    ({"backend": "5p_monthly", "options": {"humidity": {"enabled": True}}}, "5p_monthly_humidity"),
    ("opendsm_billing", "opendsm_billing"),
    ("opendsm_hourly", "opendsm_hourly_nonsolar"),
    ({"backend": "opendsm_hourly", "options": {"variant": "solar"}}, "opendsm_hourly_solar"),
])
def test_model_ids_are_unchanged(model, expected):
    from dt_prototype.Inverse_models.workflow import model_settings
    assert model_settings([model])[0]["model_id"] == expected


@pytest.mark.parametrize("model, message", [
    ("towt", "unknown backend towt; towt is superseded, use opendsm_hourly or opendsm_daily"),
    ("cp_daily", "unknown backend cp_daily; cp_daily is superseded, use opendsm_daily"),
    ({"backend": "opendsm_billing", "options": {"variant": "solar"}}, "billing does not use"),
    ({"backend": "opendsm_hourly", "options": {"variant": "x"}}, "hourly variant"),
    ({"backend": "opendsm_hourly", "options": {"seed": 1.5}}, "seed integer"),
    ({"backend": "5p_monthly", "options": {"seed": 1}}, "backend options"),
])
def test_option_checks_and_messages_are_unchanged(model, message):
    from dt_prototype.Inverse_models.workflow import model_settings
    with pytest.raises(ValueError, match=message):
        model_settings([model])


def test_command_and_generated_page(capsys):
    main(["--json"])
    listed = json.loads(capsys.readouterr().out)
    assert [item["id"] for item in listed] == [m.id for m in METHODS]
    main([])
    assert "Energy_carriers" in capsys.readouterr().out
    page = (ROOT / "docs" / "method_registry.md").read_text(encoding="utf-8")
    assert page == registry_markdown(), "regenerate docs/method_registry.md with dt-methods --markdown"
