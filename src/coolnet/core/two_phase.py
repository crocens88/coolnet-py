"""Hydraulika i hydrostatyka przeplywu dwufazowego ciecz-para w ukladzie SI."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from coolnet.catalog.losses import InstalledFittingSI, evaluate_local_losses_si
from coolnet.catalog.models import (
    PipeSnapshotSI,
    check_material_compatibility,
    check_pipe_pressure_limit,
)
from coolnet.core.hydraulics import (
    AreaChangeSpecSI,
    HydraulicsError,
    PressureChokingError,
    area_change_zeta_si,
    friction_factor_si,
)
from coolnet.core.thermo import (
    SaturationStateSI,
    ThermoError,
    resolve_fluid,
    saturation_from_pressure_si,
)
from coolnet.core.validation import (
    LENGTH_TOLERANCE_M,
    STANDARD_GRAVITY_M_S2,
    ValidationIssue,
    ValidationSeverity,
    normalize_mass_flow_si,
)

TWO_PHASE_DISCRETIZATION_REL_DP: Final[float] = 0.02
TWO_PHASE_STEP_REL_DP: Final[float] = 0.01
TWO_PHASE_MIN_SEGMENTS: Final[int] = 5
TWO_PHASE_MAX_SEGMENTS: Final[int] = 100
TWO_PHASE_CHOKING_ACC_RATIO: Final[float] = 0.8
TWO_PHASE_SUBSTEP_TOL_PA: Final[float] = 0.1
TWO_PHASE_SUBSTEP_MAX_ITER: Final[int] = 12


class TwoPhaseError(HydraulicsError):
    """Blad walidacji lub obliczen przeplywu dwufazowego."""


class TwoPhaseChokingError(TwoPhaseError):
    """Zdlawienie dwufazowe lub brak zbieznosci w wyniku przyspieszenia pedu."""


class TwoPhaseEvolutionMode(StrEnum):
    """Tryb ewolucji stopnia suchosci wzdluz rurociagu."""

    ISENTHALPIC = "isenthalpic"
    CONSTANT_QUALITY = "constant_quality"


@dataclass(frozen=True, slots=True)
class VoidFractionResultSI:
    """Wynik obliczen udzialu pustek i gestosci mieszaniny dwufazowej."""

    quality: float
    void_fraction: float
    rho_slip_kg_m3: float
    rho_hom_kg_m3: float
    v_mom_m3_kg: float
    used_homogeneous_fallback: bool


@dataclass(frozen=True, slots=True)
class TwoPhaseEndpointStateSI:
    """Stan termodynamiczno-hydrauliczny na wlocie lub wylocie rurociagu."""

    p_abs_pa: float
    t_k: float
    t_bubble_k: float
    t_dew_k: float
    quality: float
    h_j_kg: float
    void_fraction: float
    rho_slip_kg_m3: float
    rho_hom_kg_m3: float
    v_mom_m3_kg: float
    v_hom_m_s: float
    v_liq_m_s: float
    v_vap_m_s: float


@dataclass(frozen=True, slots=True)
class TwoPhasePipeInputSI:
    """Dane wejsciowe do obliczen rurociagu dwufazowego w jednostkach SI."""

    fluid_name: str
    pipe: PipeSnapshotSI
    length_m: float
    mass_flow_kg_s: float
    p_in_pa: float
    quality_in: float | None = None
    enthalpy_in_j_kg: float | None = None
    evolution_mode: TwoPhaseEvolutionMode = TwoPhaseEvolutionMode.ISENTHALPIC
    elevation_change_m: float = 0.0
    fittings: tuple[InstalledFittingSI, ...] = ()
    area_changes: tuple[AreaChangeSpecSI, ...] = ()
    zeta_extra: float = 0.0


@dataclass(frozen=True, slots=True)
class TwoPhasePipeResultSI:
    """Wynik obliczen hydraulicznych i hydrostatycznych rurociagu dwufazowego."""

    fluid: str
    evolution_mode: TwoPhaseEvolutionMode
    num_segments: int
    mass_flow_kg_s: float
    mass_flux_kg_m2_s: float
    inlet: TwoPhaseEndpointStateSI
    outlet: TwoPhaseEndpointStateSI
    delta_p_lin_pa: float
    delta_p_loc_pa: float
    delta_p_friction_pa: float
    delta_p_stat_pa: float
    delta_p_acc_pa: float
    delta_p_tot_pa: float
    unit_friction_drop_pa_m: float
    delta_t_sat_dew_k: float
    warnings: tuple[ValidationIssue, ...] = ()


def _finite(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TwoPhaseError(f"Parametr '{name}' musi byc liczba rzeczywista.")
    val = float(value)
    if not math.isfinite(val):
        raise TwoPhaseError(f"Parametr '{name}' musi byc liczba skonczona.")
    return val


def compute_void_fraction_si(
    *,
    quality: float,
    mass_flux_kg_m2_s: float,
    rho_liq_kg_m3: float,
    rho_vap_kg_m3: float,
    surface_tension_n_m: float | None,
) -> VoidFractionResultSI:
    """Wyznacza udzial pustek Rouhaniego-Axelssona (1970) z parametrem Steinera."""
    x = _finite(quality, "quality")
    g_flux = _finite(mass_flux_kg_m2_s, "mass_flux_kg_m2_s")
    rho_l = _finite(rho_liq_kg_m3, "rho_liq_kg_m3")
    rho_v = _finite(rho_vap_kg_m3, "rho_vap_kg_m3")
    sigma = None if surface_tension_n_m is None else _finite(surface_tension_n_m, "sigma")

    if not (0.0 <= x <= 1.0) or g_flux < 0.0 or rho_l <= 0.0 or rho_v <= 0.0:
        raise TwoPhaseError("Niepoprawne parametry wejsciowe dla udzialu pustek.")
    if sigma is not None and sigma < 0.0:
        raise TwoPhaseError("Napiecie powierzchniowe musi byc nieujemne.")

    if x == 0.0:
        return VoidFractionResultSI(0.0, 0.0, rho_l, rho_l, 1.0 / rho_l, False)
    if x == 1.0:
        return VoidFractionResultSI(1.0, 1.0, rho_v, rho_v, 1.0 / rho_v, False)

    inv_rho_hom = x / rho_v + (1.0 - x) / rho_l
    rho_hom = 1.0 / inv_rho_hom
    if g_flux <= 0.0 or sigma is None or sigma <= 0.0 or rho_l <= rho_v:
        alpha = (x / rho_v) / inv_rho_hom
        fallback = True
    else:
        c0 = 1.0 + 0.12 * (1.0 - x)
        u_gu = (
            1.18
            * (1.0 - x)
            * ((STANDARD_GRAVITY_M_S2 * sigma * (rho_l - rho_v)) / (rho_l * rho_l)) ** 0.25
        )
        alpha = (x / rho_v) / (c0 * inv_rho_hom + u_gu / g_flux)
        fallback = False

    rho_slip = alpha * rho_v + (1.0 - alpha) * rho_l
    v_mom = (
        1.0 / rho_l
        if alpha <= 0.0
        else 1.0 / rho_v
        if alpha >= 1.0
        else (x * x) / (alpha * rho_v) + ((1.0 - x) ** 2) / ((1.0 - alpha) * rho_l)
    )
    return VoidFractionResultSI(x, alpha, rho_slip, rho_hom, v_mom, fallback)


def _single_phase_dp_dl(g_flux: float, d_w: float, eps_r: float, rho: float, mu: float) -> float:
    re = g_flux * d_w / mu
    if re < 1.0:
        return 32.0 * mu * g_flux / (rho * d_w * d_w)
    return friction_factor_si(re, eps_r) * (g_flux * g_flux) / (2.0 * rho * d_w)


def compute_msh_friction_gradient_si(
    *,
    quality: float,
    mass_flux_kg_m2_s: float,
    inner_diameter_m: float,
    roughness_m: float,
    rho_liq_kg_m3: float,
    rho_vap_kg_m3: float,
    mu_liq_pa_s: float,
    mu_vap_pa_s: float,
) -> float:
    """Wyznacza jednostkowy spadek tarciowy Mullera-Steinhagena i Hecka (1986)."""
    x = _finite(quality, "quality")
    g_flux = _finite(mass_flux_kg_m2_s, "mass_flux_kg_m2_s")
    d_w = _finite(inner_diameter_m, "inner_diameter_m")
    rough = _finite(roughness_m, "roughness_m")
    rho_l = _finite(rho_liq_kg_m3, "rho_liq_kg_m3")
    rho_v = _finite(rho_vap_kg_m3, "rho_vap_kg_m3")
    mu_l = _finite(mu_liq_pa_s, "mu_liq_pa_s")
    mu_v = _finite(mu_vap_pa_s, "mu_vap_pa_s")

    if (
        not (0.0 <= x <= 1.0)
        or g_flux < 0.0
        or d_w <= 0.0
        or rough < 0.0
        or min(rho_l, rho_v, mu_l, mu_v) <= 0.0
    ):
        raise TwoPhaseError("Niepoprawne parametry wejsciowe dla gradientu MSH.")
    if g_flux == 0.0:
        return 0.0

    eps_r = rough / d_w
    a_msh = _single_phase_dp_dl(g_flux, d_w, eps_r, rho_l, mu_l)
    if x == 0.0:
        return a_msh
    b_msh = _single_phase_dp_dl(g_flux, d_w, eps_r, rho_v, mu_v)
    if x == 1.0:
        return b_msh
    dp_dl = (a_msh + 2.0 * (b_msh - a_msh) * x) * ((1.0 - x) ** (1.0 / 3.0)) + b_msh * (x**3)
    return max(0.0, dp_dl)


def _endpoint(
    p_pa: float,
    sat: SaturationStateSI,
    x: float,
    vf: VoidFractionResultSI,
    g_flux: float,
    h_override: float | None = None,
) -> TwoPhaseEndpointStateSI:
    t_k = sat.t_bubble_k + x * (sat.t_dew_k - sat.t_bubble_k)
    h_val = sat.h_liq_j_kg + x * sat.h_vap_latent_j_kg if h_override is None else h_override
    v_liq = (
        0.0
        if (g_flux == 0.0 or x == 1.0 or vf.void_fraction >= 1.0)
        else g_flux * (1.0 - x) / (sat.rho_liq_kg_m3 * (1.0 - vf.void_fraction))
    )
    v_vap = (
        0.0
        if (g_flux == 0.0 or x == 0.0 or vf.void_fraction <= 0.0)
        else g_flux * x / (sat.rho_vap_kg_m3 * vf.void_fraction)
    )
    return TwoPhaseEndpointStateSI(
        p_pa,
        t_k,
        sat.t_bubble_k,
        sat.t_dew_k,
        x,
        h_val,
        vf.void_fraction,
        vf.rho_slip_kg_m3,
        vf.rho_hom_kg_m3,
        vf.v_mom_m3_kg,
        g_flux / vf.rho_hom_kg_m3,
        v_liq,
        v_vap,
    )


def _sat_checked(fluid: str, p_pa: float) -> SaturationStateSI:
    if p_pa <= 0.0:
        raise PressureChokingError("Cisnienie spadlo do wartosci niedodatniej.")
    try:
        sat = saturation_from_pressure_si(fluid, p_pa)
    except ThermoError as exc:
        raise PressureChokingError(f"Brak nasycenia przy p={p_pa:.1f} Pa: {exc}") from exc
    if sat.is_supercritical:
        raise PressureChokingError(f"Stan nadkrytyczny przy p={p_pa:.1f} Pa.")
    if sat.mu_liq_pa_s is None or sat.mu_vap_pa_s is None:
        raise TwoPhaseError(f"Brak danych lepkosci dla czynnika '{fluid}'.")
    return sat


def _quality_for_sat(
    mode: TwoPhaseEvolutionMode, x_in: float, h_in: float, sat: SaturationStateSI
) -> tuple[float, ValidationIssue | None]:
    if mode is TwoPhaseEvolutionMode.CONSTANT_QUALITY:
        return x_in, None
    x_raw = (h_in - sat.h_liq_j_kg) / sat.h_vap_latent_j_kg
    if x_raw < 0.0:
        return 0.0, ValidationIssue(
            "quality",
            "PHASE_EXIT_LIQUID",
            "Wyjscie w ciecz dochodzona.",
            ValidationSeverity.WARNING,
        )
    if x_raw > 1.0:
        return 1.0, ValidationIssue(
            "quality",
            "PHASE_EXIT_VAPOR",
            "Wyjscie w pare przegrzana.",
            ValidationSeverity.WARNING,
        )
    return x_raw, None


def _add_unique(dst: list[ValidationIssue], items: tuple[ValidationIssue, ...]) -> None:
    seen = {(i.field, i.code, i.message) for i in dst}
    for item in items:
        key = (item.field, item.code, item.message)
        if key not in seen:
            seen.add(key)
            dst.append(item)


def solve_two_phase_pipe_si(run: TwoPhasePipeInputSI) -> TwoPhasePipeResultSI:
    """Oblicza spadek cisnienia i hydrostatyke rurociagu dwufazowego w ukladzie SI."""
    length_m = _finite(run.length_m, "length_m")
    elev_m = _finite(run.elevation_change_m, "elevation_change_m")
    m_raw = _finite(run.mass_flow_kg_s, "mass_flow_kg_s")
    p_in = _finite(run.p_in_pa, "p_in_pa")
    zeta_extra = _finite(run.zeta_extra, "zeta_extra")

    if (
        length_m < 0.0
        or abs(elev_m) > length_m + LENGTH_TOLERANCE_M
        or m_raw < 0.0
        or p_in <= 0.0
        or zeta_extra < 0.0
    ):
        raise TwoPhaseError("Niepoprawne parametry geometryczne lub przeplywowe rurociagu.")
    if (run.quality_in is not None) == (run.enthalpy_in_j_kg is not None):
        raise TwoPhaseError("Podaj dokladnie jeden parametr: quality_in albo enthalpy_in_j_kg.")

    try:
        meta = resolve_fluid(run.fluid_name)
    except ThermoError as exc:
        raise TwoPhaseError(str(exc)) from exc

    check_material_compatibility(
        run.pipe.incompatible_fluids, meta.canonical_name, run.pipe.material_name
    )
    if p_in >= meta.p_crit_pa:
        raise TwoPhaseError("Cisnienie wlotowe musi byc nizsze od cisnienia krytycznego.")
    try:
        sat_in = saturation_from_pressure_si(meta.canonical_name, p_in)
    except ThermoError as exc:
        raise TwoPhaseError(str(exc)) from exc
    if sat_in.is_supercritical or sat_in.mu_liq_pa_s is None or sat_in.mu_vap_pa_s is None:
        raise TwoPhaseError("Brak podkrytycznego stanu dwufazowego z lepkoscia na wlocie.")

    if run.quality_in is not None:
        x_in = _finite(run.quality_in, "quality_in")
        if not (0.0 <= x_in <= 1.0):
            raise TwoPhaseError("Stopien suchosci quality_in musi nalezec do [0, 1].")
        h_in = sat_in.h_liq_j_kg + x_in * sat_in.h_vap_latent_j_kg
    else:
        if run.enthalpy_in_j_kg is None:
            raise TwoPhaseError("Brak entalpii wlotowej.")
        h_in = _finite(run.enthalpy_in_j_kg, "enthalpy_in_j_kg")
        if not (sat_in.h_liq_j_kg - 1e-3 <= h_in <= sat_in.h_vap_j_kg + 1e-3):
            raise TwoPhaseError("Entalpia wlotowa poza zakresem dwufazowym.")
        x_in = min(1.0, max(0.0, (h_in - sat_in.h_liq_j_kg) / sat_in.h_vap_latent_j_kg))

    m_dot = normalize_mass_flow_si(m_raw)
    g_flux = m_dot / run.pipe.cross_section_area_m2
    vf_in = compute_void_fraction_si(
        quality=x_in,
        mass_flux_kg_m2_s=g_flux,
        rho_liq_kg_m3=sat_in.rho_liq_kg_m3,
        rho_vap_kg_m3=sat_in.rho_vap_kg_m3,
        surface_tension_n_m=sat_in.surface_tension_n_m,
    )
    inlet = _endpoint(p_in, sat_in, x_in, vf_in, g_flux, h_override=h_in)
    warnings: list[ValidationIssue] = []

    if m_dot == 0.0:
        dp_stat = vf_in.rho_slip_kg_m3 * STANDARD_GRAVITY_M_S2 * elev_m
        p_out = p_in - dp_stat
        sat_out = _sat_checked(meta.canonical_name, p_out)
        x_out, ph_warn = _quality_for_sat(run.evolution_mode, x_in, h_in, sat_out)
        if ph_warn is not None:
            _add_unique(warnings, (ph_warn,))
        vf_out = compute_void_fraction_si(
            quality=x_out,
            mass_flux_kg_m2_s=0.0,
            rho_liq_kg_m3=sat_out.rho_liq_kg_m3,
            rho_vap_kg_m3=sat_out.rho_vap_kg_m3,
            surface_tension_n_m=sat_out.surface_tension_n_m,
        )
        outlet = _endpoint(p_out, sat_out, x_out, vf_out, 0.0)
        p_warn = check_pipe_pressure_limit(
            run.pipe.max_pressure_pa, max(p_in, p_out), run.pipe.label
        )
        if p_warn is not None:
            _add_unique(warnings, (p_warn,))
        return TwoPhasePipeResultSI(
            meta.canonical_name,
            run.evolution_mode,
            1,
            0.0,
            0.0,
            inlet,
            outlet,
            0.0,
            0.0,
            0.0,
            dp_stat,
            0.0,
            dp_stat,
            0.0,
            inlet.t_dew_k - outlet.t_dew_k,
            tuple(warnings),
        )

    d_w = run.pipe.inner_diameter_m
    zeta_area = sum(
        area_change_zeta_si(ac.inlet_diameter_m, ac.outlet_diameter_m, d_w, ac.cone_angle_deg)
        for ac in run.area_changes
    )

    def _state_rates(
        p_val: float, x_val: float, sat_val: SaturationStateSI, vf_val: VoidFractionResultSI
    ) -> tuple[float, float, tuple[ValidationIssue, ...]]:
        if sat_val.mu_liq_pa_s is None or sat_val.mu_vap_pa_s is None:
            raise TwoPhaseError("Brak lepkosci w stanie nasycenia.")
        dp_dl = compute_msh_friction_gradient_si(
            quality=x_val,
            mass_flux_kg_m2_s=g_flux,
            inner_diameter_m=d_w,
            roughness_m=run.pipe.roughness_m,
            rho_liq_kg_m3=sat_val.rho_liq_kg_m3,
            rho_vap_kg_m3=sat_val.rho_vap_kg_m3,
            mu_liq_pa_s=sat_val.mu_liq_pa_s,
            mu_vap_pa_s=sat_val.mu_vap_pa_s,
        )
        lam_eff = dp_dl * 2.0 * vf_val.rho_hom_kg_m3 * d_w / (g_flux * g_flux)
        loc = evaluate_local_losses_si(
            run.fittings,
            d_w,
            vf_val.rho_hom_kg_m3,
            m_dot,
            roughness_m=run.pipe.roughness_m,
            friction_factor=lam_eff if lam_eff > 0.0 else None,
            inlet_pressure_pa=p_val,
            is_compressible=True,
        )
        dp_extra = (zeta_area + zeta_extra) * (g_flux * g_flux) / (2.0 * vf_val.rho_hom_kg_m3)
        return dp_dl, loc.delta_p_miejsc_pa + dp_extra, loc.warnings

    dp_dl_curr, dp_loc_curr, w_in = _state_rates(p_in, x_in, sat_in, vf_in)
    _add_unique(warnings, w_in)

    dp_est = (
        dp_dl_curr * length_m
        + dp_loc_curr
        + vf_in.rho_slip_kg_m3 * STANDARD_GRAVITY_M_S2 * elev_m
    )
    n_seg = (
        min(
            TWO_PHASE_MAX_SEGMENTS,
            max(TWO_PHASE_MIN_SEGMENTS, math.ceil(abs(dp_est) / (TWO_PHASE_STEP_REL_DP * p_in))),
        )
        if abs(dp_est) / p_in > TWO_PHASE_DISCRETIZATION_REL_DP
        else 1
    )
    seg_len, seg_dz = length_m / n_seg, elev_m / n_seg
    p_curr, x_curr, sat_curr, vf_curr = p_in, x_in, sat_in, vf_in
    used_fallback = vf_in.used_homogeneous_fallback
    tot_lin = tot_loc = tot_stat = tot_acc = 0.0

    for _ in range(n_seg):
        p_guess = p_curr - (
            dp_dl_curr * seg_len
            + dp_loc_curr / n_seg
            + vf_curr.rho_slip_kg_m3 * STANDARD_GRAVITY_M_S2 * seg_dz
        )
        p_new = p_guess
        dp_lin_k = dp_loc_k = dp_stat_k = dp_acc_k = 0.0
        converged = False
        for _ in range(TWO_PHASE_SUBSTEP_MAX_ITER):
            sat_n = _sat_checked(meta.canonical_name, p_guess)
            x_n, _ = _quality_for_sat(run.evolution_mode, x_in, h_in, sat_n)
            vf_n = compute_void_fraction_si(
                quality=x_n,
                mass_flux_kg_m2_s=g_flux,
                rho_liq_kg_m3=sat_n.rho_liq_kg_m3,
                rho_vap_kg_m3=sat_n.rho_vap_kg_m3,
                surface_tension_n_m=sat_n.surface_tension_n_m,
            )
            dp_dl_n, dp_loc_n, _ = _state_rates(p_guess, x_n, sat_n, vf_n)
            dp_lin_k = 0.5 * (dp_dl_curr + dp_dl_n) * seg_len
            dp_loc_k = 0.5 * (dp_loc_curr + dp_loc_n) / n_seg
            dp_stat_k = (
                0.5
                * (vf_curr.rho_slip_kg_m3 + vf_n.rho_slip_kg_m3)
                * STANDARD_GRAVITY_M_S2
                * seg_dz
            )
            dp_acc_k = (g_flux * g_flux) * (vf_n.v_mom_m3_kg - vf_curr.v_mom_m3_kg)
            if (
                p_guess < p_curr - 1.0
                and abs(dp_acc_k) / (p_curr - p_guess) >= TWO_PHASE_CHOKING_ACC_RATIO
            ):
                raise TwoPhaseChokingError("Dominacja skladowej przyspieszenia pedu (zdlawienie).")
            p_new = p_curr - (dp_lin_k + dp_loc_k + dp_stat_k + dp_acc_k)
            if p_new <= 0.0:
                raise PressureChokingError("Cisnienie spadlo do wartosci niedodatniej.")
            if abs(p_new - p_guess) <= TWO_PHASE_SUBSTEP_TOL_PA:
                converged = True
                break
            p_guess = 0.5 * (p_guess + p_new)

        if not converged and abs(p_new - p_guess) > max(1.0, 1e-4 * p_curr):
            raise TwoPhaseChokingError("Brak zbieznosci iteracji podsegmentu dwufazowego.")

        sat_curr = _sat_checked(meta.canonical_name, p_new)
        x_curr, ph_warn = _quality_for_sat(run.evolution_mode, x_in, h_in, sat_curr)
        if ph_warn is not None:
            _add_unique(warnings, (ph_warn,))
        vf_curr = compute_void_fraction_si(
            quality=x_curr,
            mass_flux_kg_m2_s=g_flux,
            rho_liq_kg_m3=sat_curr.rho_liq_kg_m3,
            rho_vap_kg_m3=sat_curr.rho_vap_kg_m3,
            surface_tension_n_m=sat_curr.surface_tension_n_m,
        )
        dp_dl_curr, dp_loc_curr, w_seg = _state_rates(p_new, x_curr, sat_curr, vf_curr)
        _add_unique(warnings, w_seg)
        used_fallback = used_fallback or vf_curr.used_homogeneous_fallback
        p_curr = p_new
        tot_lin += dp_lin_k
        tot_loc += dp_loc_k
        tot_stat += dp_stat_k
        tot_acc += dp_acc_k

    outlet = _endpoint(p_curr, sat_curr, x_curr, vf_curr, g_flux)
    if used_fallback:
        _add_unique(
            warnings,
            (
                ValidationIssue(
                    "surface_tension",
                    "VOID_FRACTION_HOMOGENEOUS_FALLBACK",
                    "Zastosowano homogeniczny model udzialu pustek.",
                    ValidationSeverity.WARNING,
                ),
            ),
        )
    p_warn = check_pipe_pressure_limit(
        run.pipe.max_pressure_pa, max(inlet.p_abs_pa, outlet.p_abs_pa), run.pipe.label
    )
    if p_warn is not None:
        _add_unique(warnings, (p_warn,))

    dp_fric = tot_lin + tot_loc
    dp_tot = dp_fric + tot_stat + tot_acc
    return TwoPhasePipeResultSI(
        meta.canonical_name,
        run.evolution_mode,
        n_seg,
        m_dot,
        g_flux,
        inlet,
        outlet,
        tot_lin,
        tot_loc,
        dp_fric,
        tot_stat,
        tot_acc,
        dp_tot,
        dp_fric / length_m if length_m > 0.0 else 0.0,
        inlet.t_dew_k - outlet.t_dew_k,
        tuple(warnings),
    )