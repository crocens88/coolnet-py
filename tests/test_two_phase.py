"""Testy jednostkowe i wlasnosciowe dla coolnet.core.two_phase."""

from __future__ import annotations

import functools
import math
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.models import ChemicalIncompatibilityError, PipeSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.hydraulics import PressureChokingError, friction_factor_si
from coolnet.core.thermo import resolve_fluid, saturation_from_pressure_si
from coolnet.core.two_phase import (
    TWO_PHASE_MIN_SEGMENTS,
    TwoPhaseChokingError,
    TwoPhaseError,
    TwoPhaseEvolutionMode,
    TwoPhasePipeInputSI,
    compute_msh_friction_gradient_si,
    compute_void_fraction_si,
    solve_two_phase_pipe_si,
)


def _to_pipe_snapshot(repo: CatalogRepository, pipe_spec: Any) -> PipeSnapshotSI:
    if isinstance(pipe_spec, PipeSnapshotSI):
        return pipe_spec
    pipe_id = str(pipe_spec.pipe_id)
    for method_name in (
        "get_pipe_snapshot",
        "pipe_snapshot",
        "resolve_pipe_snapshot",
        "resolve_pipe",
        "build_pipe_snapshot",
        "snapshot_for_pipe",
    ):
        method = getattr(repo, method_name, None)
        if callable(method):
            snap = method(pipe_id)
            if isinstance(snap, PipeSnapshotSI):
                return snap

    material_id = str(pipe_spec.material_id)
    if hasattr(repo, "get_material"):
        mat: Any = repo.get_material(material_id)
    elif hasattr(repo, "list_materials"):
        mat = next(m for m in repo.list_materials() if m.material_id == material_id)
    else:
        raw_mats = repo.materials
        items = raw_mats.values() if isinstance(raw_mats, dict) else raw_mats
        mat = next(m for m in items if m.material_id == material_id)

    mat_name = str(
        getattr(mat, "name", None)
        or getattr(mat, "material_name", None)
        or getattr(mat, "label", material_id)
    )
    mat_density = float(
        getattr(mat, "density_kg_m3", getattr(mat, "material_density_kg_m3", 8000.0))
    )
    return PipeSnapshotSI(
        pipe_id=pipe_id,
        material_id=material_id,
        material_name=mat_name,
        label=str(pipe_spec.label),
        outer_diameter_m=float(pipe_spec.outer_diameter_m),
        wall_thickness_m=float(pipe_spec.wall_thickness_m),
        inner_diameter_m=float(pipe_spec.inner_diameter_m),
        roughness_m=float(mat.roughness_m),
        material_density_kg_m3=mat_density,
        max_pressure_pa=float(pipe_spec.max_pressure_pa),
        incompatible_fluids=tuple(mat.incompatible_fluids),
    )


@functools.cache
def _find_catalog_pipe(
    material_id: str,
    od_mm: float | None = None,
    wall_mm: float | None = None,
) -> PipeSnapshotSI:
    repo = CatalogRepository()
    if hasattr(repo, "list_pipes"):
        pipes = list(repo.list_pipes(material_id=material_id))
    elif hasattr(repo, "get_pipes"):
        pipes = list(repo.get_pipes(material_id=material_id))
    else:
        pipes = [p for p in repo.pipes if p.material_id == material_id]

    for pipe in pipes:
        od_ok = od_mm is None or math.isclose(pipe.outer_diameter_m * 1e3, od_mm, abs_tol=0.15)
        wall_ok = wall_mm is None or math.isclose(
            pipe.wall_thickness_m * 1e3, wall_mm, abs_tol=0.15
        )
        if od_ok and wall_ok:
            return _to_pipe_snapshot(repo, pipe)
    raise AssertionError(
        f"Nie znaleziono rury w katalogu dla material_id={material_id}, "
        f"od_mm={od_mm}, wall_mm={wall_mm}."
    )


def test_void_fraction_boundaries_and_r134a_slip() -> None:
    sat = saturation_from_pressure_si("R134a", 3.0e5)
    assert sat.surface_tension_n_m is not None

    vf_liq = compute_void_fraction_si(
        quality=0.0,
        mass_flux_kg_m2_s=250.0,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        surface_tension_n_m=sat.surface_tension_n_m,
    )
    assert vf_liq.void_fraction == 0.0
    assert vf_liq.rho_slip_kg_m3 == sat.rho_liq_kg_m3
    assert vf_liq.v_mom_m3_kg == pytest.approx(1.0 / sat.rho_liq_kg_m3)
    assert not vf_liq.used_homogeneous_fallback

    vf_vap = compute_void_fraction_si(
        quality=1.0,
        mass_flux_kg_m2_s=250.0,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        surface_tension_n_m=sat.surface_tension_n_m,
    )
    assert vf_vap.void_fraction == 1.0
    assert vf_vap.rho_slip_kg_m3 == sat.rho_vap_kg_m3
    assert vf_vap.v_mom_m3_kg == pytest.approx(1.0 / sat.rho_vap_kg_m3)
    assert not vf_vap.used_homogeneous_fallback

    x = 0.25
    vf_ra = compute_void_fraction_si(
        quality=x,
        mass_flux_kg_m2_s=250.0,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        surface_tension_n_m=sat.surface_tension_n_m,
    )
    inv_hom = x / sat.rho_vap_kg_m3 + (1.0 - x) / sat.rho_liq_kg_m3
    alpha_hom = (x / sat.rho_vap_kg_m3) / inv_hom
    assert 0.0 < vf_ra.void_fraction < alpha_hom < 1.0
    assert not vf_ra.used_homogeneous_fallback

    vf_no_sigma = compute_void_fraction_si(
        quality=x,
        mass_flux_kg_m2_s=250.0,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        surface_tension_n_m=None,
    )
    assert vf_no_sigma.used_homogeneous_fallback
    assert vf_no_sigma.void_fraction == pytest.approx(alpha_hom)

    vf_zero_g = compute_void_fraction_si(
        quality=x,
        mass_flux_kg_m2_s=0.0,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        surface_tension_n_m=sat.surface_tension_n_m,
    )
    assert vf_zero_g.used_homogeneous_fallback
    assert vf_zero_g.void_fraction == pytest.approx(alpha_hom)


def test_msh_friction_gradient_boundaries_and_intermediate() -> None:
    sat = saturation_from_pressure_si("R134a", 3.0e5)
    assert sat.mu_liq_pa_s is not None and sat.mu_vap_pa_s is not None
    d_w = 0.020
    roughness = 1.5e-6
    g_flux = 300.0
    eps_r = roughness / d_w

    dp_liq = compute_msh_friction_gradient_si(
        quality=0.0,
        mass_flux_kg_m2_s=g_flux,
        inner_diameter_m=d_w,
        roughness_m=roughness,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        mu_liq_pa_s=sat.mu_liq_pa_s,
        mu_vap_pa_s=sat.mu_vap_pa_s,
    )
    re_l = g_flux * d_w / sat.mu_liq_pa_s
    expected_liq = friction_factor_si(re_l, eps_r) * (g_flux**2) / (2.0 * sat.rho_liq_kg_m3 * d_w)
    assert dp_liq == pytest.approx(expected_liq, rel=1e-12)

    dp_vap = compute_msh_friction_gradient_si(
        quality=1.0,
        mass_flux_kg_m2_s=g_flux,
        inner_diameter_m=d_w,
        roughness_m=roughness,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        mu_liq_pa_s=sat.mu_liq_pa_s,
        mu_vap_pa_s=sat.mu_vap_pa_s,
    )
    re_v = g_flux * d_w / sat.mu_vap_pa_s
    expected_vap = friction_factor_si(re_v, eps_r) * (g_flux**2) / (2.0 * sat.rho_vap_kg_m3 * d_w)
    assert dp_vap == pytest.approx(expected_vap, rel=1e-12)

    dp_mid = compute_msh_friction_gradient_si(
        quality=0.3,
        mass_flux_kg_m2_s=g_flux,
        inner_diameter_m=d_w,
        roughness_m=roughness,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        mu_liq_pa_s=sat.mu_liq_pa_s,
        mu_vap_pa_s=sat.mu_vap_pa_s,
    )
    assert dp_mid > dp_liq
    assert (
        compute_msh_friction_gradient_si(
            quality=0.3,
            mass_flux_kg_m2_s=0.0,
            inner_diameter_m=d_w,
            roughness_m=roughness,
            rho_liq_kg_m3=sat.rho_liq_kg_m3,
            rho_vap_kg_m3=sat.rho_vap_kg_m3,
            mu_liq_pa_s=sat.mu_liq_pa_s,
            mu_vap_pa_s=sat.mu_vap_pa_s,
        )
        == 0.0
    )


def test_solve_expansion_line_discretization_and_modes() -> None:
    pipe = _find_catalog_pipe("cu_dhp", od_mm=22.0, wall_mm=1.0)
    res_isenth = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R134a",
            pipe=pipe,
            length_m=15.0,
            mass_flow_kg_s=0.14,
            p_in_pa=3.0e5,
            quality_in=0.25,
            evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
        )
    )
    assert res_isenth.num_segments >= TWO_PHASE_MIN_SEGMENTS
    assert res_isenth.outlet.quality > res_isenth.inlet.quality
    assert res_isenth.delta_p_tot_pa == pytest.approx(
        res_isenth.inlet.p_abs_pa - res_isenth.outlet.p_abs_pa, abs=1.0
    )

    res_const_x = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R134a",
            pipe=pipe,
            length_m=15.0,
            mass_flow_kg_s=0.14,
            p_in_pa=3.0e5,
            quality_in=0.25,
            evolution_mode=TwoPhaseEvolutionMode.CONSTANT_QUALITY,
        )
    )
    assert res_const_x.outlet.quality == pytest.approx(res_const_x.inlet.quality, abs=1e-12)


def test_solve_riser_downcomer_and_zero_flow() -> None:
    pipe = _find_catalog_pipe("cu_dhp", od_mm=22.0, wall_mm=1.0)
    up = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R134a",
            pipe=pipe,
            length_m=6.0,
            mass_flow_kg_s=0.05,
            p_in_pa=3.0e5,
            quality_in=0.2,
            elevation_change_m=6.0,
        )
    )
    down = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R134a",
            pipe=pipe,
            length_m=6.0,
            mass_flow_kg_s=0.05,
            p_in_pa=3.0e5,
            quality_in=0.2,
            elevation_change_m=-6.0,
        )
    )
    assert up.delta_p_stat_pa > 0.0
    assert down.delta_p_stat_pa < 0.0

    static_res = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R134a",
            pipe=pipe,
            length_m=4.0,
            mass_flow_kg_s=0.0,
            p_in_pa=3.0e5,
            quality_in=0.2,
            elevation_change_m=4.0,
        )
    )
    assert static_res.num_segments == 1
    assert static_res.delta_p_lin_pa == 0.0
    assert static_res.delta_p_loc_pa == 0.0
    assert static_res.delta_p_acc_pa == 0.0
    assert static_res.delta_p_stat_pa > 0.0
    assert static_res.delta_p_tot_pa == pytest.approx(static_res.delta_p_stat_pa)


def test_r717_steel_ok_and_copper_incompatible() -> None:
    steel_pipe = _find_catalog_pipe("steel_carbon")
    res = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R717",
            pipe=steel_pipe,
            length_m=5.0,
            mass_flow_kg_s=0.02,
            p_in_pa=4.0e5,
            quality_in=0.15,
        )
    )
    assert res.fluid == "R717"
    assert res.delta_p_tot_pa > 0.0

    cu_pipe = _find_catalog_pipe("cu_dhp", od_mm=22.0, wall_mm=1.0)
    with pytest.raises(ChemicalIncompatibilityError):
        solve_two_phase_pipe_si(
            TwoPhasePipeInputSI(
                fluid_name="R717",
                pipe=cu_pipe,
                length_m=5.0,
                mass_flow_kg_s=0.02,
                p_in_pa=4.0e5,
                quality_in=0.15,
            )
        )


def test_choking_and_input_validation() -> None:
    small_pipe = _find_catalog_pipe("cu_dhp", od_mm=10.0, wall_mm=1.0)
    with pytest.raises((TwoPhaseChokingError, PressureChokingError)):
        solve_two_phase_pipe_si(
            TwoPhasePipeInputSI(
                fluid_name="R134a",
                pipe=small_pipe,
                length_m=20.0,
                mass_flow_kg_s=0.25,
                p_in_pa=2.5e5,
                quality_in=0.4,
            )
        )

    pipe = _find_catalog_pipe("cu_dhp", od_mm=22.0, wall_mm=1.0)
    meta = resolve_fluid("R134a")
    with pytest.raises(TwoPhaseError):
        solve_two_phase_pipe_si(
            TwoPhasePipeInputSI(
                fluid_name="R134a",
                pipe=pipe,
                length_m=5.0,
                mass_flow_kg_s=0.05,
                p_in_pa=meta.p_crit_pa,
                quality_in=0.2,
            )
        )

    with pytest.raises(TwoPhaseError):
        solve_two_phase_pipe_si(
            TwoPhasePipeInputSI(
                fluid_name="R134a",
                pipe=pipe,
                length_m=5.0,
                mass_flow_kg_s=0.05,
                p_in_pa=3.0e5,
            )
        )

    with pytest.raises(TwoPhaseError):
        solve_two_phase_pipe_si(
            TwoPhasePipeInputSI(
                fluid_name="R134a",
                pipe=pipe,
                length_m=5.0,
                mass_flow_kg_s=0.05,
                p_in_pa=3.0e5,
                quality_in=0.2,
                enthalpy_in_j_kg=250_000.0,
            )
        )

    with pytest.raises(TwoPhaseError):
        solve_two_phase_pipe_si(
            TwoPhasePipeInputSI(
                fluid_name="R134a",
                pipe=pipe,
                length_m=True,  # type: ignore[arg-type]
                mass_flow_kg_s=0.05,
                p_in_pa=3.0e5,
                quality_in=0.2,
            )
        )

    with pytest.raises(TwoPhaseError):
        solve_two_phase_pipe_si(
            TwoPhasePipeInputSI(
                fluid_name="R134a",
                pipe=pipe,
                length_m=float("nan"),
                mass_flow_kg_s=0.05,
                p_in_pa=3.0e5,
                quality_in=0.2,
            )
        )


@settings(max_examples=25, deadline=None)
@given(
    x1=st.floats(min_value=0.01, max_value=0.90, allow_nan=False, allow_infinity=False),
    dx=st.floats(min_value=0.005, max_value=0.09, allow_nan=False, allow_infinity=False),
    g_flux=st.floats(min_value=20.0, max_value=1200.0, allow_nan=False, allow_infinity=False),
)
def test_prop_void_fraction_bounds_order_and_monotonicity(
    x1: float, dx: float, g_flux: float
) -> None:
    sat = saturation_from_pressure_si("R134a", 2.0e5)
    x2 = min(0.99, x1 + dx)
    vf1 = compute_void_fraction_si(
        quality=x1,
        mass_flux_kg_m2_s=g_flux,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        surface_tension_n_m=sat.surface_tension_n_m,
    )
    vf2 = compute_void_fraction_si(
        quality=x2,
        mass_flux_kg_m2_s=g_flux,
        rho_liq_kg_m3=sat.rho_liq_kg_m3,
        rho_vap_kg_m3=sat.rho_vap_kg_m3,
        surface_tension_n_m=sat.surface_tension_n_m,
    )
    assert 0.0 < vf1.void_fraction < 1.0
    assert sat.rho_vap_kg_m3 < vf1.rho_hom_kg_m3 < vf1.rho_slip_kg_m3 < sat.rho_liq_kg_m3
    assert vf2.void_fraction > vf1.void_fraction


@settings(max_examples=25, deadline=None)
@given(
    g1=st.floats(min_value=50.0, max_value=800.0, allow_nan=False, allow_infinity=False),
    dg=st.floats(min_value=5.0, max_value=200.0, allow_nan=False, allow_infinity=False),
    x=st.floats(min_value=0.05, max_value=0.95, allow_nan=False, allow_infinity=False),
)
def test_prop_msh_continuity_and_monotonicity(g1: float, dg: float, x: float) -> None:
    sat = saturation_from_pressure_si("R134a", 3.0e5)
    assert sat.mu_liq_pa_s is not None and sat.mu_vap_pa_s is not None
    g2 = g1 + dg
    kwargs = {
        "inner_diameter_m": 0.020,
        "roughness_m": 1.5e-6,
        "rho_liq_kg_m3": sat.rho_liq_kg_m3,
        "rho_vap_kg_m3": sat.rho_vap_kg_m3,
        "mu_liq_pa_s": sat.mu_liq_pa_s,
        "mu_vap_pa_s": sat.mu_vap_pa_s,
    }
    dp_0 = compute_msh_friction_gradient_si(quality=0.0, mass_flux_kg_m2_s=g1, **kwargs)
    dp_eps = compute_msh_friction_gradient_si(quality=1e-6, mass_flux_kg_m2_s=g1, **kwargs)
    assert dp_eps == pytest.approx(dp_0, rel=1e-2)

    dp_1 = compute_msh_friction_gradient_si(quality=1.0, mass_flux_kg_m2_s=g1, **kwargs)
    dp_1_e6 = compute_msh_friction_gradient_si(
        quality=1.0 - 1e-6, mass_flux_kg_m2_s=g1, **kwargs
    )
    dp_1_e7 = compute_msh_friction_gradient_si(
        quality=1.0 - 1e-7, mass_flux_kg_m2_s=g1, **kwargs
    )
    assert dp_1_e6 == pytest.approx(dp_1, rel=2e-2)
    assert dp_1_e7 == pytest.approx(dp_1, rel=1e-2)

    dp_g1 = compute_msh_friction_gradient_si(quality=x, mass_flux_kg_m2_s=g1, **kwargs)
    dp_g2 = compute_msh_friction_gradient_si(quality=x, mass_flux_kg_m2_s=g2, **kwargs)
    assert dp_g1 < dp_g2


@settings(max_examples=25, deadline=None)
@given(
    x_in=st.floats(min_value=0.10, max_value=0.85, allow_nan=False, allow_infinity=False),
    m_dot=st.floats(min_value=0.01, max_value=0.08, allow_nan=False, allow_infinity=False),
)
def test_prop_isenthalpic_pressure_balance_and_quality_growth(
    x_in: float, m_dot: float
) -> None:
    pipe = _find_catalog_pipe("cu_dhp", od_mm=22.0, wall_mm=1.0)
    res = solve_two_phase_pipe_si(
        TwoPhasePipeInputSI(
            fluid_name="R134a",
            pipe=pipe,
            length_m=5.0,
            mass_flow_kg_s=m_dot,
            p_in_pa=3.0e5,
            quality_in=x_in,
            evolution_mode=TwoPhaseEvolutionMode.ISENTHALPIC,
            elevation_change_m=0.0,
        )
    )
    assert res.delta_p_tot_pa > 0.0
    assert res.inlet.p_abs_pa - res.outlet.p_abs_pa == pytest.approx(res.delta_p_tot_pa, abs=1.0)
    assert res.outlet.quality >= res.inlet.quality - 1e-9