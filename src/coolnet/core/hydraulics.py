from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from coolnet.catalog.losses import (
    InstalledFittingSI,
    LocalLossesResultSI,
    evaluate_local_losses_si,
)
from coolnet.core.validation import (
    LENGTH_TOLERANCE_M,
    MASS_FLOW_ZERO_THRESHOLD_KG_S,
    STANDARD_GRAVITY_M_S2,
    ValidationIssue,
)

RE_LAMINAR_MAX: Final[float] = 2300.0
RE_TURBULENT_MIN: Final[float] = 4000.0
COLEBROOK_TOLERANCE: Final[float] = 1e-12
COLEBROOK_MAX_ITER: Final[int] = 50
CONE_ANGLE_TRANSITION_DEG: Final[float] = 45.0

_LN10: Final[float] = math.log(10.0)


class HydraulicsError(ValueError):
    """Bazowy wyjątek błędów fizycznych, geometrycznych i zbieżności w hydraulice."""


class PressureChokingError(HydraulicsError):
    """Wyjątek zdławienia ciśnienia (spadek do <= 0 Pa lub poniżej granicy czynnika)."""


class FlowRegime(StrEnum):
    REST = "rest"
    LAMINAR = "laminar"
    TRANSITIONAL = "transitional"
    TURBULENT = "turbulent"


@dataclass(frozen=True, slots=True)
class KinematicsResultSI:
    mass_flow_kg_s: float
    area_m2: float
    mass_flux_kg_m2_s: float
    volume_flow_m3_s: float
    velocity_m_s: float
    dynamic_pressure_pa: float
    reynolds: float
    regime: FlowRegime


@dataclass(frozen=True, slots=True)
class AreaChangeSpecSI:
    inlet_diameter_m: float
    outlet_diameter_m: float
    cone_angle_deg: float = 180.0

    def __post_init__(self) -> None:
        _require_positive(self.inlet_diameter_m, "inlet_diameter_m")
        _require_positive(self.outlet_diameter_m, "outlet_diameter_m")
        angle = _require_finite(self.cone_angle_deg, "cone_angle_deg")
        if not (0.0 < angle <= 180.0):
            msg = f"cone_angle_deg must be in (0, 180], got {angle!r}."
            raise HydraulicsError(msg)


@dataclass(frozen=True, slots=True)
class ElementarySegmentResultSI:
    kinematics: KinematicsResultSI
    friction_factor: float
    zeta_fittings: float
    zeta_area_changes: float
    zeta_extra: float
    zeta_total: float
    delta_p_lin_pa: float
    delta_p_loc_pa: float
    delta_p_friction_pa: float
    delta_p_stat_pa: float
    delta_p_tot_pa: float
    unit_friction_drop_pa_m: float
    outlet_pressure_pa: float | None
    local_losses_detail: LocalLossesResultSI
    warnings: tuple[ValidationIssue, ...] = ()


def _require_finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        msg = f"{name} must be a real number, got {type(value).__name__}."
        raise HydraulicsError(msg)
    result = float(value)
    if not math.isfinite(result):
        msg = f"{name} must be finite, got {value!r}."
        raise HydraulicsError(msg)
    return result


def _require_positive(value: float, name: str) -> float:
    result = _require_finite(value, name)
    if result <= 0.0:
        msg = f"{name} must be > 0, got {result!r}."
        raise HydraulicsError(msg)
    return result


def _require_non_negative(value: float, name: str) -> float:
    result = _require_finite(value, name)
    if result < 0.0:
        msg = f"{name} must be >= 0, got {result!r}."
        raise HydraulicsError(msg)
    return result


def _solve_colebrook_y(reynolds: float, relative_roughness: float) -> float:
    term = (relative_roughness / 3.7) ** 1.11 + 6.9 / reynolds
    y = -1.8 * math.log10(term)
    for _ in range(COLEBROOK_MAX_ITER):
        u = relative_roughness / 3.7 + (2.51 * y) / reynolds
        if u <= 0.0 or not math.isfinite(u):
            msg = "Colebrook-White iteration left valid logarithmic domain."
            raise HydraulicsError(msg)
        f_val = y + 2.0 * math.log10(u)
        df_dy = 1.0 + (5.02 / (reynolds * _LN10 * u))
        y_next = y - f_val / df_dy
        if abs(y_next - y) <= COLEBROOK_TOLERANCE:
            return y_next
        y = y_next
    msg = (
        f"Colebrook-White did not converge within {COLEBROOK_MAX_ITER} iterations "
        f"(Re={reynolds!r}, eps_r={relative_roughness!r})."
    )
    raise HydraulicsError(msg)


def compute_kinematics_si(
    mass_flow_kg_s: float,
    inner_diameter_m: float,
    rho_kg_m3: float,
    mu_pa_s: float,
    area_m2: float | None = None,
) -> KinematicsResultSI:
    m_dot = _require_non_negative(mass_flow_kg_s, "mass_flow_kg_s")
    d_in = _require_positive(inner_diameter_m, "inner_diameter_m")
    rho = _require_positive(rho_kg_m3, "rho_kg_m3")
    mu = _require_positive(mu_pa_s, "mu_pa_s")
    area = (
        math.pi * d_in * d_in / 4.0
        if area_m2 is None
        else _require_positive(area_m2, "area_m2")
    )

    if m_dot < MASS_FLOW_ZERO_THRESHOLD_KG_S:
        return KinematicsResultSI(
            mass_flow_kg_s=0.0,
            area_m2=area,
            mass_flux_kg_m2_s=0.0,
            volume_flow_m3_s=0.0,
            velocity_m_s=0.0,
            dynamic_pressure_pa=0.0,
            reynolds=0.0,
            regime=FlowRegime.REST,
        )

    mass_flux = m_dot / area
    volume_flow = m_dot / rho
    velocity = mass_flux / rho
    dynamic_pressure = (mass_flux * mass_flux) / (2.0 * rho)
    reynolds = (mass_flux * d_in) / mu

    if reynolds <= RE_LAMINAR_MAX:
        regime = FlowRegime.LAMINAR
    elif reynolds < RE_TURBULENT_MIN:
        regime = FlowRegime.TRANSITIONAL
    else:
        regime = FlowRegime.TURBULENT

    return KinematicsResultSI(
        mass_flow_kg_s=m_dot,
        area_m2=area,
        mass_flux_kg_m2_s=mass_flux,
        volume_flow_m3_s=volume_flow,
        velocity_m_s=velocity,
        dynamic_pressure_pa=dynamic_pressure,
        reynolds=reynolds,
        regime=regime,
    )


def friction_factor_si(reynolds: float, relative_roughness: float = 0.0) -> float:
    re = _require_non_negative(reynolds, "reynolds")
    eps_r = _require_non_negative(relative_roughness, "relative_roughness")

    if re == 0.0:
        return 0.0
    if re <= RE_LAMINAR_MAX:
        return 64.0 / re
    if re >= RE_TURBULENT_MIN:
        y = _solve_colebrook_y(re, eps_r)
        return 1.0 / (y * y)

    delta_re = RE_TURBULENT_MIN - RE_LAMINAR_MAX
    t = (re - RE_LAMINAR_MAX) / delta_re
    lam_1 = 64.0 / RE_LAMINAR_MAX
    dlam_1 = -64.0 / (RE_LAMINAR_MAX * RE_LAMINAR_MAX)

    y_2 = _solve_colebrook_y(RE_TURBULENT_MIN, eps_r)
    lam_2 = 1.0 / (y_2 * y_2)
    u_2 = eps_r / 3.7 + (2.51 * y_2) / RE_TURBULENT_MIN
    dlam_2 = -(10.04 * lam_2) / (RE_TURBULENT_MIN * (RE_TURBULENT_MIN * _LN10 * u_2 + 5.02))

    t2 = t * t
    t3 = t2 * t
    return (
        (2.0 * t3 - 3.0 * t2 + 1.0) * lam_1
        + (t3 - 2.0 * t2 + t) * delta_re * dlam_1
        + (-2.0 * t3 + 3.0 * t2) * lam_2
        + (t3 - t2) * delta_re * dlam_2
    )


def area_change_zeta_si(
    inlet_diameter_m: float,
    outlet_diameter_m: float,
    reference_diameter_m: float,
    cone_angle_deg: float = 180.0,
) -> float:
    d1 = _require_positive(inlet_diameter_m, "inlet_diameter_m")
    d2 = _require_positive(outlet_diameter_m, "outlet_diameter_m")
    d_ref = _require_positive(reference_diameter_m, "reference_diameter_m")
    angle = _require_finite(cone_angle_deg, "cone_angle_deg")
    if not (0.0 < angle <= 180.0):
        msg = f"cone_angle_deg must be in (0, 180], got {angle!r}."
        raise HydraulicsError(msg)

    if abs(d1 - d2) <= LENGTH_TOLERANCE_M:
        return 0.0

    d_min = min(d1, d2)
    d_max = max(d1, d2)
    beta = d_min / d_max
    one_minus_beta2 = 1.0 - beta * beta
    sin_half = math.sin(math.radians(angle * 0.5))

    if d1 < d2:
        if angle <= CONE_ANGLE_TRANSITION_DEG:
            zeta_min = 2.6 * sin_half * (one_minus_beta2**2)
        else:
            zeta_min = one_minus_beta2**2
    elif angle <= CONE_ANGLE_TRANSITION_DEG:
        zeta_min = 0.8 * sin_half * one_minus_beta2
    else:
        zeta_min = 0.5 * math.sqrt(sin_half) * one_minus_beta2

    return zeta_min * ((d_ref / d_min) ** 4)


def evaluate_elementary_segment_si(
    *,
    length_m: float,
    inner_diameter_m: float,
    mass_flow_kg_s: float,
    rho_kg_m3: float,
    mu_pa_s: float,
    roughness_m: float = 0.0,
    elevation_change_m: float = 0.0,
    fittings: Sequence[InstalledFittingSI] = (),
    area_changes: Sequence[AreaChangeSpecSI] = (),
    zeta_extra: float = 0.0,
    inlet_pressure_pa: float | None = None,
    min_valid_pressure_pa: float = 0.0,
    is_compressible: bool = False,
) -> ElementarySegmentResultSI:
    length = _require_non_negative(length_m, "length_m")
    roughness = _require_non_negative(roughness_m, "roughness_m")
    elevation = _require_finite(elevation_change_m, "elevation_change_m")
    z_extra = _require_non_negative(zeta_extra, "zeta_extra")
    min_p = _require_non_negative(min_valid_pressure_pa, "min_valid_pressure_pa")

    p_in: float | None = None
    if inlet_pressure_pa is not None:
        p_in = _require_positive(inlet_pressure_pa, "inlet_pressure_pa")
        if p_in < min_p:
            msg = (
                f"inlet_pressure_pa ({p_in:.2f} Pa) is below "
                f"min_valid_pressure_pa ({min_p:.2f} Pa)."
            )
            raise PressureChokingError(msg)

    kin = compute_kinematics_si(mass_flow_kg_s, inner_diameter_m, rho_kg_m3, mu_pa_s)
    d_in = float(inner_diameter_m)
    rho = float(rho_kg_m3)
    mu = float(mu_pa_s)

    lam = friction_factor_si(kin.reynolds, roughness / d_in)

    if kin.regime == FlowRegime.REST or length == 0.0:
        delta_p_lin = 0.0
    elif kin.reynolds < 1.0:
        delta_p_lin = (32.0 * mu * length * kin.velocity_m_s) / (d_in * d_in)
    else:
        delta_p_lin = lam * (length / d_in) * kin.dynamic_pressure_pa

    local_res = evaluate_local_losses_si(
        fittings=fittings,
        inner_diameter_m=d_in,
        rho_kg_m3=rho,
        mass_flow_kg_s=kin.mass_flow_kg_s,
        roughness_m=roughness,
        friction_factor=(lam if lam > 0.0 else None),
        inlet_pressure_pa=p_in,
        is_compressible=is_compressible,
    )
    zeta_area = sum(
        area_change_zeta_si(ac.inlet_diameter_m, ac.outlet_diameter_m, d_in, ac.cone_angle_deg)
        for ac in area_changes
    )
    zeta_total = local_res.zeta_sum + zeta_area + z_extra

    if kin.regime == FlowRegime.REST:
        delta_p_loc = 0.0
    else:
        delta_p_loc = local_res.delta_p_miejsc_pa + (zeta_area + z_extra) * kin.dynamic_pressure_pa

    delta_p_friction = delta_p_lin + delta_p_loc
    unit_drop = delta_p_friction / length if length > 0.0 else 0.0
    delta_p_stat = rho * STANDARD_GRAVITY_M_S2 * elevation
    delta_p_tot = delta_p_friction + delta_p_stat

    outlet_p: float | None = None
    if p_in is not None:
        outlet_p = p_in - delta_p_tot
        if outlet_p <= 0.0 or (min_p > 0.0 and outlet_p < min_p):
            msg = (
                f"outlet_pressure_pa ({outlet_p:.2f} Pa) dropped below valid limit "
                f"(min_valid_pressure_pa={min_p:.2f} Pa)."
            )
            raise PressureChokingError(msg)

    return ElementarySegmentResultSI(
        kinematics=kin,
        friction_factor=lam,
        zeta_fittings=local_res.zeta_sum,
        zeta_area_changes=zeta_area,
        zeta_extra=z_extra,
        zeta_total=zeta_total,
        delta_p_lin_pa=delta_p_lin,
        delta_p_loc_pa=delta_p_loc,
        delta_p_friction_pa=delta_p_friction,
        delta_p_stat_pa=delta_p_stat,
        delta_p_tot_pa=delta_p_tot,
        unit_friction_drop_pa_m=unit_drop,
        outlet_pressure_pa=outlet_p,
        local_losses_detail=local_res,
        warnings=local_res.warnings,
    )