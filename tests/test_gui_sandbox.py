from __future__ import annotations

from dataclasses import replace

import pytest

from coolnet.catalog.factory_data import MAT_CU_DHP, MAT_PPR
from coolnet.catalog.repository import CatalogRepository
from coolnet.gui_sandbox import (
    GuiCalculationInput,
    build_demo_presets,
    calculate_from_form,
    compare_material_pipes,
    verify_roundtrip_forward_backward,
)


# [PERF] Wspoldzielona fixture scope="module" eliminuje pieciokrotna
# inicjalizacje repozytorium katalogowego oraz zestawu presetow demo w tym pliku,
# zachowujac pelna niemutowalnosc i izolacje przypadkow testowych.
@pytest.fixture(scope="module")
def sandbox_env() -> tuple[CatalogRepository, dict[str, GuiCalculationInput]]:
    repo = CatalogRepository()
    return repo, build_demo_presets(repo)


def test_demo_presets_validity_and_safety_block(
    sandbox_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = sandbox_env
    assert len(presets) == 6

    items = list(presets.items())
    for name, form in items[:5]:
        out = calculate_from_form(form, repo)
        assert out.ok is True, f"Preset {name!r} failed: {out.headline} — {out.report_text}"
        assert out.report_text.strip() != ""
        assert out.pipe_volume_l is not None and out.pipe_volume_l > 0.0
        assert out.fluid_charge_kg is not None and out.fluid_charge_kg > 0.0

    alarm_name, alarm_form = items[5]
    alarm_out = calculate_from_form(alarm_form, repo)
    assert "R717" in alarm_name
    assert alarm_out.ok is False
    assert alarm_out.status_level == "error"
    assert "ChemicalIncompatibilityError" in alarm_out.headline


# [PERF] Wykorzystanie wspoldzielonej fixture sandbox_env zamiast ponownego
# budowania repozytorium i presetow w tescie cieczy wtornych.
def test_water_and_mpg_power_mode_and_glycol_conversion(
    sandbox_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = sandbox_env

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


# [PERF] Wykorzystanie wspoldzielonej fixture sandbox_env w tescie skalowania
# dlugosci przewodu bez narzutu setupu katalogowego.
def test_length_scaling_for_water_and_refrigerant(
    sandbox_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = sandbox_env

    for key in ("Woda lodowa (50 kW, ΔT=5 K)", "Ssanie R448A (zeotrop)"):
        base = replace(presets[key], elevation_change_m=0.0, fittings=())
        out_10 = calculate_from_form(replace(base, length_m=10.0), repo)
        out_50 = calculate_from_form(replace(base, length_m=50.0), repo)
        assert out_10.ok and out_50.ok
        assert out_10.result is not None and out_50.result is not None
        assert out_10.pipe_volume_l is not None and out_50.pipe_volume_l is not None
        assert out_50.result.delta_p_lin_pa > out_10.result.delta_p_lin_pa
        assert out_50.pipe_volume_l == pytest.approx(5.0 * out_10.pipe_volume_l, rel=1e-12)


# [PERF] Wspoldzielenie fixture sandbox_env w testach roundtrip oraz porownania
# typoszeregow rur Cu-DHP i PP-R.
def test_roundtrip_forward_backward_r448a(
    sandbox_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = sandbox_env
    ok, msg = verify_roundtrip_forward_backward(presets["Ssanie R448A (zeotrop)"], repo)
    assert ok is True, msg
    assert "Pa" in msg


def test_compare_material_pipes_cu_and_ppr(
    sandbox_env: tuple[CatalogRepository, dict[str, GuiCalculationInput]],
) -> None:
    repo, presets = sandbox_env

    cu_rows = compare_material_pipes(presets["Ssanie R448A (zeotrop)"], MAT_CU_DHP, repo)
    assert len(cu_rows) == len(repo.list_pipes(material_id=MAT_CU_DHP))
    assert any(r.ok for r in cu_rows)

    ppr_rows = compare_material_pipes(presets["Woda lodowa (50 kW, ΔT=5 K)"], MAT_PPR, repo)
    assert len(ppr_rows) == len(repo.list_pipes(material_id=MAT_PPR))
    assert any(r.ok for r in ppr_rows)