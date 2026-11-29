from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

from coolnet.core.validation import (
    TEMP_MAX_K,
    TEMP_MIN_K,
    ValidationIssue,
    ValidationSeverity,
)

STANDARD_INSULATION_THICKNESSES_M: Final[tuple[float, ...]] = (
    0.009,
    0.013,
    0.019,
    0.025,
    0.032,
    0.040,
    0.050,
)
DEFAULT_ELASTOMERIC_LAMBDA_W_M_K: Final[float] = 0.036
DEFAULT_DEW_MARGIN_K: Final[float] = 0.5
AMBIENT_TEMP_MIN_K: Final[float] = 228.15
AMBIENT_TEMP_MAX_K: Final[float] = 333.15
MAGNUS_A: Final[float] = 17.625
MAGNUS_B_C: Final[float] = 243.04


class ThermalInsulationError(ValueError):
    pass


@dataclass(frozen=True)
class InsulationMaterialPresetSI:
    preset_id: str
    name_ascii_pl: str
    thermal_conductivity_w_m_k: float
    min_temp_k: float
    max_temp_k: float


@dataclass(frozen=True)
class PipeInsulationInputSI:
    outer_diameter_m: float
    length_m: float
    fluid_temp_k: float
    ambient_temp_k: float = 298.15
    relative_humidity: float = 0.60
    thickness_m: float = 0.0
    conductivity_w_m_k: float = DEFAULT_ELASTOMERIC_LAMBDA_W_M_K
    air_velocity_m_s: float = 0.0
    h_ext_override_w_m2_k: float | None = None
    inner_diameter_m: float | None = None
    pipe_wall_conductivity_w_m_k: float | None = None
    dew_point_margin_k: float = DEFAULT_DEW_MARGIN_K


@dataclass(frozen=True)
class PipeInsulationResultSI:
    insulated_outer_diameter_m: float
    h_ext_w_m2_k: float
    r_wall_m_k_w: float
    r_insulation_m_k_w: float
    r_ext_m_k_w: float
    r_total_m_k_w: float
    linear_heat_flux_w_m: float
    ambient_heat_w: float
    surface_temp_k: float
    dew_point_temp_k: float
    dew_point_margin_actual_k: float
    is_condensing: bool
    is_dew_margin_ok: bool
    warnings: tuple[ValidationIssue, ...] = ()


_INSULATION_PRESETS: Final[tuple[InsulationMaterialPresetSI, ...]] = (
    InsulationMaterialPresetSI(
        preset_id="elastomeric_rubber",
        name_ascii_pl="Kauczuk syntetyczny (elastomer)",
        thermal_conductivity_w_m_k=0.036,
        min_temp_k=223.15,
        max_temp_k=378.15,
    ),
    InsulationMaterialPresetSI(
        preset_id="pir_pur_foam",
        name_ascii_pl="Pianka PIR/PUR",
        thermal_conductivity_w_m_k=0.024,
        min_temp_k=193.15,
        max_temp_k=393.15,
    ),
    InsulationMaterialPresetSI(
        preset_id="pe_foam",
        name_ascii_pl="Pianka polietylenowa (PE)",
        thermal_conductivity_w_m_k=0.040,
        min_temp_k=233.15,
        max_temp_k=368.15,
    ),
    InsulationMaterialPresetSI(
        preset_id="cellular_glass",
        name_ascii_pl="Szklo piankowe",
        thermal_conductivity_w_m_k=0.042,
        min_temp_k=73.15,
        max_temp_k=573.15,
    ),
)


def _require_finite_float(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ThermalInsulationError(f"{name} must be a real number")
    result = float(value)
    if not math.isfinite(result):
        raise ThermalInsulationError(f"{name} must be finite")
    return result


def get_insulation_presets_si() -> tuple[InsulationMaterialPresetSI, ...]:
    return _INSULATION_PRESETS


def compute_dew_point_temp_si(ambient_temp_k: float, relative_humidity: float) -> float:
    t_amb = _require_finite_float(ambient_temp_k, "ambient_temp_k")
    rh = _require_finite_float(relative_humidity, "relative_humidity")
    if not (AMBIENT_TEMP_MIN_K <= t_amb <= AMBIENT_TEMP_MAX_K):
        raise ThermalInsulationError("ambient_temp_k out of valid range")
    if not (0.0 < rh <= 1.0):
        raise ThermalInsulationError("relative_humidity must be in (0.0, 1.0]")
    t_c = t_amb - 273.15
    gamma = math.log(rh) + (MAGNUS_A * t_c) / (MAGNUS_B_C + t_c)
    return 273.15 + (MAGNUS_B_C * gamma) / (MAGNUS_A - gamma)


def compute_external_convection_h_si(air_velocity_m_s: float) -> float:
    v_air = _require_finite_float(air_velocity_m_s, "air_velocity_m_s")
    if not (0.0 <= v_air <= 50.0):
        raise ThermalInsulationError("air_velocity_m_s must be in [0.0, 50.0]")
    return 8.5 + 4.2 * (v_air**0.8)


def evaluate_pipe_insulation_si(spec: PipeInsulationInputSI) -> PipeInsulationResultSI:
    if not isinstance(spec, PipeInsulationInputSI):
        raise ThermalInsulationError("spec must be PipeInsulationInputSI")

    d_out = _require_finite_float(spec.outer_diameter_m, "outer_diameter_m")
    if not (0.0 < d_out <= 2.0):
        raise ThermalInsulationError("outer_diameter_m must be in (0.0, 2.0]")

    length = _require_finite_float(spec.length_m, "length_m")
    if length <= 0.0:
        raise ThermalInsulationError("length_m must be > 0.0")

    t_fluid = _require_finite_float(spec.fluid_temp_k, "fluid_temp_k")
    if not (TEMP_MIN_K <= t_fluid <= TEMP_MAX_K):
        raise ThermalInsulationError("fluid_temp_k out of valid range")

    t_amb = _require_finite_float(spec.ambient_temp_k, "ambient_temp_k")
    rh = _require_finite_float(spec.relative_humidity, "relative_humidity")
    dew_point_temp_k = compute_dew_point_temp_si(t_amb, rh)

    thickness = _require_finite_float(spec.thickness_m, "thickness_m")
    if not (0.0 <= thickness <= 0.5):
        raise ThermalInsulationError("thickness_m must be in [0.0, 0.5]")

    k_ins = _require_finite_float(spec.conductivity_w_m_k, "conductivity_w_m_k")
    if k_ins <= 0.0:
        raise ThermalInsulationError("conductivity_w_m_k must be > 0.0")

    v_air = _require_finite_float(spec.air_velocity_m_s, "air_velocity_m_s")
    if not (0.0 <= v_air <= 50.0):
        raise ThermalInsulationError("air_velocity_m_s must be in [0.0, 50.0]")

    dew_margin = _require_finite_float(spec.dew_point_margin_k, "dew_point_margin_k")
    if dew_margin < 0.0:
        raise ThermalInsulationError("dew_point_margin_k must be >= 0.0")

    if spec.h_ext_override_w_m2_k is not None:
        h_ext = _require_finite_float(spec.h_ext_override_w_m2_k, "h_ext_override_w_m2_k")
        if h_ext <= 0.0:
            raise ThermalInsulationError("h_ext_override_w_m2_k must be > 0.0")
    else:
        h_ext = compute_external_convection_h_si(v_air)

    d_in: float | None = None
    if spec.inner_diameter_m is not None:
        d_in = _require_finite_float(spec.inner_diameter_m, "inner_diameter_m")
        if not (0.0 < d_in < d_out):
            raise ThermalInsulationError("inner_diameter_m must satisfy 0 < d_in < d_out")

    r_wall = 0.0
    if spec.pipe_wall_conductivity_w_m_k is not None:
        k_wall = _require_finite_float(
            spec.pipe_wall_conductivity_w_m_k,
            "pipe_wall_conductivity_w_m_k",
        )
        if k_wall <= 0.0:
            raise ThermalInsulationError("pipe_wall_conductivity_w_m_k must be > 0.0")
        if d_in is None:
            raise ThermalInsulationError(
                "inner_diameter_m is required when pipe_wall_conductivity_w_m_k is set"
            )
        r_wall = math.log(d_out / d_in) / (2.0 * math.pi * k_wall)

    d_iz = d_out + 2.0 * thickness
    r_ins = math.log(d_iz / d_out) / (2.0 * math.pi * k_ins) if thickness > 0.0 else 0.0
    r_ext = 1.0 / (math.pi * d_iz * h_ext)
    r_total = r_wall + r_ins + r_ext

    q_l = (t_amb - t_fluid) / r_total
    ambient_heat_w = q_l * length
    surface_temp_k = t_amb - q_l * r_ext
    dew_margin_actual = surface_temp_k - dew_point_temp_k

    is_condensing = (t_fluid < t_amb) and (surface_temp_k <= dew_point_temp_k)
    is_dew_margin_ok = (t_fluid >= t_amb) or (dew_margin_actual >= dew_margin)

    warnings_list: list[ValidationIssue] = []
    if is_condensing:
        warnings_list.append(
            ValidationIssue(
                field="thickness_m",
                code="SURFACE_CONDENSATION",
                message="Outer surface temperature is at or below ambient dew point.",
                severity=ValidationSeverity.WARNING,
            )
        )
    elif not is_dew_margin_ok:
        warnings_list.append(
            ValidationIssue(
                field="thickness_m",
                code="DEW_MARGIN_TOO_LOW",
                message="Dew point safety margin is below required threshold.",
                severity=ValidationSeverity.WARNING,
            )
        )

    return PipeInsulationResultSI(
        insulated_outer_diameter_m=d_iz,
        h_ext_w_m2_k=h_ext,
        r_wall_m_k_w=r_wall,
        r_insulation_m_k_w=r_ins,
        r_ext_m_k_w=r_ext,
        r_total_m_k_w=r_total,
        linear_heat_flux_w_m=q_l,
        ambient_heat_w=ambient_heat_w,
        surface_temp_k=surface_temp_k,
        dew_point_temp_k=dew_point_temp_k,
        dew_point_margin_actual_k=dew_margin_actual,
        is_condensing=is_condensing,
        is_dew_margin_ok=is_dew_margin_ok,
        warnings=tuple(warnings_list),
    )


def select_min_anti_sweat_thickness_si(
    spec: PipeInsulationInputSI,
    candidates_m: Sequence[float] = STANDARD_INSULATION_THICKNESSES_M,
) -> tuple[float | None, PipeInsulationResultSI]:
    if not isinstance(candidates_m, Sequence) or isinstance(candidates_m, str | bytes):
        raise ThermalInsulationError("candidates_m must be a non-empty sequence of numbers")
    if len(candidates_m) == 0:
        raise ThermalInsulationError("candidates_m must not be empty")

    validated_candidates: set[float] = set()
    for idx, raw_val in enumerate(candidates_m):
        val = _require_finite_float(raw_val, f"candidates_m[{idx}]")
        if not (0.0 <= val <= 0.5):
            raise ThermalInsulationError("candidate thickness must be in [0.0, 0.5]")
        validated_candidates.add(val)

    sorted_candidates = sorted(validated_candidates)
    res_zero = evaluate_pipe_insulation_si(replace(spec, thickness_m=0.0))
    if res_zero.is_dew_margin_ok:
        return 0.0, res_zero

    last_res = res_zero
    for thickness in sorted_candidates:
        if thickness == 0.0:
            continue
        res = evaluate_pipe_insulation_si(replace(spec, thickness_m=thickness))
        last_res = res
        if res.is_dew_margin_ok:
            return thickness, res

    infeasible_issue = ValidationIssue(
        field="thickness_m",
        code="ANTI_SWEAT_INFEASIBLE",
        message="No candidate thickness satisfies the required dew point margin.",
        severity=ValidationSeverity.WARNING,
    )
    return None, replace(last_res, warnings=(*last_res.warnings, infeasible_issue))