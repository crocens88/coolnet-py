from __future__ import annotations

from dataclasses import replace

import pytest

from coolnet.catalog.factory_data import MAT_CU_DHP, MAT_PPR
from coolnet.catalog.repository import CatalogRepository
from coolnet.ui.quick_pipe_calc import (
    POPULAR_REFRIGERANTS,
    GuiCalculationInput,
    build_demo_presets,
    calculate_from_form,
    compare_material_pipes,
    verify_roundtrip_forward_backward,
)


@pytest.fixture(scope="module")
def quick_pipe_env() -> tuple[CatalogRepository, dict[str, GuiCalculationInput]]:
    repo = CatalogRepository()
    return repo, build_demo_presets(repo)


def test_demo_presets_validity_and_phase2_fluid_block(
    quick_pipe_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = quick_pipe_env
    assert len(presets) == 5
    assert "Tłoczenie R410A (wysokie ciśn.)" in presets

    for name, form in presets.items():
        out = calculate_from_form(form, repo)
        assert out.ok is True, f"Preset {name!r} failed: {out.headline} — {out.report_text}"
        assert out.report_text.strip() != ""
        assert out.pipe_volume_l is not None and out.pipe_volume_l > 0.0
        assert out.fluid_charge_kg is not None and out.fluid_charge_kg > 0.0

    assert len(POPULAR_REFRIGERANTS) == 12
    assert "R744" not in POPULAR_REFRIGERANTS
    assert "R717" not in POPULAR_REFRIGERANTS

    base_ref = presets["Ssanie R448A (zeotrop)"]
    for blocked in ("R744", "CO2", "R717", "NH3"):
        out = calculate_from_form(replace(base_ref, fluid_name=blocked), repo)
        assert out.ok is False
        assert out.status_level == "error"
        assert "Fazie 2" in out.report_text

    blocked_rows = compare_material_pipes(replace(base_ref, fluid_name="R744"), MAT_CU_DHP, repo)
    assert len(blocked_rows) > 0
    assert all(not r.ok for r in blocked_rows)


def test_water_and_mpg_power_mode_and_glycol_conversion(
    quick_pipe_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = quick_pipe_env

    water_out = calculate_from_form(presets["Woda lodowa (50 kW, ΔT=5 K)"], repo)
    assert water_out.ok is True
    assert water_out.resolved_mass_flow_kg_s is not None
    assert water_out.resolved_mass_flow_kg_s > 0.0

    mpg_out = calculate_from_form(presets["Glikol MPG 35% obj. (-4°C, 35 kW)"], repo)
    assert mpg_out.ok is True
    assert mpg_out.resolved_mass_flow_kg_s is not None
    assert mpg_out.resolved_mass_flow_kg_s > 0.0
    assert mpg_out.resolved_glycol_mass_fraction is not None
    assert mpg_out.resolved_glycol_mass_fraction > 0.35
    assert mpg_out.freeze_temp_c is not None and mpg_out.freeze_temp_c < -12.0
    assert mpg_out.freeze_margin_k is not None and mpg_out.freeze_margin_k > 0.0


def test_length_scaling_for_water_and_refrigerant(
    quick_pipe_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = quick_pipe_env

    for key in ("Woda lodowa (50 kW, ΔT=5 K)", "Ssanie R448A (zeotrop)"):
        base = replace(presets[key], elevation_change_m=0.0, fittings=())
        out_10 = calculate_from_form(replace(base, length_m=10.0), repo)
        out_50 = calculate_from_form(replace(base, length_m=50.0), repo)
        assert out_10.ok and out_50.ok
        assert out_10.result is not None and out_50.result is not None
        assert out_10.pipe_volume_l is not None and out_50.pipe_volume_l is not None
        assert out_50.result.delta_p_lin_pa > out_10.result.delta_p_lin_pa
        assert out_50.pipe_volume_l == pytest.approx(5.0 * out_10.pipe_volume_l, rel=1e-12)


def test_roundtrip_forward_backward_r448a(
    quick_pipe_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = quick_pipe_env
    ok, msg = verify_roundtrip_forward_backward(presets["Ssanie R448A (zeotrop)"], repo)
    assert ok is True, msg
    assert "Pa" in msg


def test_compare_material_pipes_cu_and_ppr(
    quick_pipe_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = quick_pipe_env

    cu_rows = compare_material_pipes(presets["Ssanie R448A (zeotrop)"], MAT_CU_DHP, repo)
    assert len(cu_rows) == len(repo.list_pipes(material_id=MAT_CU_DHP))
    assert any(r.ok for r in cu_rows)

    ppr_rows = compare_material_pipes(presets["Woda lodowa (50 kW, ΔT=5 K)"], MAT_PPR, repo)
    assert len(ppr_rows) == len(repo.list_pipes(material_id=MAT_PPR))
    assert any(r.ok for r in ppr_rows)
