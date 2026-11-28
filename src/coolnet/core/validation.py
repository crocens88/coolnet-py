"""Bezstanowa bramka walidacji fizycznej i geometrycznej wejscia w ukladzie SI."""

import math
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

STANDARD_GRAVITY_M_S2: Final[float] = 9.80665
REL_TOLERANCE: Final[float] = 1e-12
MASS_FLOW_ZERO_THRESHOLD_KG_S: Final[float] = 1e-9
LENGTH_TOLERANCE_M: Final[float] = 1e-6
P_ABS_MAX_PA: Final[float] = 50_000_000.0
TEMP_MIN_K: Final[float] = 50.0
TEMP_MAX_K: Final[float] = 600.0
INNER_DIAMETER_MIN_M: Final[float] = 0.0005
INNER_DIAMETER_MAX_M: Final[float] = 1.5
REL_ROUGHNESS_WARN_LIMIT: Final[float] = 0.05
PIPE_LENGTH_WARN_LIMIT_M: Final[float] = 500.0


class ValidationSeverity(StrEnum):
    """Poziom istotnosci wykrytej niezgodnosci walidacyjnej."""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """Pojedynczy wpis diagnostyczny bramki walidacji."""

    field: str
    code: str
    message: str
    severity: ValidationSeverity


class InputValidationError(ValueError):
    """Zbiorczy wyjatek rzucany po wykryciu twardych bledow wejscia SI."""

    def __init__(
        self,
        issues: list[ValidationIssue] | tuple[ValidationIssue, ...],
    ) -> None:
        self.issues: tuple[ValidationIssue, ...] = tuple(issues)
        details = "; ".join(
            f"[{issue.field}] {issue.message}" for issue in self.issues
        )
        msg = f"Wykryto bledy walidacji wejscia SI ({len(self.issues)}): {details}"
        super().__init__(msg)


@dataclass(frozen=True, slots=True)
class PipeSegmentSIInput:
    """Zestaw wielkosci wejsciowych odcinka rurociagu w podstawowych jednostkach SI."""

    p_abs_pa: float
    inner_diameter_m: float
    length_m: float
    elevation_change_m: float = 0.0
    roughness_m: float = 0.0
    mass_flow_kg_s: float = 0.0
    temp_k: float | None = None
    heat_power_w: float | None = None
    zeta_values: tuple[float, ...] = ()
    kv_values: tuple[float, ...] = ()


@dataclass(frozen=True, slots=True)
class ValidatedPipeSegmentSI:
    """Zweryfikowane dane odcinka w SI wraz z lista ostrzezen miekkich."""

    data: PipeSegmentSIInput
    warnings: tuple[ValidationIssue, ...]


def _extract_finite_float(
    value: object,
    field: str,
    errors: list[ValidationIssue],
) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        errors.append(
            ValidationIssue(
                field=field,
                code="invalid_type",
                message="Wartosc musi byc liczba rzeczywista (nie bool).",
                severity=ValidationSeverity.ERROR,
            )
        )
        return None
    val = float(value)
    if not math.isfinite(val):
        errors.append(
            ValidationIssue(
                field=field,
                code="non_finite",
                message=f"Wartosc musi byc skonczona (otrzymano {value}).",
                severity=ValidationSeverity.ERROR,
            )
        )
        return None
    return val


def _check_thermo_fields(
    p_abs_pa: float,
    temp_k: float | None,
    errors: list[ValidationIssue],
) -> None:
    p_val = _extract_finite_float(p_abs_pa, "p_abs_pa", errors)
    if p_val is not None and (p_val <= 0.0 or p_val > P_ABS_MAX_PA):
        errors.append(
            ValidationIssue(
                field="p_abs_pa",
                code="pressure_out_of_bounds",
                message=(
                    f"Cisnienie absolutne {p_val} Pa poza zakresem "
                    f"(0.0, {P_ABS_MAX_PA}] Pa."
                ),
                severity=ValidationSeverity.ERROR,
            )
        )

    if temp_k is not None:
        t_val = _extract_finite_float(temp_k, "temp_k", errors)
        if t_val is not None and (t_val < TEMP_MIN_K or t_val > TEMP_MAX_K):
            errors.append(
                ValidationIssue(
                    field="temp_k",
                    code="temperature_out_of_bounds",
                    message=(
                        f"Temperatura stanu {t_val} K poza zakresem "
                        f"[{TEMP_MIN_K}, {TEMP_MAX_K}] K."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )


def normalize_mass_flow_si(mass_flow_kg_s: float) -> float:
    """Waliduje strumien masy i zeruje wartosci ponizej progu 1e-9 kg/s."""
    errors: list[ValidationIssue] = []
    m_val = _extract_finite_float(mass_flow_kg_s, "mass_flow_kg_s", errors)
    if m_val is not None and m_val < 0.0:
        errors.append(
            ValidationIssue(
                field="mass_flow_kg_s",
                code="negative_mass_flow",
                message=f"Strumien masy nie moze byc ujemny ({m_val} kg/s).",
                severity=ValidationSeverity.ERROR,
            )
        )
    if errors:
        raise InputValidationError(errors)
    assert m_val is not None
    if m_val < MASS_FLOW_ZERO_THRESHOLD_KG_S:
        return 0.0
    return m_val


def validate_thermo_bounds_si(
    p_abs_pa: float,
    temp_k: float | None = None,
) -> None:
    """Sprawdza jednoczesnie dopuszczalne granice cisnienia i temperatury w SI."""
    errors: list[ValidationIssue] = []
    _check_thermo_fields(p_abs_pa, temp_k, errors)
    if errors:
        raise InputValidationError(errors)


def validate_pipe_segment_si(
    segment: PipeSegmentSIInput,
) -> ValidatedPipeSegmentSI:
    """Waliduje wszystkie parametry odcinka w jednym przebiegu."""
    errors: list[ValidationIssue] = []
    warnings: list[ValidationIssue] = []

    _check_thermo_fields(segment.p_abs_pa, segment.temp_k, errors)

    dw_val = _extract_finite_float(
        segment.inner_diameter_m,
        "inner_diameter_m",
        errors,
    )
    dw_valid = False
    if dw_val is not None:
        if dw_val < INNER_DIAMETER_MIN_M or dw_val > INNER_DIAMETER_MAX_M:
            errors.append(
                ValidationIssue(
                    field="inner_diameter_m",
                    code="diameter_out_of_bounds",
                    message=(
                        f"Srednica wewnetrzna {dw_val} m poza zakresem "
                        f"[{INNER_DIAMETER_MIN_M}, {INNER_DIAMETER_MAX_M}] m."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )
        else:
            dw_valid = True

    len_val = _extract_finite_float(segment.length_m, "length_m", errors)
    len_valid = False
    if len_val is not None:
        if len_val < 0.0:
            errors.append(
                ValidationIssue(
                    field="length_m",
                    code="negative_length",
                    message=f"Dlugosc odcinka nie moze byc ujemna ({len_val} m).",
                    severity=ValidationSeverity.ERROR,
                )
            )
        else:
            len_valid = True
            if len_val > PIPE_LENGTH_WARN_LIMIT_M:
                warnings.append(
                    ValidationIssue(
                        field="length_m",
                        code="long_pipe_segment",
                        message=(
                            f"Dlugosc odcinka {len_val} m przekracza "
                            f"{PIPE_LENGTH_WARN_LIMIT_M} m."
                        ),
                        severity=ValidationSeverity.WARNING,
                    )
                )

    dz_val = _extract_finite_float(
        segment.elevation_change_m,
        "elevation_change_m",
        errors,
    )
    if (
        dz_val is not None
        and len_valid
        and len_val is not None
        and abs(dz_val) > len_val + LENGTH_TOLERANCE_M
    ):
        errors.append(
            ValidationIssue(
                field="elevation_change_m",
                code="elevation_exceeds_length",
                message=(
                    f"Zmiana wysokosci |{dz_val}| m przekracza dlugosc rury "
                    f"{len_val} m."
                ),
                severity=ValidationSeverity.ERROR,
            )
        )

    k_val = _extract_finite_float(segment.roughness_m, "roughness_m", errors)
    if k_val is not None:
        if k_val < 0.0:
            errors.append(
                ValidationIssue(
                    field="roughness_m",
                    code="negative_roughness",
                    message=f"Chropowatosc nie moze byc ujemna ({k_val} m).",
                    severity=ValidationSeverity.ERROR,
                )
            )
        elif dw_valid and dw_val is not None:
            if k_val >= 0.5 * dw_val:
                errors.append(
                    ValidationIssue(
                        field="roughness_m",
                        code="roughness_blocks_pipe",
                        message=(
                            f"Chropowatosc {k_val} m musi byc mniejsza niz "
                            f"0.5 * d_w ({0.5 * dw_val} m)."
                        ),
                        severity=ValidationSeverity.ERROR,
                    )
                )
            elif k_val / dw_val > REL_ROUGHNESS_WARN_LIMIT:
                warnings.append(
                    ValidationIssue(
                        field="roughness_m",
                        code="high_relative_roughness",
                        message=(
                            f"Chropowatosc wzgledna k/d_w = {k_val / dw_val:.4f} "
                            f"przekracza prog {REL_ROUGHNESS_WARN_LIMIT}."
                        ),
                        severity=ValidationSeverity.WARNING,
                    )
                )

    m_val = _extract_finite_float(segment.mass_flow_kg_s, "mass_flow_kg_s", errors)
    if m_val is not None and m_val < 0.0:
        errors.append(
            ValidationIssue(
                field="mass_flow_kg_s",
                code="negative_mass_flow",
                message=f"Strumien masy nie moze byc ujemny ({m_val} kg/s).",
                severity=ValidationSeverity.ERROR,
            )
        )

    if segment.heat_power_w is not None:
        q_val = _extract_finite_float(segment.heat_power_w, "heat_power_w", errors)
        if q_val is not None and q_val < 0.0:
            errors.append(
                ValidationIssue(
                    field="heat_power_w",
                    code="negative_heat_power",
                    message=f"Moc cieplna nie moze byc ujemna ({q_val} W).",
                    severity=ValidationSeverity.ERROR,
                )
            )

    for idx, zeta in enumerate(segment.zeta_values):
        field_name = f"zeta_values[{idx}]"
        z_val = _extract_finite_float(zeta, field_name, errors)
        if z_val is not None and z_val < 0.0:
            errors.append(
                ValidationIssue(
                    field=field_name,
                    code="negative_zeta",
                    message=f"Wspolczynnik oporu zeta < 0 ({z_val}).",
                    severity=ValidationSeverity.ERROR,
                )
            )

    for idx, kv in enumerate(segment.kv_values):
        field_name = f"kv_values[{idx}]"
        kv_val = _extract_finite_float(kv, field_name, errors)
        if kv_val is not None and kv_val <= 0.0:
            errors.append(
                ValidationIssue(
                    field=field_name,
                    code="non_positive_kv",
                    message=f"Wspolczynnik przeplywu Kv musi byc > 0 ({kv_val}).",
                    severity=ValidationSeverity.ERROR,
                )
            )

    if errors:
        raise InputValidationError(errors)

    assert m_val is not None
    norm_mass_flow = 0.0 if m_val < MASS_FLOW_ZERO_THRESHOLD_KG_S else m_val
    normalized_data = replace(segment, mass_flow_kg_s=norm_mass_flow)
    return ValidatedPipeSegmentSI(data=normalized_data, warnings=tuple(warnings))