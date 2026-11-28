"""Stateless SI local hydraulic loss calculations for catalog fittings and valves."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from coolnet.catalog.models import (
    CatalogError,
    FittingSnapshotSI,
    FittingSpecSI,
    LossModelType,
    fitting_snapshot_from_dict,
    fitting_snapshot_to_dict,
)
from coolnet.core.validation import (
    MASS_FLOW_ZERO_THRESHOLD_KG_S,
    ValidationIssue,
    ValidationSeverity,
)

CRANE_MIN_ROUGHNESS_M: Final[float] = 1e-7
KV_DELTA_P_FACTOR_SI: Final[float] = 1.296e9
KV_ZETA_FACTOR_SI: Final[float] = 2.592e9
KV_COMPRESSIBILITY_WARN_RATIO: Final[float] = 0.10


@dataclass(frozen=True, slots=True)
class InstalledFittingSI:
    """Single fitting or valve position installed on a pipe segment."""

    fitting: FittingSnapshotSI
    count: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.fitting, FittingSnapshotSI):
            raise CatalogError("InstalledFittingSI.fitting must be a FittingSnapshotSI.")
        if isinstance(self.count, bool) or not isinstance(self.count, int) or self.count < 1:
            raise CatalogError("InstalledFittingSI.count must be an integer >= 1.")


@dataclass(frozen=True, slots=True)
class FittingLossItemResultSI:
    """Calculated local loss result for a single installed fitting position."""

    fitting_id: str
    name: str
    model_type: LossModelType
    count: int
    zeta_unit: float
    zeta_total: float
    delta_p_unit_pa: float
    delta_p_total_pa: float


@dataclass(frozen=True, slots=True)
class LocalLossesResultSI:
    """Aggregated local hydraulic losses for all fittings on a pipe segment."""

    items: tuple[FittingLossItemResultSI, ...]
    zeta_sum: float
    delta_p_miejsc_pa: float
    warnings: tuple[ValidationIssue, ...] = ()


def _validate_finite_float(
    value: Any,
    name: str,
    *,
    strictly_positive: bool = False,
    non_negative: bool = False,
) -> float:
    """Validate that a numeric input is a finite, non-boolean float within bounds."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CatalogError(f"Parameter '{name}' must be a real number, got {type(value).__name__}.")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise CatalogError(f"Parameter '{name}' must be finite, got {value!r}.")
    if strictly_positive and numeric <= 0.0:
        raise CatalogError(f"Parameter '{name}' must be > 0, got {numeric}.")
    if non_negative and numeric < 0.0:
        raise CatalogError(f"Parameter '{name}' must be >= 0, got {numeric}.")
    return numeric


def crane_turbulent_friction_factor(inner_diameter_m: float, roughness_m: float) -> float:
    """Compute Crane TP-410 fully turbulent friction factor lambda_T."""
    d_w = _validate_finite_float(inner_diameter_m, "inner_diameter_m", strictly_positive=True)
    roughness = _validate_finite_float(roughness_m, "roughness_m", non_negative=True)
    k_eff = max(roughness, CRANE_MIN_ROUGHNESS_M)
    if k_eff >= 3.7 * d_w:
        raise CatalogError(
            f"Effective roughness k_eff={k_eff} m must be < 3.7 * inner_diameter_m ({3.7 * d_w} m)."
        )
    denom = -2.0 * math.log10((k_eff / d_w) / 3.7)
    return 1.0 / (denom * denom)


def effective_zeta_si(
    fitting: FittingSnapshotSI | FittingSpecSI,
    inner_diameter_m: float,
    roughness_m: float = 0.0,
    friction_factor: float | None = None,
) -> float:
    """Compute effective local loss coefficient zeta_unit referenced to inner_diameter_m."""
    if not isinstance(fitting, (FittingSnapshotSI, FittingSpecSI)):
        raise CatalogError("fitting must be a FittingSnapshotSI or FittingSpecSI.")
    d_w = _validate_finite_float(inner_diameter_m, "inner_diameter_m", strictly_positive=True)
    roughness = _validate_finite_float(roughness_m, "roughness_m", non_negative=True)

    ff: float | None = None
    if friction_factor is not None:
        ff = _validate_finite_float(friction_factor, "friction_factor", non_negative=True)

    param = _validate_finite_float(fitting.parameter_value, "parameter_value", non_negative=True)
    model = fitting.model_type

    if model == LossModelType.ZETA:
        return param
    if model == LossModelType.LEQ_OVER_D:
        if ff is None:
            raise CatalogError("friction_factor is required for LEQ_OVER_D model.")
        return ff * param
    if model == LossModelType.LEQ_M:
        if ff is None:
            raise CatalogError("friction_factor is required for LEQ_M model.")
        return ff * (param / d_w)
    if model == LossModelType.K_FT:
        return param * crane_turbulent_friction_factor(d_w, roughness)
    if model == LossModelType.KV:
        if param <= 0.0:
            raise CatalogError(f"Kv parameter_value must be > 0, got {param}.")
        area = (math.pi * d_w * d_w) / 4.0
        return (KV_ZETA_FACTOR_SI * (area * area)) / (param * param)
    raise CatalogError(f"Unsupported loss model type: {model!r}.")


def evaluate_local_losses_si(
    fittings: Sequence[InstalledFittingSI],
    inner_diameter_m: float,
    rho_kg_m3: float,
    mass_flow_kg_s: float,
    roughness_m: float = 0.0,
    friction_factor: float | None = None,
    inlet_pressure_pa: float | None = None,
    is_compressible: bool = False,
) -> LocalLossesResultSI:
    """Evaluate local hydraulic losses in SI units for all fittings on a segment."""
    if isinstance(fittings, (str, bytes)) or not isinstance(fittings, Sequence):
        raise CatalogError("fittings must be a sequence of InstalledFittingSI.")
    for item in fittings:
        if not isinstance(item, InstalledFittingSI):
            raise CatalogError("All elements of fittings must be InstalledFittingSI instances.")

    d_w = _validate_finite_float(inner_diameter_m, "inner_diameter_m", strictly_positive=True)
    rho = _validate_finite_float(rho_kg_m3, "rho_kg_m3", strictly_positive=True)
    m_dot = _validate_finite_float(mass_flow_kg_s, "mass_flow_kg_s", non_negative=True)
    roughness = _validate_finite_float(roughness_m, "roughness_m", non_negative=True)
    if not isinstance(is_compressible, bool):
        raise CatalogError("is_compressible must be a bool.")

    p_in: float | None = None
    if inlet_pressure_pa is not None:
        p_in = _validate_finite_float(inlet_pressure_pa, "inlet_pressure_pa", strictly_positive=True)

    ff: float | None = None
    if friction_factor is not None:
        ff = _validate_finite_float(friction_factor, "friction_factor", non_negative=True)

    is_stagnant = m_dot <= MASS_FLOW_ZERO_THRESHOLD_KG_S
    if not is_stagnant and any(
        item.fitting.model_type in (LossModelType.LEQ_OVER_D, LossModelType.LEQ_M)
        for item in fittings
    ):
        if ff is None or ff <= 0.0:
            raise CatalogError(
                "Active flow with LEQ_OVER_D or LEQ_M requires friction_factor > 0."
            )

    area = (math.pi * d_w * d_w) / 4.0
    dyn_pressure_factor = (m_dot * m_dot) / (2.0 * rho * area * area)

    results: list[FittingLossItemResultSI] = []
    warnings: list[ValidationIssue] = []
    zeta_sum = 0.0
    delta_p_sum = 0.0

    for item in fittings:
        spec = item.fitting
        eff_ff = 0.0 if (is_stagnant and ff is None) else ff
        zeta_unit = effective_zeta_si(spec, d_w, roughness_m=roughness, friction_factor=eff_ff)
        zeta_total = item.count * zeta_unit

        if is_stagnant:
            delta_p_unit = 0.0
        elif spec.model_type == LossModelType.KV:
            kv = spec.parameter_value
            delta_p_unit = (KV_DELTA_P_FACTOR_SI * (m_dot * m_dot)) / (rho * kv * kv)
        else:
            delta_p_unit = zeta_unit * dyn_pressure_factor

        delta_p_total = item.count * delta_p_unit
        zeta_sum += zeta_total
        delta_p_sum += delta_p_total

        if (
            not is_stagnant
            and spec.model_type == LossModelType.KV
            and is_compressible
            and p_in is not None
            and (delta_p_total / p_in) > KV_COMPRESSIBILITY_WARN_RATIO
        ):
            ratio_pct = (delta_p_total / p_in) * 100.0
            warnings.append(
                ValidationIssue(
                    field="kv",
                    code="KV_COMPRESSIBILITY_LIMIT_EXCEEDED",
                    message=(
                        f"Valve '{spec.name}' ({spec.fitting_id}) pressure drop ratio "
                        f"{ratio_pct:.1f}% exceeds {KV_COMPRESSIBILITY_WARN_RATIO * 100:.0f}% "
                        "compressibility limit for Kv model."
                    ),
                    severity=ValidationSeverity.WARNING,
                )
            )

        results.append(
            FittingLossItemResultSI(
                fitting_id=spec.fitting_id,
                name=spec.name,
                model_type=spec.model_type,
                count=item.count,
                zeta_unit=zeta_unit,
                zeta_total=zeta_total,
                delta_p_unit_pa=delta_p_unit,
                delta_p_total_pa=delta_p_total,
            )
        )

    return LocalLossesResultSI(
        items=tuple(results),
        zeta_sum=zeta_sum,
        delta_p_miejsc_pa=0.0 if is_stagnant else delta_p_sum,
        warnings=tuple(warnings),
    )


def installed_fitting_to_dict(item: InstalledFittingSI) -> dict[str, Any]:
    """Serialize InstalledFittingSI to a JSON-compatible dictionary."""
    if not isinstance(item, InstalledFittingSI):
        raise CatalogError("item must be an InstalledFittingSI instance.")
    return {
        "fitting": fitting_snapshot_to_dict(item.fitting),
        "count": item.count,
    }


def installed_fitting_from_dict(payload: Mapping[str, Any]) -> InstalledFittingSI:
    """Deserialize InstalledFittingSI from a dictionary payload."""
    if not isinstance(payload, Mapping):
        raise CatalogError("InstalledFittingSI payload must be a mapping.")
    try:
        raw_fitting = payload["fitting"]
        if not isinstance(raw_fitting, Mapping):
            raise CatalogError("Field 'fitting' must be a mapping.")
        fitting = fitting_snapshot_from_dict(raw_fitting)
        count = payload["count"]
        return InstalledFittingSI(fitting=fitting, count=count)
    except (KeyError, TypeError, ValueError) as exc:
        raise CatalogError(f"Invalid InstalledFittingSI payload: {exc}") from exc