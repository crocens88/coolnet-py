"""Bezstanowe modele katalogowe (materiały, rury, armatura) i migawki projektowe w SI."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from coolnet.core.validation import (
    REL_TOLERANCE,
    ValidationIssue,
    ValidationSeverity,
)


class CatalogError(ValueError):
    """Bazowy wyjątek domenowy warstwy katalogowej."""


class ChemicalIncompatibilityError(CatalogError):
    """Wyjątek blokujący niedopuszczalne połączenie materiału z czynnikiem."""


class CatalogSource(StrEnum):
    """Źródło pochodzenia pozycji katalogowej."""

    FACTORY = "factory"
    USER = "user"


class LossModelType(StrEnum):
    """Model obliczeniowy oporów miejscowych armatury i kształtek."""

    ZETA = "zeta"
    LEQ_OVER_D = "leq_over_d"
    LEQ_M = "leq_m"
    K_FT = "k_ft"
    KV = "kv"


_AMMONIA_TOKENS: frozenset[str] = frozenset({"R717", "NH3", "AMMONIA"})


def _require_non_empty_str(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CatalogError(f"Pole {field} musi być niepustym tekstem.")
    return value


def _require_finite_number(
    value: object,
    field: str,
    *,
    strictly_positive: bool = False,
    non_negative: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CatalogError(f"Pole {field} musi być liczbą rzeczywistą, otrzymano: {value!r}")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise CatalogError(f"Pole {field} musi być wartością skończoną, otrzymano: {value!r}")
    if strictly_positive and numeric <= 0.0:
        raise CatalogError(f"Pole {field} musi być większe od zera, otrzymano: {numeric}")
    if non_negative and numeric < 0.0:
        raise CatalogError(f"Pole {field} musi być nieujemne, otrzymano: {numeric}")
    return numeric


def _validate_incompatible_fluids(fluids: object) -> None:
    if not isinstance(fluids, tuple):
        raise CatalogError("Pole incompatible_fluids musi być krotką napisów.")
    for item in fluids:
        _require_non_empty_str(item, "incompatible_fluids")


def _validate_loss_parameter(model_type: object, parameter_value: object) -> None:
    if not isinstance(model_type, LossModelType):
        raise CatalogError(f"Nieprawidłowy model oporów: {model_type!r}")
    if model_type is LossModelType.KV:
        _require_finite_number(parameter_value, "parameter_value", strictly_positive=True)
    else:
        _require_finite_number(parameter_value, "parameter_value", non_negative=True)


@dataclass(frozen=True, slots=True)
class MaterialSpecSI:
    """Katalogowa specyfikacja materiału rury w SI."""

    material_id: str
    name: str
    standard: str
    roughness_m: float
    density_kg_m3: float
    incompatible_fluids: tuple[str, ...] = ()
    source: CatalogSource = CatalogSource.FACTORY

    def __post_init__(self) -> None:
        _require_non_empty_str(self.material_id, "material_id")
        _require_non_empty_str(self.name, "name")
        if not isinstance(self.standard, str):
            raise CatalogError("Pole standard musi być tekstem.")
        _require_finite_number(self.roughness_m, "roughness_m", non_negative=True)
        _require_finite_number(self.density_kg_m3, "density_kg_m3", strictly_positive=True)
        _validate_incompatible_fluids(self.incompatible_fluids)
        if not isinstance(self.source, CatalogSource):
            raise CatalogError(f"Nieprawidłowe źródło katalogowe: {self.source!r}")


@dataclass(frozen=True, slots=True)
class PipeSpecSI:
    """Katalogowa specyfikacja pojedynczej rury w SI."""

    pipe_id: str
    material_id: str
    label: str
    outer_diameter_m: float
    wall_thickness_m: float
    max_pressure_pa: float
    source: CatalogSource = CatalogSource.FACTORY

    def __post_init__(self) -> None:
        _require_non_empty_str(self.pipe_id, "pipe_id")
        _require_non_empty_str(self.material_id, "material_id")
        _require_non_empty_str(self.label, "label")
        d_out = _require_finite_number(
            self.outer_diameter_m, "outer_diameter_m", strictly_positive=True
        )
        wall = _require_finite_number(
            self.wall_thickness_m, "wall_thickness_m", strictly_positive=True
        )
        _require_finite_number(self.max_pressure_pa, "max_pressure_pa", strictly_positive=True)
        if 2.0 * wall >= d_out:
            raise CatalogError(
                "Niefizyczna geometria rury: 2 * wall_thickness_m >= outer_diameter_m."
            )
        if not isinstance(self.source, CatalogSource):
            raise CatalogError(f"Nieprawidłowe źródło katalogowe: {self.source!r}")

    @property
    def inner_diameter_m(self) -> float:
        return self.outer_diameter_m - 2.0 * self.wall_thickness_m

    @property
    def cross_section_area_m2(self) -> float:
        return (math.pi * self.inner_diameter_m**2) / 4.0

    @property
    def unit_volume_m3_per_m(self) -> float:
        return self.cross_section_area_m2 * 1.0


@dataclass(frozen=True, slots=True)
class FittingSpecSI:
    """Katalogowa specyfikacja kształtki lub armatury w SI."""

    fitting_id: str
    name: str
    category: str
    model_type: LossModelType
    parameter_value: float
    source: CatalogSource = CatalogSource.FACTORY

    def __post_init__(self) -> None:
        _require_non_empty_str(self.fitting_id, "fitting_id")
        _require_non_empty_str(self.name, "name")
        _require_non_empty_str(self.category, "category")
        _validate_loss_parameter(self.model_type, self.parameter_value)
        if not isinstance(self.source, CatalogSource):
            raise CatalogError(f"Nieprawidłowe źródło katalogowe: {self.source!r}")


@dataclass(frozen=True, slots=True)
class PipeSnapshotSI:
    """Samowystarczalna migawka parametrów rury i materiału zapisywana w projekcie (SI)."""

    pipe_id: str
    material_id: str
    material_name: str
    label: str
    outer_diameter_m: float
    wall_thickness_m: float
    inner_diameter_m: float
    roughness_m: float
    material_density_kg_m3: float
    max_pressure_pa: float
    incompatible_fluids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_non_empty_str(self.pipe_id, "pipe_id")
        _require_non_empty_str(self.material_id, "material_id")
        _require_non_empty_str(self.material_name, "material_name")
        _require_non_empty_str(self.label, "label")
        d_out = _require_finite_number(
            self.outer_diameter_m, "outer_diameter_m", strictly_positive=True
        )
        wall = _require_finite_number(
            self.wall_thickness_m, "wall_thickness_m", strictly_positive=True
        )
        d_in = _require_finite_number(
            self.inner_diameter_m, "inner_diameter_m", strictly_positive=True
        )
        if 2.0 * wall >= d_out:
            raise CatalogError(
                "Niefizyczna geometria migawki: 2 * wall_thickness_m >= outer_diameter_m."
            )
        expected_d_in = d_out - 2.0 * wall
        if not math.isclose(d_in, expected_d_in, rel_tol=1e-9, abs_tol=REL_TOLERANCE):
            raise CatalogError(
                f"Niespójna średnica wewnętrzna migawki: {d_in} != {expected_d_in}."
            )
        _require_finite_number(self.roughness_m, "roughness_m", non_negative=True)
        _require_finite_number(
            self.material_density_kg_m3, "material_density_kg_m3", strictly_positive=True
        )
        _require_finite_number(self.max_pressure_pa, "max_pressure_pa", strictly_positive=True)
        _validate_incompatible_fluids(self.incompatible_fluids)

    @property
    def cross_section_area_m2(self) -> float:
        return (math.pi * self.inner_diameter_m**2) / 4.0

    @property
    def unit_volume_m3_per_m(self) -> float:
        return self.cross_section_area_m2

    @property
    def relative_roughness(self) -> float:
        return self.roughness_m / self.inner_diameter_m


@dataclass(frozen=True, slots=True)
class FittingSnapshotSI:
    """Samowystarczalna migawka parametrów armatury zapisywana w projekcie (SI)."""

    fitting_id: str
    name: str
    category: str
    model_type: LossModelType
    parameter_value: float

    def __post_init__(self) -> None:
        _require_non_empty_str(self.fitting_id, "fitting_id")
        _require_non_empty_str(self.name, "name")
        _require_non_empty_str(self.category, "category")
        _validate_loss_parameter(self.model_type, self.parameter_value)


def relative_roughness_si(pipe: PipeSpecSI, material: MaterialSpecSI) -> float:
    """Wyznacza bezwymiarową chropowatość względną rury eps_r = k / d_w."""
    if pipe.material_id != material.material_id:
        raise CatalogError(
            f"Niezgodny material_id: rura ma {pipe.material_id!r}, "
            f"materiał ma {material.material_id!r}."
        )
    return material.roughness_m / pipe.inner_diameter_m


def normalize_fluid_token(fluid_name: str) -> str:
    """Normalizuje oznaczenie czynnika i ujednolica synonimy amoniaku do 'R717'."""
    raw = _require_non_empty_str(fluid_name, "fluid_name")
    token = "".join(ch for ch in raw.upper() if not ch.isspace() and ch not in {"-", "_"})
    if not token:
        raise CatalogError(f"Nieprawidłowe oznaczenie czynnika: {fluid_name!r}")
    return "R717" if token in _AMMONIA_TOKENS else token


def check_material_compatibility(
    incompatible_fluids: tuple[str, ...],
    fluid_name: str,
    material_name: str = "",
) -> None:
    """Blokuje niekompatybilne chemicznie połączenie materiału z czynnikiem."""
    _validate_incompatible_fluids(incompatible_fluids)
    fluid_token = normalize_fluid_token(fluid_name)
    blocked = {normalize_fluid_token(item) for item in incompatible_fluids}
    if fluid_token in blocked:
        mat_desc = (
            f"materiału '{material_name}'" if material_name.strip() else "wybranego materiału"
        )
        raise ChemicalIncompatibilityError(
            f"Błąd bezpieczeństwa chemicznego: czynnik '{fluid_name}' ({fluid_token}) "
            f"jest niekompatybilny z {mat_desc}."
        )


def check_pipe_pressure_limit(
    max_pressure_pa: float,
    operating_pressure_pa: float,
    pipe_label: str = "",
) -> ValidationIssue | None:
    """Sprawdza, czy ciśnienie robocze nie przekracza dopuszczalnego ciśnienia rury."""
    p_max = _require_finite_number(max_pressure_pa, "max_pressure_pa", strictly_positive=True)
    p_op = _require_finite_number(
        operating_pressure_pa, "operating_pressure_pa", strictly_positive=True
    )
    if p_op > p_max:
        label_info = f" dla rury '{pipe_label}'" if pipe_label.strip() else ""
        return ValidationIssue(
            field="p_abs_pa",
            code="PIPE_PRESSURE_LIMIT_EXCEEDED",
            message=(
                f"Ciśnienie robocze {p_op:.1f} Pa przekracza dopuszczalne "
                f"{p_max:.1f} Pa{label_info}."
            ),
            severity=ValidationSeverity.ERROR,
        )
    return None


def create_pipe_snapshot(pipe: PipeSpecSI, material: MaterialSpecSI) -> PipeSnapshotSI:
    """Tworzy samowystarczalną migawkę rury połączonej z materiałem."""
    if pipe.material_id != material.material_id:
        raise CatalogError(
            f"Niezgodny material_id przy tworzeniu migawki: "
            f"{pipe.material_id!r} != {material.material_id!r}."
        )
    return PipeSnapshotSI(
        pipe_id=pipe.pipe_id,
        material_id=material.material_id,
        material_name=material.name,
        label=pipe.label,
        outer_diameter_m=pipe.outer_diameter_m,
        wall_thickness_m=pipe.wall_thickness_m,
        inner_diameter_m=pipe.inner_diameter_m,
        roughness_m=material.roughness_m,
        material_density_kg_m3=material.density_kg_m3,
        max_pressure_pa=pipe.max_pressure_pa,
        incompatible_fluids=material.incompatible_fluids,
    )


def create_fitting_snapshot(fitting: FittingSpecSI) -> FittingSnapshotSI:
    """Tworzy samowystarczalną migawkę armatury lub kształtki."""
    return FittingSnapshotSI(
        fitting_id=fitting.fitting_id,
        name=fitting.name,
        category=fitting.category,
        model_type=fitting.model_type,
        parameter_value=fitting.parameter_value,
    )


def pipe_snapshot_to_dict(snapshot: PipeSnapshotSI) -> dict[str, Any]:
    """Serializuje migawkę rury do słownika zgodnego z JSON."""
    return {
        "pipe_id": snapshot.pipe_id,
        "material_id": snapshot.material_id,
        "material_name": snapshot.material_name,
        "label": snapshot.label,
        "outer_diameter_m": snapshot.outer_diameter_m,
        "wall_thickness_m": snapshot.wall_thickness_m,
        "inner_diameter_m": snapshot.inner_diameter_m,
        "roughness_m": snapshot.roughness_m,
        "material_density_kg_m3": snapshot.material_density_kg_m3,
        "max_pressure_pa": snapshot.max_pressure_pa,
        "incompatible_fluids": list(snapshot.incompatible_fluids),
    }


def pipe_snapshot_from_dict(payload: Mapping[str, Any]) -> PipeSnapshotSI:
    """Odtwarza i waliduje migawkę rury ze słownika."""
    if not isinstance(payload, Mapping):
        raise CatalogError("Payload migawki rury musi być słownikiem.")
    try:
        raw_inc = payload.get("incompatible_fluids", ())
        if isinstance(raw_inc, (str, bytes)) or not isinstance(raw_inc, Sequence):
            raise CatalogError("Pole incompatible_fluids musi być listą napisów.")
        incompatible = tuple(raw_inc)
        return PipeSnapshotSI(
            pipe_id=payload["pipe_id"],
            material_id=payload["material_id"],
            material_name=payload["material_name"],
            label=payload["label"],
            outer_diameter_m=payload["outer_diameter_m"],
            wall_thickness_m=payload["wall_thickness_m"],
            inner_diameter_m=payload["inner_diameter_m"],
            roughness_m=payload["roughness_m"],
            material_density_kg_m3=payload["material_density_kg_m3"],
            max_pressure_pa=payload["max_pressure_pa"],
            incompatible_fluids=incompatible,
        )
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, CatalogError):
            raise
        raise CatalogError(f"Błąd deserializacji migawki rury: {exc}") from exc


def fitting_snapshot_to_dict(snapshot: FittingSnapshotSI) -> dict[str, Any]:
    """Serializuje migawkę armatury do słownika zgodnego z JSON."""
    return {
        "fitting_id": snapshot.fitting_id,
        "name": snapshot.name,
        "category": snapshot.category,
        "model_type": snapshot.model_type.value,
        "parameter_value": snapshot.parameter_value,
    }


def fitting_snapshot_from_dict(payload: Mapping[str, Any]) -> FittingSnapshotSI:
    """Odtwarza i waliduje migawkę armatury ze słownika."""
    if not isinstance(payload, Mapping):
        raise CatalogError("Payload migawki armatury musi być słownikiem.")
    try:
        raw_model = payload["model_type"]
        if not isinstance(raw_model, str):
            raise CatalogError(f"Nieprawidłowy typ pola model_type: {raw_model!r}")
        return FittingSnapshotSI(
            fitting_id=payload["fitting_id"],
            name=payload["name"],
            category=payload["category"],
            model_type=LossModelType(raw_model),
            parameter_value=payload["parameter_value"],
        )
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, CatalogError):
            raise
        raise CatalogError(f"Błąd deserializacji migawki armatury: {exc}") from exc