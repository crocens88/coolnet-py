"""Headless BOM, GWP/CO2e, price catalog, and CAPEX/OPEX pipe comparison helpers."""

# Patch 1: Removed invalid CalculationDirection import from network_topology (relying on
# PipeSegmentRunInputSI default FORWARD direction) and formatted imports for ruff I001.

from __future__ import annotations

import csv
import json
import math
import os
import tempfile
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import LossModelType, PipeSnapshotSI, normalize_fluid_token
from coolnet.core.pipe_solver import (
    BoundaryStateInputSI,
    PipeSegmentRunInputSI,
    PipeSegmentRunResultSI,
    SecondaryFluidSpecSI,
    solve_pipe_segment_si,
)
from coolnet.core.refrigeration_diag import (
    PipelineZone,
    SegmentDiagnosticsResultSI,
    evaluate_pipe_segment_diagnostics_si,
)
from coolnet.project.element_params import EdgeHeatGainMode
from coolnet.project.models import CoolNetProjectSI, ProjectEdgeSI, ProjectZoneSI
from coolnet.project.runner import (
    ProjectCalculationReportSI,
    ZoneCalculationReportSI,
    ZoneRunStatus,
)

BOM_CEIL_EPS: Final[float] = 1e-12
DIAMETER_DIFF_TOL_M: Final[float] = 1e-6
DEFAULT_PRICE_CATALOG_REL_PATH: Final[str] = "data/price_catalog.json"
_FALLBACK_MATERIAL_PRICE_PER_KG: Final[float] = 40.0
_FORMULA_PREFIXES: Final[tuple[str, ...]] = ("=", "+", "-", "@", "\t", "\r")


class BomOpexError(ValueError):
    """Domain error raised for invalid BOM spare factors, price catalog, or OPEX inputs."""


def _build_default_gwp_map() -> dict[str, float]:
    raw = {
        "R134A": 1430.0,
        "R404A": 3922.0,
        "R407A": 2107.0,
        "R407C": 1774.0,
        "R407F": 1825.0,
        "R410A": 2088.0,
        "R448A": 1387.0,
        "R449A": 1397.0,
        "R452A": 2140.0,
        "R454B": 466.0,
        "R454C": 148.0,
        "R507A": 3985.0,
        "R513A": 631.0,
        "R32": 675.0,
        "R290": 3.0,
        "R600A": 3.0,
        "R717": 0.0,
        "R744": 1.0,
        "R1234YF": 4.0,
        "R1234ZE(E)": 7.0,
        "WATER": 0.0,
        "MEG": 0.0,
        "MPG": 0.0,
    }
    out: dict[str, float] = {}
    for key, val in raw.items():
        out[key] = val
        try:
            out[normalize_fluid_token(key)] = val
        except ValueError:
            continue
    return out


DEFAULT_FLUID_GWP_100: Final[dict[str, float]] = _build_default_gwp_map()


def _require_finite(value: object, name: str, *, allow_zero: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BomOpexError(f"{name} must be a finite number.")
    fval = float(value)
    if not math.isfinite(fval):
        raise BomOpexError(f"{name} must be finite.")
    if allow_zero and fval < 0.0:
        raise BomOpexError(f"{name} must be >= 0.")
    if not allow_zero and fval <= 0.0:
        raise BomOpexError(f"{name} must be > 0.")
    return fval


def _validate_pairs(
    pairs: tuple[tuple[str, float], ...],
    field_name: str,
) -> None:
    for item in pairs:
        if len(item) != 2 or not isinstance(item[0], str) or not item[0].strip():
            raise BomOpexError(f"Invalid key in {field_name}.")
        _require_finite(item[1], f"{field_name}[{item[0]}]", allow_zero=True)


def get_fluid_gwp(fluid_name: str | None) -> float:
    """Return 100-year GWP for a refrigerant token or 0.0 for unknown/secondary fluids."""
    if fluid_name is None or not isinstance(fluid_name, str) or not fluid_name.strip():
        return 0.0
    upper = fluid_name.strip().upper()
    if upper in DEFAULT_FLUID_GWP_100:
        return DEFAULT_FLUID_GWP_100[upper]
    try:
        token = normalize_fluid_token(fluid_name)
    except ValueError:
        return 0.0
    return DEFAULT_FLUID_GWP_100.get(token, 0.0)


@dataclass(frozen=True, slots=True)
class PriceCatalog:
    currency: str = "PLN"
    pipe_price_per_m: tuple[tuple[str, float], ...] = ()
    material_fallback_price_per_kg: tuple[tuple[str, float], ...] = (
        ("cu_dhp", 62.0),
        ("cufe2p_k65", 78.0),
        ("steel_carbon", 14.0),
        ("steel_stainless", 34.0),
        ("ppr", 18.0),
        ("pe100", 16.0),
    )
    insulation_base_price_per_m: float = 12.0
    insulation_slope_pln_per_m_per_m_od: float = 380.0
    fitting_default_price_pcs: float = 35.0
    fitting_price_pcs: tuple[tuple[str, float], ...] = ()
    fluid_price_per_kg: tuple[tuple[str, float], ...] = ()
    default_fluid_price_per_kg: float = 85.0
    electricity_price_per_kwh: float = 0.85
    operating_hours_per_year: float = 4000.0
    cop_penalty_per_k: float = 0.03
    pump_efficiency: float = 0.65

    def __post_init__(self) -> None:
        if not isinstance(self.currency, str) or not self.currency.strip():
            raise BomOpexError("currency must be a non-empty string.")
        _validate_pairs(self.pipe_price_per_m, "pipe_price_per_m")
        _validate_pairs(
            self.material_fallback_price_per_kg,
            "material_fallback_price_per_kg",
        )
        _validate_pairs(self.fitting_price_pcs, "fitting_price_pcs")
        _validate_pairs(self.fluid_price_per_kg, "fluid_price_per_kg")
        _require_finite(self.insulation_base_price_per_m, "insulation_base_price_per_m")
        _require_finite(
            self.insulation_slope_pln_per_m_per_m_od,
            "insulation_slope_pln_per_m_per_m_od",
        )
        _require_finite(self.fitting_default_price_pcs, "fitting_default_price_pcs")
        _require_finite(self.default_fluid_price_per_kg, "default_fluid_price_per_kg")
        _require_finite(self.electricity_price_per_kwh, "electricity_price_per_kwh")
        _require_finite(self.operating_hours_per_year, "operating_hours_per_year")
        _require_finite(self.cop_penalty_per_k, "cop_penalty_per_k")
        eff = _require_finite(self.pump_efficiency, "pump_efficiency", allow_zero=False)
        if eff > 1.0:
            raise BomOpexError("pump_efficiency must be <= 1.0.")


def default_price_catalog() -> PriceCatalog:
    """Return factory-default editable unit price catalog."""
    return PriceCatalog(
        fluid_price_per_kg=(
            ("R134A", 95.0),
            ("R404A", 160.0),
            ("R407C", 110.0),
            ("R410A", 120.0),
            ("R448A", 145.0),
            ("R449A", 145.0),
            ("R290", 65.0),
            ("R717", 22.0),
            ("R744", 18.0),
        ),
    )


def _pipe_wall_mass_per_m_kg(pipe: PipeSnapshotSI) -> float:
    od = pipe.outer_diameter_m
    id_m = pipe.inner_diameter_m
    wall_area_m2 = (math.pi / 4.0) * max(0.0, od * od - id_m * id_m)
    return pipe.material_density_kg_m3 * wall_area_m2


def pipe_unit_price_per_m(catalog: PriceCatalog, pipe: PipeSnapshotSI) -> float:
    """Compute unit pipe price per meter using explicit ID override or material mass."""
    explicit = dict(catalog.pipe_price_per_m)
    if pipe.pipe_id in explicit:
        return explicit[pipe.pipe_id]
    mat_prices = dict(catalog.material_fallback_price_per_kg)
    kg_price = mat_prices.get(pipe.material_id, _FALLBACK_MATERIAL_PRICE_PER_KG)
    return _pipe_wall_mass_per_m_kg(pipe) * kg_price


def insulation_unit_price_per_m(catalog: PriceCatalog, outer_diameter_m: float) -> float:
    """Compute linear insulation unit price per meter for a given outer diameter."""
    od = _require_finite(outer_diameter_m, "outer_diameter_m", allow_zero=True)
    return (
        catalog.insulation_base_price_per_m
        + catalog.insulation_slope_pln_per_m_per_m_od * od
    )


def _fluid_unit_price_per_kg(catalog: PriceCatalog, fluid_name: str | None) -> float:
    if not fluid_name:
        return catalog.default_fluid_price_per_kg
    price_map: dict[str, float] = {}
    for key, val in catalog.fluid_price_per_kg:
        price_map[key.strip().upper()] = val
        try:
            price_map[normalize_fluid_token(key)] = val
        except ValueError:
            continue
    upper = fluid_name.strip().upper()
    if upper in price_map:
        return price_map[upper]
    try:
        norm = normalize_fluid_token(fluid_name)
    except ValueError:
        return catalog.default_fluid_price_per_kg
    return price_map.get(norm, catalog.default_fluid_price_per_kg)


def _pairs_from_json(raw: object, field_name: str) -> tuple[tuple[str, float], ...]:
    if isinstance(raw, dict):
        return tuple((str(k), _require_finite(v, field_name)) for k, v in raw.items())
    if isinstance(raw, list):
        out: list[tuple[str, float]] = []
        for entry in raw:
            if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                raise BomOpexError(f"Malformed pair entry in {field_name}.")
            out.append((str(entry[0]), _require_finite(entry[1], field_name)))
        return tuple(out)
    raise BomOpexError(f"Field {field_name} must be a mapping or pair list.")


def save_price_catalog_json(
    catalog: PriceCatalog,
    path: Path | str = DEFAULT_PRICE_CATALOG_REL_PATH,
) -> Path:
    """Atomically write PriceCatalog to a UTF-8 JSON file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "currency": catalog.currency,
        "pipe_price_per_m": dict(catalog.pipe_price_per_m),
        "material_fallback_price_per_kg": dict(catalog.material_fallback_price_per_kg),
        "insulation_base_price_per_m": catalog.insulation_base_price_per_m,
        "insulation_slope_pln_per_m_per_m_od": catalog.insulation_slope_pln_per_m_per_m_od,
        "fitting_default_price_pcs": catalog.fitting_default_price_pcs,
        "fitting_price_pcs": dict(catalog.fitting_price_pcs),
        "fluid_price_per_kg": dict(catalog.fluid_price_per_kg),
        "default_fluid_price_per_kg": catalog.default_fluid_price_per_kg,
        "electricity_price_per_kwh": catalog.electricity_price_per_kwh,
        "operating_hours_per_year": catalog.operating_hours_per_year,
        "cop_penalty_per_k": catalog.cop_penalty_per_k,
        "pump_efficiency": catalog.pump_efficiency,
    }
    tmp_fd, tmp_name = tempfile.mkstemp(
        prefix=".price_cat_",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=True)
            handle.write("\n")
        os.replace(tmp_path, target)
    except OSError as exc:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise BomOpexError(f"Failed to write price catalog JSON: {exc}") from exc
    return target


def load_price_catalog_json(
    path: Path | str = DEFAULT_PRICE_CATALOG_REL_PATH,
    *,
    missing_ok: bool = True,
) -> PriceCatalog:
    """Load PriceCatalog from UTF-8 JSON or return factory defaults if missing_ok."""
    target = Path(path)
    if not target.exists():
        if missing_ok:
            return default_price_catalog()
        raise BomOpexError(f"Price catalog JSON file not found: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BomOpexError(f"Invalid price catalog JSON in {target}: {exc}") from exc
    if not isinstance(data, dict):
        raise BomOpexError("Price catalog JSON root must be an object.")
    defaults = default_price_catalog()
    return PriceCatalog(
        currency=str(data.get("currency", defaults.currency)),
        pipe_price_per_m=_pairs_from_json(
            data.get("pipe_price_per_m", dict(defaults.pipe_price_per_m)),
            "pipe_price_per_m",
        ),
        material_fallback_price_per_kg=_pairs_from_json(
            data.get(
                "material_fallback_price_per_kg",
                dict(defaults.material_fallback_price_per_kg),
            ),
            "material_fallback_price_per_kg",
        ),
        insulation_base_price_per_m=_require_finite(
            data.get("insulation_base_price_per_m", defaults.insulation_base_price_per_m),
            "insulation_base_price_per_m",
        ),
        insulation_slope_pln_per_m_per_m_od=_require_finite(
            data.get(
                "insulation_slope_pln_per_m_per_m_od",
                defaults.insulation_slope_pln_per_m_per_m_od,
            ),
            "insulation_slope_pln_per_m_per_m_od",
        ),
        fitting_default_price_pcs=_require_finite(
            data.get("fitting_default_price_pcs", defaults.fitting_default_price_pcs),
            "fitting_default_price_pcs",
        ),
        fitting_price_pcs=_pairs_from_json(
            data.get("fitting_price_pcs", dict(defaults.fitting_price_pcs)),
            "fitting_price_pcs",
        ),
        fluid_price_per_kg=_pairs_from_json(
            data.get("fluid_price_per_kg", dict(defaults.fluid_price_per_kg)),
            "fluid_price_per_kg",
        ),
        default_fluid_price_per_kg=_require_finite(
            data.get("default_fluid_price_per_kg", defaults.default_fluid_price_per_kg),
            "default_fluid_price_per_kg",
        ),
        electricity_price_per_kwh=_require_finite(
            data.get("electricity_price_per_kwh", defaults.electricity_price_per_kwh),
            "electricity_price_per_kwh",
        ),
        operating_hours_per_year=_require_finite(
            data.get("operating_hours_per_year", defaults.operating_hours_per_year),
            "operating_hours_per_year",
        ),
        cop_penalty_per_k=_require_finite(
            data.get("cop_penalty_per_k", defaults.cop_penalty_per_k),
            "cop_penalty_per_k",
        ),
        pump_efficiency=_require_finite(
            data.get("pump_efficiency", defaults.pump_efficiency),
            "pump_efficiency",
            allow_zero=False,
        ),
    )


def _sanitize_csv_text(text: str) -> str:
    if text and text[0] in _FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _unsanitize_csv_text(text: str) -> str:
    if len(text) >= 2 and text[0] == "'" and text[1] in _FORMULA_PREFIXES:
        return text[1:]
    return text


def export_price_catalog_csv(catalog: PriceCatalog, path: Path | str) -> Path:
    """Export PriceCatalog to UTF-8 CSV (category,key,price) with formula guard."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    rows: list[tuple[str, str, str]] = [
        ("meta", _sanitize_csv_text(catalog.currency), "0"),
        ("scalar", "insulation_base_price_per_m", repr(catalog.insulation_base_price_per_m)),
        (
            "scalar",
            "insulation_slope_pln_per_m_per_m_od",
            repr(catalog.insulation_slope_pln_per_m_per_m_od),
        ),
        ("scalar", "fitting_default_price_pcs", repr(catalog.fitting_default_price_pcs)),
        ("scalar", "default_fluid_price_per_kg", repr(catalog.default_fluid_price_per_kg)),
        ("scalar", "electricity_price_per_kwh", repr(catalog.electricity_price_per_kwh)),
        ("scalar", "operating_hours_per_year", repr(catalog.operating_hours_per_year)),
        ("scalar", "cop_penalty_per_k", repr(catalog.cop_penalty_per_k)),
        ("scalar", "pump_efficiency", repr(catalog.pump_efficiency)),
    ]
    for key, val in catalog.pipe_price_per_m:
        rows.append(("pipe_per_m", _sanitize_csv_text(key), repr(val)))
    for key, val in catalog.material_fallback_price_per_kg:
        rows.append(("material_per_kg", _sanitize_csv_text(key), repr(val)))
    for key, val in catalog.fitting_price_pcs:
        rows.append(("fitting_pcs", _sanitize_csv_text(key), repr(val)))
    for key, val in catalog.fluid_price_per_kg:
        rows.append(("fluid_per_kg", _sanitize_csv_text(key), repr(val)))
    try:
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["category", "key", "price"])
            writer.writerows(rows)
    except OSError as exc:
        raise BomOpexError(f"Failed to export price catalog CSV: {exc}") from exc
    return target


def import_price_catalog_csv(
    path: Path | str,
    base_catalog: PriceCatalog | None = None,
) -> PriceCatalog:
    """Import PriceCatalog overrides from a UTF-8 CSV (category,key,price)."""
    target = Path(path)
    if not target.exists():
        raise BomOpexError(f"Price catalog CSV not found: {target}")
    base = base_catalog if base_catalog is not None else default_price_catalog()
    currency = base.currency
    scalars = {
        "insulation_base_price_per_m": base.insulation_base_price_per_m,
        "insulation_slope_pln_per_m_per_m_od": base.insulation_slope_pln_per_m_per_m_od,
        "fitting_default_price_pcs": base.fitting_default_price_pcs,
        "default_fluid_price_per_kg": base.default_fluid_price_per_kg,
        "electricity_price_per_kwh": base.electricity_price_per_kwh,
        "operating_hours_per_year": base.operating_hours_per_year,
        "cop_penalty_per_k": base.cop_penalty_per_k,
        "pump_efficiency": base.pump_efficiency,
    }
    pipes = dict(base.pipe_price_per_m)
    materials = dict(base.material_fallback_price_per_kg)
    fittings = dict(base.fitting_price_pcs)
    fluids = dict(base.fluid_price_per_kg)
    try:
        with target.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None or {"category", "key", "price"} - set(
                reader.fieldnames
            ):
                raise BomOpexError("CSV must contain category,key,price headers.")
            for row in reader:
                cat = _unsanitize_csv_text((row.get("category") or "").strip())
                key = _unsanitize_csv_text((row.get("key") or "").strip())
                raw_price = (row.get("price") or "").strip()
                if not cat or not key:
                    raise BomOpexError("CSV row has empty category or key.")
                if cat == "meta":
                    currency = key
                    continue
                try:
                    price = _require_finite(float(raw_price), f"{cat}:{key}")
                except ValueError as exc:
                    raise BomOpexError(f"Invalid float price in CSV for {cat}:{key}.") from exc
                if cat == "scalar":
                    if key not in scalars:
                        raise BomOpexError(f"Unknown scalar key in CSV: {key}")
                    scalars[key] = price
                elif cat == "pipe_per_m":
                    pipes[key] = price
                elif cat == "material_per_kg":
                    materials[key] = price
                elif cat == "fitting_pcs":
                    fittings[key] = price
                elif cat == "fluid_per_kg":
                    fluids[key] = price
                else:
                    raise BomOpexError(f"Unknown CSV category: {cat}")
    except OSError as exc:
        raise BomOpexError(f"Failed to read price catalog CSV: {exc}") from exc
    return PriceCatalog(
        currency=currency,
        pipe_price_per_m=tuple(pipes.items()),
        material_fallback_price_per_kg=tuple(materials.items()),
        insulation_base_price_per_m=scalars["insulation_base_price_per_m"],
        insulation_slope_pln_per_m_per_m_od=scalars["insulation_slope_pln_per_m_per_m_od"],
        fitting_default_price_pcs=scalars["fitting_default_price_pcs"],
        fitting_price_pcs=tuple(fittings.items()),
        fluid_price_per_kg=tuple(fluids.items()),
        default_fluid_price_per_kg=scalars["default_fluid_price_per_kg"],
        electricity_price_per_kwh=scalars["electricity_price_per_kwh"],
        operating_hours_per_year=scalars["operating_hours_per_year"],
        cop_penalty_per_k=scalars["cop_penalty_per_k"],
        pump_efficiency=scalars["pump_efficiency"],
    )


@dataclass(frozen=True, slots=True)
class BomPipeRow:
    pipe_id: str
    material_id: str
    material_name: str
    label: str
    outer_diameter_m: float
    wall_thickness_m: float
    inner_diameter_m: float
    max_pressure_pa: float
    net_length_m: float
    gross_length_m: float
    net_dry_mass_kg: float
    gross_dry_mass_kg: float
    internal_volume_m3: float
    insulation_length_m: float
    fluid_charge_kg: float | None
    unit_pipe_price: float
    pipe_cost: float
    insulation_cost: float


@dataclass(frozen=True, slots=True)
class BomFittingRow:
    fitting_id: str
    category: str
    name: str
    model_type: LossModelType
    parent_pipe_id: str
    parent_pipe_label: str
    net_count: int
    gross_count: int
    unit_price: float
    total_cost: float


@dataclass(frozen=True, slots=True)
class BomTopologicalNodeItem:
    zone_id: str
    node_id: str
    kind: str
    description_ascii_pl: str


@dataclass(frozen=True, slots=True)
class BomZoneFluidSummary:
    zone_id: str
    zone_name: str
    fluid_label: str
    is_solved: bool
    internal_volume_m3: float
    fluid_charge_kg: float | None
    gwp_100: float
    co2e_tonnes: float | None
    fluid_cost: float | None


@dataclass(frozen=True, slots=True)
class ProjectBomCostReport:
    pipe_spare_factor: float
    fitting_spare_factor: float
    pipe_rows: tuple[BomPipeRow, ...]
    fitting_rows: tuple[BomFittingRow, ...]
    node_items: tuple[BomTopologicalNodeItem, ...]
    zone_fluids: tuple[BomZoneFluidSummary, ...]
    total_net_length_m: float
    total_gross_length_m: float
    total_dry_mass_gross_kg: float
    total_internal_volume_m3: float
    total_fluid_charge_kg: float | None
    total_co2e_tonnes: float | None
    pipes_capex: float
    insulation_capex: float
    fittings_capex: float
    fluid_capex: float | None
    total_capex_known: float


def _validate_spare_factor(value: float, name: str) -> float:
    fval = _require_finite(value, name, allow_zero=True)
    if fval > 1.0:
        raise BomOpexError(f"{name} must be in [0.0, 1.0].")
    return fval


def _is_zone_insulated(zone_type: PipelineZone, *, insulate_discharge: bool) -> bool:
    if zone_type == PipelineZone.CONDENSATE_DRAIN:
        return False
    if zone_type == PipelineZone.DISCHARGE:
        return insulate_discharge
    return True


def _ascii_only(text: str) -> str:
    table = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")
    translated = text.translate(table)
    return "".join(ch if ord(ch) < 128 else "?" for ch in translated)


def _find_zone_report(
    report: ProjectCalculationReportSI | None,
    zone_id: str,
) -> ZoneCalculationReportSI | None:
    if report is None:
        return None
    try:
        return report.get_zone_report(zone_id)
    except (KeyError, ValueError):
        return None


def _collect_node_items(
    zone: ProjectZoneSI,
    edges: list[ProjectEdgeSI],
) -> list[BomTopologicalNodeItem]:
    items: list[BomTopologicalNodeItem] = []
    for node in zone.nodes:
        in_edges = [e for e in edges if e.target_node_id == node.node_id]
        out_edges = [e for e in edges if e.source_node_id == node.node_id]
        deg = len(in_edges) + len(out_edges)
        nid = _ascii_only(node.node_id)
        zid = _ascii_only(zone.zone_id)
        if deg == 3:
            items.append(
                BomTopologicalNodeItem(
                    zone_id=zone.zone_id,
                    node_id=node.node_id,
                    kind="trojnik",
                    description_ascii_pl=f"Trojnik wezlowy {nid} w strefie {zid}",
                )
            )
        elif deg > 3:
            items.append(
                BomTopologicalNodeItem(
                    zone_id=zone.zone_id,
                    node_id=node.node_id,
                    kind="kolektor",
                    description_ascii_pl=(
                        f"Kolektor {deg}-drogowy {nid} w strefie {zid}"
                    ),
                )
            )
        elif deg == 2 and len(in_edges) == 1 and len(out_edges) == 1:
            d_in = in_edges[0].pipe.inner_diameter_m
            d_out = out_edges[0].pipe.inner_diameter_m
            if abs(d_in - d_out) > DIAMETER_DIFF_TOL_M:
                lbl_in = _ascii_only(in_edges[0].pipe.label)
                lbl_out = _ascii_only(out_edges[0].pipe.label)
                items.append(
                    BomTopologicalNodeItem(
                        zone_id=zone.zone_id,
                        node_id=node.node_id,
                        kind="redukcja",
                        description_ascii_pl=(
                            f"Redukcja {lbl_in} -> {lbl_out} na wezle {nid}"
                        ),
                    )
                )
    return items


def compute_project_bom_and_cost(
    project: CoolNetProjectSI,
    *,
    report: ProjectCalculationReportSI | None = None,
    catalog: PriceCatalog | None = None,
    zone_ids: Collection[str] | None = None,
    pipe_spare_factor: float = 0.0,
    fitting_spare_factor: float = 0.0,
    include_inactive_branches: bool = True,
    insulate_discharge: bool = False,
) -> ProjectBomCostReport:
    """Aggregate pipes, insulation, parent-sized fittings, node items, fluid CO2e, and CAPEX."""
    p_spare = _validate_spare_factor(pipe_spare_factor, "pipe_spare_factor")
    f_spare = _validate_spare_factor(fitting_spare_factor, "fitting_spare_factor")
    cat = catalog if catalog is not None else default_price_catalog()

    if zone_ids is not None:
        wanted = set(zone_ids)
        known = {z.zone_id for z in project.zones}
        missing = wanted - known
        if missing:
            raise BomOpexError(f"Unknown zone_ids requested: {sorted(missing)}")
        zones = [z for z in project.zones if z.zone_id in wanted]
    else:
        zones = list(project.zones)

    pipe_acc: dict[tuple[object, ...], dict[str, object]] = {}
    fit_acc: dict[tuple[object, ...], int] = {}
    node_items: list[BomTopologicalNodeItem] = []
    zone_fluids: list[BomZoneFluidSummary] = []
    fitting_prices = dict(cat.fitting_price_pcs)

    for zone in zones:
        z_rep = _find_zone_report(report, zone.zone_id)
        z_solved = (
            z_rep is not None
            and z_rep.status == ZoneRunStatus.SOLVED
            and z_rep.diagnostics is not None
        )
        diag = z_rep.diagnostics if z_solved and z_rep is not None else None
        insulated = _is_zone_insulated(
            zone.zone_type,
            insulate_discharge=insulate_discharge,
        )

        included_edges: list[ProjectEdgeSI] = []
        zone_vol_m3 = 0.0
        zone_charge_sum = 0.0
        zone_charge_known = z_solved

        for edge in zone.edges:
            edge_sum = None
            if diag is not None:
                try:
                    edge_sum = diag.get_edge_summary(edge.edge_id)
                except (KeyError, ValueError):
                    edge_sum = None
            if (
                not include_inactive_branches
                and edge_sum is not None
                and not edge_sum.is_active
            ):
                continue

            included_edges.append(edge)
            p = edge.pipe
            net_len = edge.length_m
            gross_len = net_len * (1.0 + p_spare)
            mass_per_m = _pipe_wall_mass_per_m_kg(p)
            vol_m3 = (
                edge_sum.internal_volume_m3
                if edge_sum is not None and edge_sum.internal_volume_m3 > 0.0
                else p.unit_volume_m3_per_m * net_len
            )
            zone_vol_m3 += vol_m3
            if (
                edge.engineering is not None
                and edge.engineering.heat_gain_mode == EdgeHeatGainMode.INSULATION_CALC
            ):
                edge_insulated = edge.engineering.insulation_thickness_m > 0.0
            else:
                edge_insulated = insulated
            ins_len = gross_len if edge_insulated else 0.0
            ins_cost = (
                ins_len * insulation_unit_price_per_m(cat, p.outer_diameter_m)
                if edge_insulated
                else 0.0
            )
            edge_charge: float | None = None
            if z_solved and edge_sum is not None:
                edge_charge = float(edge_sum.fluid_charge_kg)
                zone_charge_sum += edge_charge
            else:
                zone_charge_known = False

            pkey = (
                p.pipe_id,
                p.material_id,
                p.material_name,
                p.label,
                p.outer_diameter_m,
                p.wall_thickness_m,
                p.inner_diameter_m,
                p.max_pressure_pa,
            )
            if pkey not in pipe_acc:
                pipe_acc[pkey] = {
                    "pipe": p,
                    "net_len": 0.0,
                    "gross_len": 0.0,
                    "net_mass": 0.0,
                    "gross_mass": 0.0,
                    "vol_m3": 0.0,
                    "ins_len": 0.0,
                    "ins_cost": 0.0,
                    "charge_known": True,
                    "charge_kg": 0.0,
                }
            bucket = pipe_acc[pkey]
            bucket["net_len"] = float(bucket["net_len"]) + net_len
            bucket["gross_len"] = float(bucket["gross_len"]) + gross_len
            bucket["net_mass"] = float(bucket["net_mass"]) + net_len * mass_per_m
            bucket["gross_mass"] = float(bucket["gross_mass"]) + gross_len * mass_per_m
            bucket["vol_m3"] = float(bucket["vol_m3"]) + vol_m3
            bucket["ins_len"] = float(bucket["ins_len"]) + ins_len
            bucket["ins_cost"] = float(bucket["ins_cost"]) + ins_cost
            if edge_charge is None:
                bucket["charge_known"] = False
            elif bool(bucket["charge_known"]):
                bucket["charge_kg"] = float(bucket["charge_kg"]) + edge_charge

            for inst in edge.fittings:
                if inst.count <= 0:
                    continue
                f = inst.fitting
                fkey = (
                    f.fitting_id,
                    f.category,
                    f.name,
                    f.model_type,
                    p.pipe_id,
                    p.label,
                )
                fit_acc[fkey] = fit_acc.get(fkey, 0) + inst.count

        node_items.extend(_collect_node_items(zone, included_edges))

        if zone.fluid_name:
            fluid_label = zone.fluid_name
            gwp = get_fluid_gwp(zone.fluid_name)
            unit_f_price = _fluid_unit_price_per_kg(cat, zone.fluid_name)
        elif zone.secondary_fluid is not None:
            fluid_label = str(zone.secondary_fluid.carrier)
            gwp = get_fluid_gwp(fluid_label)
            unit_f_price = _fluid_unit_price_per_kg(cat, fluid_label)
        else:
            fluid_label = "UNKNOWN"
            gwp = 0.0
            unit_f_price = cat.default_fluid_price_per_kg

        if zone_charge_known and diag is not None:
            z_charge = (
                float(diag.total_fluid_charge_kg)
                if include_inactive_branches
                else zone_charge_sum
            )
            z_co2e = (z_charge * gwp) / 1000.0
            z_fcost = z_charge * unit_f_price
        else:
            z_charge = None
            z_co2e = None
            z_fcost = None

        zone_fluids.append(
            BomZoneFluidSummary(
                zone_id=zone.zone_id,
                zone_name=zone.name,
                fluid_label=fluid_label,
                is_solved=zone_charge_known,
                internal_volume_m3=zone_vol_m3,
                fluid_charge_kg=z_charge,
                gwp_100=gwp,
                co2e_tonnes=z_co2e,
                fluid_cost=z_fcost,
            )
        )

    pipe_rows_list: list[BomPipeRow] = []
    for bucket in pipe_acc.values():
        p = bucket["pipe"]
        assert isinstance(p, PipeSnapshotSI)
        u_price = pipe_unit_price_per_m(cat, p)
        g_len = float(bucket["gross_len"])
        p_cost = g_len * u_price
        p_charge = float(bucket["charge_kg"]) if bool(bucket["charge_known"]) else None
        pipe_rows_list.append(
            BomPipeRow(
                pipe_id=p.pipe_id,
                material_id=p.material_id,
                material_name=p.material_name,
                label=p.label,
                outer_diameter_m=p.outer_diameter_m,
                wall_thickness_m=p.wall_thickness_m,
                inner_diameter_m=p.inner_diameter_m,
                max_pressure_pa=p.max_pressure_pa,
                net_length_m=float(bucket["net_len"]),
                gross_length_m=g_len,
                net_dry_mass_kg=float(bucket["net_mass"]),
                gross_dry_mass_kg=float(bucket["gross_mass"]),
                internal_volume_m3=float(bucket["vol_m3"]),
                insulation_length_m=float(bucket["ins_len"]),
                fluid_charge_kg=p_charge,
                unit_pipe_price=u_price,
                pipe_cost=p_cost,
                insulation_cost=float(bucket["ins_cost"]),
            )
        )
    pipe_rows_list.sort(key=lambda r: (r.material_id, r.inner_diameter_m, r.pipe_id))

    fitting_rows_list: list[BomFittingRow] = []
    for fkey, net_cnt in fit_acc.items():
        f_id, f_cat, f_name, f_model, p_id, p_lbl = fkey
        assert isinstance(f_id, str)
        assert isinstance(f_cat, str)
        assert isinstance(f_name, str)
        assert isinstance(f_model, LossModelType)
        assert isinstance(p_id, str)
        assert isinstance(p_lbl, str)
        gross_cnt = (
            0
            if net_cnt == 0
            else max(net_cnt, math.ceil(net_cnt * (1.0 + f_spare) - BOM_CEIL_EPS))
        )
        u_price = fitting_prices.get(f_id, cat.fitting_default_price_pcs)
        fitting_rows_list.append(
            BomFittingRow(
                fitting_id=f_id,
                category=f_cat,
                name=f_name,
                model_type=f_model,
                parent_pipe_id=p_id,
                parent_pipe_label=p_lbl,
                net_count=net_cnt,
                gross_count=gross_cnt,
                unit_price=u_price,
                total_cost=gross_cnt * u_price,
            )
        )
    fitting_rows_list.sort(key=lambda r: (r.parent_pipe_id, r.fitting_id))

    tot_net_len = sum(r.net_length_m for r in pipe_rows_list)
    tot_gross_len = sum(r.gross_length_m for r in pipe_rows_list)
    tot_mass = sum(r.gross_dry_mass_kg for r in pipe_rows_list)
    tot_vol = sum(r.internal_volume_m3 for r in pipe_rows_list)
    pipes_capex = sum(r.pipe_cost for r in pipe_rows_list)
    ins_capex = sum(r.insulation_cost for r in pipe_rows_list)
    fit_capex = sum(r.total_cost for r in fitting_rows_list)

    if zones and all(zf.is_solved for zf in zone_fluids):
        tot_charge: float | None = sum(
            zf.fluid_charge_kg or 0.0 for zf in zone_fluids
        )
        tot_co2e: float | None = sum(zf.co2e_tonnes or 0.0 for zf in zone_fluids)
        fluid_capex: float | None = sum(zf.fluid_cost or 0.0 for zf in zone_fluids)
    elif not zones:
        tot_charge = 0.0
        tot_co2e = 0.0
        fluid_capex = 0.0
    else:
        tot_charge = None
        tot_co2e = None
        fluid_capex = None

    tot_known = (
        pipes_capex
        + ins_capex
        + fit_capex
        + (fluid_capex if fluid_capex is not None else 0.0)
    )
    return ProjectBomCostReport(
        pipe_spare_factor=p_spare,
        fitting_spare_factor=f_spare,
        pipe_rows=tuple(pipe_rows_list),
        fitting_rows=tuple(fitting_rows_list),
        node_items=tuple(node_items),
        zone_fluids=tuple(zone_fluids),
        total_net_length_m=tot_net_len,
        total_gross_length_m=tot_gross_len,
        total_dry_mass_gross_kg=tot_mass,
        total_internal_volume_m3=tot_vol,
        total_fluid_charge_kg=tot_charge,
        total_co2e_tonnes=tot_co2e,
        pipes_capex=pipes_capex,
        insulation_capex=ins_capex,
        fittings_capex=fit_capex,
        fluid_capex=fluid_capex,
        total_capex_known=tot_known,
    )


@dataclass(frozen=True, slots=True)
class PipeEconomicOptionResult:
    pipe: PipeSnapshotSI
    run_result: PipeSegmentRunResultSI
    diagnostics: SegmentDiagnosticsResultSI
    capex_pipe_and_insulation: float
    power_loss_w: float
    annual_energy_kwh: float
    annual_opex_cost: float
    is_hydraulically_ok: bool
    is_oil_return_ok: bool


@dataclass(frozen=True, slots=True)
class OpexComparisonResult:
    smaller_option: PipeEconomicOptionResult
    larger_option: PipeEconomicOptionResult
    delta_capex: float
    annual_opex_saving: float
    spbt_years: float | None
    recommended_pipe: PipeSnapshotSI
    recommendation_reason_ascii_pl: str


def _endpoint_density_kg_m3(endpoint: object) -> float:
    for attr in ("rho_kg_m3", "density_kg_m3"):
        val = getattr(endpoint, attr, None)
        if isinstance(val, (int, float)) and val > 0.0:
            return float(val)
    nested = getattr(endpoint, "state", None)
    if nested is not None:
        for attr in ("rho_kg_m3", "density_kg_m3"):
            val = getattr(nested, attr, None)
            if isinstance(val, (int, float)) and val > 0.0:
                return float(val)
    raise BomOpexError("Cannot extract fluid density from PipeSegmentRunResultSI endpoint.")


def _evaluate_economic_option(
    *,
    pipe: PipeSnapshotSI,
    zone: PipelineZone,
    length_m: float,
    mass_flow_kg_s: float,
    boundary: BoundaryStateInputSI,
    fluid_name: str | None,
    secondary_fluid: SecondaryFluidSpecSI | None,
    elevation_change_m: float,
    fittings: tuple[InstalledFittingSI, ...],
    zeta_extra: float,
    min_load_fraction: float,
    cooling_capacity_w: float,
    cop_base: float,
    pipe_spare_factor: float,
    catalog: PriceCatalog,
) -> PipeEconomicOptionResult:
    run_in = PipeSegmentRunInputSI(
        pipe=pipe,
        length_m=length_m,
        mass_flow_kg_s=mass_flow_kg_s,
        boundary=boundary,
        fluid_name=fluid_name,
        secondary_fluid=secondary_fluid,
        elevation_change_m=elevation_change_m,
        fittings=fittings,
        zeta_extra=zeta_extra,
    )
    run_res = solve_pipe_segment_si(run_in)
    diag = evaluate_pipe_segment_diagnostics_si(
        result=run_res,
        zone=zone,
        inner_diameter_m=pipe.inner_diameter_m,
        length_m=length_m,
        elevation_change_m=elevation_change_m,
        fluid_name=fluid_name,
        min_load_fraction=min_load_fraction,
    )
    gross_len = length_m * (1.0 + pipe_spare_factor)
    capex = gross_len * pipe_unit_price_per_m(catalog, pipe)
    if _is_zone_insulated(zone, insulate_discharge=False):
        capex += gross_len * insulation_unit_price_per_m(catalog, pipe.outer_diameter_m)

    dt_sat = getattr(diag.saturation_diag, "delta_t_sat_tot_k", None)
    if (
        zone in (PipelineZone.SUCTION, PipelineZone.DISCHARGE, PipelineZone.TWO_PHASE)
        and isinstance(dt_sat, (int, float))
        and abs(float(dt_sat)) > 0.0
    ):
        power_loss_w = (
            (cooling_capacity_w / cop_base)
            * catalog.cop_penalty_per_k
            * max(0.0, float(dt_sat))
        )
    else:
        rho_mean = 0.5 * (
            _endpoint_density_kg_m3(run_res.inlet)
            + _endpoint_density_kg_m3(run_res.outlet)
        )
        power_loss_w = (
            mass_flow_kg_s
            * max(0.0, run_res.delta_p_friction_pa)
            / (rho_mean * catalog.pump_efficiency)
        )

    annual_kwh = (power_loss_w / 1000.0) * catalog.operating_hours_per_year
    annual_opex = annual_kwh * catalog.electricity_price_per_kwh
    vo = diag.velocity_oil_diag
    oil_checked = bool(getattr(vo, "oil_return_checked", False))
    oil_nom_ok = getattr(vo, "is_oil_return_nominal_ok", True)
    is_oil_ok = (not oil_checked) or (oil_nom_ok is not False)
    return PipeEconomicOptionResult(
        pipe=pipe,
        run_result=run_res,
        diagnostics=diag,
        capex_pipe_and_insulation=capex,
        power_loss_w=power_loss_w,
        annual_energy_kwh=annual_kwh,
        annual_opex_cost=annual_opex,
        is_hydraulically_ok=diag.is_all_ok,
        is_oil_return_ok=is_oil_ok,
    )


def compare_pipe_opex_capex(
    *,
    pipe_a: PipeSnapshotSI,
    pipe_b: PipeSnapshotSI,
    zone: PipelineZone,
    length_m: float,
    mass_flow_kg_s: float,
    boundary: BoundaryStateInputSI,
    fluid_name: str | None = None,
    secondary_fluid: SecondaryFluidSpecSI | None = None,
    elevation_change_m: float = 0.0,
    fittings: tuple[InstalledFittingSI, ...] = (),
    zeta_extra: float = 0.0,
    min_load_fraction: float = 1.0,
    cooling_capacity_w: float = 20_000.0,
    cop_base: float = 3.0,
    pipe_spare_factor: float = 0.0,
    max_acceptable_spbt_years: float = 5.0,
    catalog: PriceCatalog | None = None,
) -> OpexComparisonResult:
    """Compare CAPEX, annual OPEX, SPBT, and hydraulic/oil constraints for 2 pipe sizes."""
    len_m = _require_finite(length_m, "length_m", allow_zero=False)
    m_dot = _require_finite(mass_flow_kg_s, "mass_flow_kg_s", allow_zero=False)
    _require_finite(zeta_extra, "zeta_extra", allow_zero=True)
    min_lf = _require_finite(min_load_fraction, "min_load_fraction", allow_zero=False)
    if min_lf > 1.0:
        raise BomOpexError("min_load_fraction must be <= 1.0.")
    q_cap = _require_finite(cooling_capacity_w, "cooling_capacity_w", allow_zero=False)
    cop = _require_finite(cop_base, "cop_base", allow_zero=False)
    p_spare = _validate_spare_factor(pipe_spare_factor, "pipe_spare_factor")
    max_spbt = _require_finite(
        max_acceptable_spbt_years,
        "max_acceptable_spbt_years",
        allow_zero=True,
    )
    if isinstance(elevation_change_m, bool) or not math.isfinite(elevation_change_m):
        raise BomOpexError("elevation_change_m must be finite.")
    if abs(pipe_a.inner_diameter_m - pipe_b.inner_diameter_m) <= 1e-9:
        raise BomOpexError("Compared pipes must have distinct inner diameters.")

    cat = catalog if catalog is not None else default_price_catalog()
    smaller_pipe, larger_pipe = (
        (pipe_a, pipe_b)
        if pipe_a.inner_diameter_m < pipe_b.inner_diameter_m
        else (pipe_b, pipe_a)
    )

    try:
        smaller = _evaluate_economic_option(
            pipe=smaller_pipe,
            zone=zone,
            length_m=len_m,
            mass_flow_kg_s=m_dot,
            boundary=boundary,
            fluid_name=fluid_name,
            secondary_fluid=secondary_fluid,
            elevation_change_m=elevation_change_m,
            fittings=fittings,
            zeta_extra=zeta_extra,
            min_load_fraction=min_lf,
            cooling_capacity_w=q_cap,
            cop_base=cop,
            pipe_spare_factor=p_spare,
            catalog=cat,
        )
        larger = _evaluate_economic_option(
            pipe=larger_pipe,
            zone=zone,
            length_m=len_m,
            mass_flow_kg_s=m_dot,
            boundary=boundary,
            fluid_name=fluid_name,
            secondary_fluid=secondary_fluid,
            elevation_change_m=elevation_change_m,
            fittings=fittings,
            zeta_extra=zeta_extra,
            min_load_fraction=min_lf,
            cooling_capacity_w=q_cap,
            cop_base=cop,
            pipe_spare_factor=p_spare,
            catalog=cat,
        )
    except ValueError as exc:
        raise BomOpexError(f"Pipe solver/diagnostics error in OPEX comparison: {exc}") from exc

    delta_capex = larger.capex_pipe_and_insulation - smaller.capex_pipe_and_insulation
    annual_saving = smaller.annual_opex_cost - larger.annual_opex_cost
    if delta_capex <= 0.0 and annual_saving >= 0.0:
        spbt: float | None = 0.0
    elif annual_saving > 1e-9:
        spbt = max(0.0, delta_capex / annual_saving)
    else:
        spbt = None

    s_vo = smaller.diagnostics.velocity_oil_diag
    s_sd = smaller.diagnostics.saturation_diag
    l_vo = larger.diagnostics.velocity_oil_diag
    l_sd = larger.diagnostics.saturation_diag
    s_vmax_bad = not bool(getattr(s_vo, "is_max_velocity_ok", True))
    s_dtsat_bad = getattr(s_sd, "is_delta_t_sat_ok", True) is False
    l_vmax_ok = bool(getattr(l_vo, "is_max_velocity_ok", True))
    l_dtsat_ok = getattr(l_sd, "is_delta_t_sat_ok", True) is not False

    s_lbl = _ascii_only(smaller.pipe.label)
    l_lbl = _ascii_only(larger.pipe.label)
    if not larger.is_oil_return_ok and smaller.is_oil_return_ok:
        winner = smaller.pipe
        reason = (
            f"Wybrano {s_lbl}: wieksza rura {l_lbl} traci nominalny powrot oleju."
        )
    elif (s_vmax_bad or s_dtsat_bad) and l_vmax_ok and l_dtsat_ok:
        winner = larger.pipe
        reason = (
            f"Wybrano {l_lbl}: mniejsza rura {s_lbl} przekracza dopuszczalna predkosc "
            "lub spadek dTsat."
        )
    elif spbt is not None and spbt <= max_spbt:
        winner = larger.pipe
        reason = (
            f"Wybrano {l_lbl}: czas zwrotu SPBT={spbt:.2f} lat miesci sie w limicie "
            f"{max_spbt:.2f} lat."
        )
    else:
        winner = smaller.pipe
        spbt_txt = "brak zwrotu" if spbt is None else f"SPBT={spbt:.2f} lat"
        reason = (
            f"Wybrano {s_lbl}: nizszy CAPEX, a {spbt_txt} przekracza prog "
            f"{max_spbt:.2f} lat."
        )

    return OpexComparisonResult(
        smaller_option=smaller,
        larger_option=larger,
        delta_capex=delta_capex,
        annual_opex_saving=annual_saving,
        spbt_years=spbt,
        recommended_pipe=winner,
        recommendation_reason_ascii_pl=reason,
    )