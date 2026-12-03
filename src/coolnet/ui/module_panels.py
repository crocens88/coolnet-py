"""Self-contained ASCII-PL ttk module panels for the CoolNet GUI v2 Workbench."""

# Patch 1: Extended _resolve_selected_edge_id to inspect collection-based and
# dataclass-based SessionSelectionState shapes, and wrapped two status lines
# so the entire module stays strictly within the 100-character ruff E501 limit.

from __future__ import annotations

import contextlib
import math
import tkinter as tk
import unicodedata
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, fields, is_dataclass, replace
from tkinter import ttk
from typing import Any, Final

from coolnet.catalog.models import PipeSnapshotSI, PipeSpecSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_solver import ThermalBoundarySpecSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.thermo import SaturationReference
from coolnet.core.units import STANDARD_ATMOSPHERE_PA
from coolnet.project.models import ProjectEdgeSI, ProjectZoneSI, upsert_zone_edge
from coolnet.ui.quick_pipe_calc import (
    POPULAR_REFRIGERANTS,
    GuiCalculationInput,
    GuiCalculationOutput,
    calculate_from_form,
)
from coolnet.ui.session_controller import ProjectSessionController
from coolnet.ui.workbench_helpers import (
    FluidStateCalcResultSI,
    SaturationRowSI,
    WorkbenchHelperError,
    build_saturation_table_si,
    evaluate_fluid_point_si,
)

WORKBENCH_MODULE_KEYS: Final[tuple[str, ...]] = (
    "network",
    "quick_pipe",
    "fluid",
)

_FONT_TITLE: Final[tuple[str, int, str]] = ("Segoe UI", 11, "bold")
_FONT_SECTION: Final[tuple[str, int, str]] = ("Segoe UI", 9, "bold")
_FONT_LABEL: Final[tuple[str, int]] = ("Segoe UI", 9)
_FONT_MONO: Final[tuple[str, int]] = ("Consolas", 9)
_FONT_MONO_BOLD: Final[tuple[str, int, str]] = ("Consolas", 9, "bold")

_ASCII_TRANSLATION: Final[dict[int, str]] = {
    0x0142: "l",
    0x0141: "L",
    0x00B0: "deg",
    0x00B2: "2",
    0x00B3: "3",
    0x0394: "d",
    0x2013: "-",
    0x2014: "-",
    0x2194: "<->",
    0x00D7: "x",
}


class ModulePanelError(ValueError):
    """Raised when a workbench module panel receives invalid parameters or paths."""


def to_ascii_pl(text: str) -> str:
    """Convert arbitrary UI text (including Polish diacritics) to pure ASCII-PL."""
    mapped = text.translate(_ASCII_TRANSLATION)
    normalized = unicodedata.normalize("NFKD", mapped)
    return normalized.encode("ascii", "ignore").decode("ascii")


def _configure_panel_styles(widget: tk.Misc) -> None:
    """Register shared Segoe UI / Consolas ttk styles idempotently."""
    with contextlib.suppress(tk.TclError):
        style = ttk.Style(widget)
        style.configure("CN.TFrame")
        style.configure("CN.TLabelframe", font=_FONT_SECTION)
        style.configure("CN.TLabelframe.Label", font=_FONT_SECTION)
        style.configure("CNTitle.TLabel", font=_FONT_TITLE)
        style.configure("CNSection.TLabel", font=_FONT_SECTION)
        style.configure("CN.TLabel", font=_FONT_LABEL)
        style.configure("CNMono.TLabel", font=_FONT_MONO)
        style.configure("CNMonoBold.TLabel", font=_FONT_MONO_BOLD)
        style.configure("CN.TButton", font=_FONT_LABEL)
        style.configure("CN.TCheckbutton", font=_FONT_LABEL)
        style.configure("CN.Treeview", font=_FONT_MONO, rowheight=22)
        style.configure("CN.Treeview.Heading", font=_FONT_SECTION)


def _make_numeric_entry(
    parent: tk.Misc,
    variable: tk.StringVar,
    *,
    width: int = 12,
) -> ttk.Entry:
    """Create a right-aligned Consolas entry for numeric engineering inputs."""
    return ttk.Entry(
        parent,
        textvariable=variable,
        width=width,
        justify="right",
        font=_FONT_MONO,
    )


def _parse_finite_float(
    raw: str,
    field_label: str,
    *,
    positive: bool = False,
    non_negative: bool = False,
) -> float:
    """Parse a finite float from UI text (supporting decimal comma)."""
    cleaned = raw.strip().replace(",", ".")
    try:
        value = float(cleaned)
    except ValueError as exc:
        raise ModulePanelError(
            f"Niepoprawna liczba w polu '{to_ascii_pl(field_label)}': {to_ascii_pl(raw)}"
        ) from exc
    if not math.isfinite(value):
        raise ModulePanelError(
            f"Wartosc w polu '{to_ascii_pl(field_label)}' musi byc skonczona."
        )
    if positive and value <= 0.0:
        raise ModulePanelError(
            f"Wartosc w polu '{to_ascii_pl(field_label)}' musi byc dodatnia."
        )
    if non_negative and value < 0.0:
        raise ModulePanelError(
            f"Wartosc w polu '{to_ascii_pl(field_label)}' nie moze byc ujemna."
        )
    return value


def _attr_first(obj: object, *names: str, default: Any = None) -> Any:
    """Return the first non-None attribute matching any candidate name."""
    for name in names:
        if hasattr(obj, name):
            val = getattr(obj, name)
            if val is not None:
                return val
    return default


def _find_active_zone(session: ProjectSessionController) -> ProjectZoneSI | None:
    """Return the active ProjectZoneSI from the session controller, if available."""
    zone_id = session.active_zone_id
    if not zone_id:
        return None
    for zone in session.project.zones:
        if zone.zone_id == zone_id:
            return zone
    return None


def _resolve_selected_edge_id(
    session: ProjectSessionController,
    explicit_edge_id: str | None = None,
    fallback_edge_id: str | None = None,
) -> str | None:
    """Resolve target edge ID from explicit argument, session selection, or fallback."""
    if explicit_edge_id is not None and explicit_edge_id.strip():
        return explicit_edge_id.strip()
    sel = session.selection
    for attr in ("edge_id", "selected_edge_id", "primary_edge_id", "active_edge_id"):
        val = getattr(sel, attr, None)
        if isinstance(val, str) and val:
            return val
    for col_attr in ("edge_ids", "selected_edge_ids", "selected_edges", "edges"):
        col = getattr(sel, col_attr, None)
        if isinstance(col, Collection) and not isinstance(col, (str, bytes)):
            for item in col:
                if isinstance(item, str) and item:
                    return item
    if is_dataclass(sel):
        for fld in fields(sel):
            if "edge" in fld.name.lower():
                val = getattr(sel, fld.name)
                if isinstance(val, str) and val:
                    return val
                if isinstance(val, Collection) and not isinstance(val, (str, bytes)):
                    for item in val:
                        if isinstance(item, str) and item:
                            return item
    raw_kind = _attr_first(sel, "kind", "item_kind", "element_kind", "selection_kind")
    kind_str = getattr(raw_kind, "value", raw_kind)
    if kind_str == "edge":
        item_id = _attr_first(sel, "item_id", "element_id", "target_id", "selected_id", "id")
        if isinstance(item_id, str) and item_id:
            return item_id
    return fallback_edge_id


def _find_zone_edge(zone: ProjectZoneSI, edge_id: str) -> ProjectEdgeSI | None:
    """Safely look up an edge inside a ProjectZoneSI."""
    for edge in zone.edges:
        if edge.edge_id == edge_id:
            return edge
    return None


@dataclass(frozen=True, slots=True)
class _ExtractedEdgeConditions:
    p_in_pa: float
    mass_flow_kg_s: float
    state_mode: str
    state_value: float
    t_in_k: float | None


def _find_zone_report(report: object, zone_id: str) -> object | None:
    """Locate a solved zone report inside ProjectCalculationReportSI."""
    if report is None:
        return None
    for attr in ("zone_reports", "zones", "results"):
        container = getattr(report, attr, None)
        if isinstance(container, Mapping):
            if zone_id in container:
                return container[zone_id]
        elif isinstance(container, Sequence) and not isinstance(container, (str, bytes)):
            for item in container:
                if getattr(item, "zone_id", None) == zone_id:
                    return item
    return None


def _find_edge_solution(zone_report: object, edge_id: str) -> object | None:
    """Locate a solved edge entry inside a solved zone report."""
    if zone_report is None:
        return None
    candidates = [zone_report]
    for nested_attr in ("network_result", "result", "solution"):
        nested = getattr(zone_report, nested_attr, None)
        if nested is not None:
            candidates.append(nested)
    for holder in candidates:
        for attr in ("edge_results", "edges", "branch_results", "segments"):
            container = getattr(holder, attr, None)
            if isinstance(container, Mapping):
                if edge_id in container:
                    return container[edge_id]
            elif isinstance(container, Sequence) and not isinstance(container, (str, bytes)):
                for item in container:
                    if getattr(item, "edge_id", None) == edge_id:
                        return item
    return None


def _extract_edge_conditions(
    zone: ProjectZoneSI,
    edge: ProjectEdgeSI,
    snapshot: object,
) -> _ExtractedEdgeConditions:
    """Extract inlet pressure, mass flow, and thermal state for an edge."""
    report = getattr(snapshot, "report", None)
    zone_rep = _find_zone_report(report, zone.zone_id)
    edge_sol = _find_edge_solution(zone_rep, edge.edge_id)

    p_in_pa: float | None = None
    mass_flow_kg_s: float | None = None
    superheat_k: float | None = None
    subcooling_k: float | None = None
    t_in_k: float | None = None

    if edge_sol is not None:
        seg = (
            getattr(edge_sol, "segment_result", None)
            or getattr(edge_sol, "run_result", None)
            or edge_sol
        )
        raw_flow = _attr_first(
            edge_sol,
            "mass_flow_kg_s",
            "flow_kg_s",
            default=_attr_first(seg, "mass_flow_kg_s", "flow_kg_s"),
        )
        if isinstance(raw_flow, (int, float)) and abs(float(raw_flow)) > 1e-9:
            mass_flow_kg_s = abs(float(raw_flow))

        inlet_state = (
            getattr(edge_sol, "inlet_state", None)
            or getattr(edge_sol, "state_in", None)
            or getattr(seg, "inlet_state", None)
            or getattr(seg, "state_in", None)
        )
        raw_p = _attr_first(
            edge_sol,
            "p_in_pa",
            "inlet_pressure_pa",
            default=_attr_first(
                seg,
                "p_in_pa",
                "inlet_pressure_pa",
                default=_attr_first(inlet_state, "p_abs_pa", "pressure_pa"),
            ),
        )
        if isinstance(raw_p, (int, float)) and float(raw_p) > 0.0:
            p_in_pa = float(raw_p)

        raw_t = _attr_first(
            edge_sol,
            "t_in_k",
            "inlet_temperature_k",
            default=_attr_first(inlet_state, "t_k", "temperature_k"),
        )
        if isinstance(raw_t, (int, float)) and float(raw_t) > 0.0:
            t_in_k = float(raw_t)

        raw_sh = _attr_first(inlet_state, "superheat_k", default=_attr_first(seg, "superheat_k"))
        if isinstance(raw_sh, (int, float)) and float(raw_sh) > 0.0:
            superheat_k = float(raw_sh)

        raw_sc = _attr_first(inlet_state, "subcooling_k", default=_attr_first(seg, "subcooling_k"))
        if isinstance(raw_sc, (int, float)) and float(raw_sc) > 0.0:
            subcooling_k = float(raw_sc)

    calc = zone.calculation
    if p_in_pa is None:
        p_in_pa = (
            float(calc.root_pressure_pa)
            if calc.root_pressure_pa is not None and calc.root_pressure_pa > 0.0
            else 350_000.0
        )

    if mass_flow_kg_s is None:
        leaf_sum = sum(
            abs(float(_attr_first(lf, "mass_flow_kg_s", default=0.0)))
            for lf in calc.leaf_flows
        )
        if leaf_sum > 1e-9:
            mass_flow_kg_s = leaf_sum
        elif calc.root_check_mass_flow_kg_s and calc.root_check_mass_flow_kg_s > 1e-9:
            mass_flow_kg_s = float(calc.root_check_mass_flow_kg_s)
        else:
            mass_flow_kg_s = 0.05

    rt = calc.root_thermal
    if superheat_k is None and rt is not None and rt.superheat_k is not None:
        superheat_k = float(rt.superheat_k)
    if subcooling_k is None and rt is not None and rt.subcooling_k is not None:
        subcooling_k = float(rt.subcooling_k)
    if t_in_k is None and rt is not None and rt.t_k is not None:
        t_in_k = float(rt.t_k)

    if zone.zone_type == PipelineZone.LIQUID:
        state_mode = "subcooling"
        state_value = subcooling_k if subcooling_k is not None and subcooling_k > 0.0 else 4.0
    elif subcooling_k is not None and subcooling_k > 0.0 and superheat_k is None:
        state_mode = "subcooling"
        state_value = subcooling_k
    else:
        state_mode = "superheat"
        state_value = superheat_k if superheat_k is not None and superheat_k > 0.0 else 8.0

    return _ExtractedEdgeConditions(
        p_in_pa=p_in_pa,
        mass_flow_kg_s=mass_flow_kg_s,
        state_mode=state_mode,
        state_value=state_value,
        t_in_k=t_in_k,
    )


class QuickPipeModulePanel(ttk.Frame):
    """Single-pipe calculator synchronized bidirectionally with the selected network edge."""

    def __init__(
        self,
        master: tk.Misc | None,
        session: ProjectSessionController,
        catalog_repo: CatalogRepository,
        *,
        on_project_mutated: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, style="CN.TFrame", padding=10)
        _configure_panel_styles(self)
        self._session = session
        self._catalog_repo = catalog_repo
        self._on_project_mutated = on_project_mutated
        self._pipes: tuple[PipeSpecSI, ...] = catalog_repo.list_pipes()
        self._pipe_ids: tuple[str, ...] = tuple(p.pipe_id for p in self._pipes)
        self._custom_snapshots: dict[str, PipeSnapshotSI] = {}
        self._loaded_fittings: tuple[tuple[str, int], ...] = ()
        self._last_explicit_edge_id: str | None = None
        self._last_output: GuiCalculationOutput | None = None

        default_pipe = self._pipe_ids[0] if self._pipe_ids else ""
        self.fluid_var = tk.StringVar(value=POPULAR_REFRIGERANTS[0])
        self.pipe_id_var = tk.StringVar(value=default_pipe)
        self.p_in_var = tk.StringVar(value="3.50")
        self.state_mode_var = tk.StringVar(value="superheat")
        self.state_value_var = tk.StringVar(value="8.0")
        self.length_m_var = tk.StringVar(value="25.0")
        self.elevation_m_var = tk.StringVar(value="0.0")
        self.flow_mode_var = tk.StringVar(value="mass")
        self.flow_value_var = tk.StringVar(value="160.0")
        self.flow_unit_var = tk.StringVar(value="kg/h")
        self.status_var = tk.StringVar(value="Gotowy do obliczen odcinka.")
        self.dp_kpa_var = tk.StringVar(value="-")
        self.velocity_var = tk.StringVar(value="-")

        self._build_ui()

    @property
    def last_output(self) -> GuiCalculationOutput | None:
        """Return the last single-pipe calculation result."""
        return self._last_output

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        ttk.Label(
            self,
            text="Szybki odcinek (kalkulator pojedynczej rury)",
            style="CNTitle.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        sync_bar = ttk.Frame(self, style="CN.TFrame")
        sync_bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(
            sync_bar,
            text="Pobierz z zaznaczonej rury",
            style="CN.TButton",
            command=self.load_from_selected_edge,
        ).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(
            sync_bar,
            text="Oblicz odcinek",
            style="CN.TButton",
            command=self.run_calculation,
        ).grid(row=0, column=1, padx=(0, 6))
        ttk.Button(
            sync_bar,
            text="Zastosuj do zaznaczonej rury",
            style="CN.TButton",
            command=self.apply_to_selected_edge,
        ).grid(row=0, column=2)

        form = ttk.LabelFrame(
            self,
            text="Parametry wejsciowe odcinka",
            style="CN.TLabelframe",
            padding=8,
        )
        form.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="Czynnik chlodniczy:", style="CN.TLabel").grid(
            row=0, column=0, sticky="w", pady=2
        )
        self.fluid_combo = ttk.Combobox(
            form,
            textvariable=self.fluid_var,
            values=list(POPULAR_REFRIGERANTS),
            state="readonly",
            width=18,
        )
        self.fluid_combo.grid(row=0, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Rura z katalogu (ID):", style="CN.TLabel").grid(
            row=1, column=0, sticky="w", pady=2
        )
        self.pipe_combo = ttk.Combobox(
            form,
            textvariable=self.pipe_id_var,
            values=list(self._pipe_ids),
            width=24,
        )
        self.pipe_combo.grid(row=1, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Cisnienie wlotowe [bar(a)]:", style="CN.TLabel").grid(
            row=2, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(form, self.p_in_var).grid(row=2, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Tryb stanu wlotu:", style="CN.TLabel").grid(
            row=3, column=0, sticky="w", pady=2
        )
        ttk.Combobox(
            form,
            textvariable=self.state_mode_var,
            values=["superheat", "subcooling"],
            state="readonly",
            width=18,
        ).grid(row=3, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Przegrzanie / dochladzanie [K]:", style="CN.TLabel").grid(
            row=4, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(form, self.state_value_var).grid(row=4, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Dlugosc rury L [m]:", style="CN.TLabel").grid(
            row=5, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(form, self.length_m_var).grid(row=5, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Roznica wysokosci dH [m]:", style="CN.TLabel").grid(
            row=6, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(form, self.elevation_m_var).grid(row=6, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Strumien masy [kg/h]:", style="CN.TLabel").grid(
            row=7, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(form, self.flow_value_var).grid(row=7, column=1, sticky="e", pady=2)

        res_box = ttk.LabelFrame(
            self,
            text="Wyniki obliczen",
            style="CN.TLabelframe",
            padding=8,
        )
        res_box.grid(row=3, column=0, sticky="nsew")
        res_box.columnconfigure(1, weight=1)

        ttk.Label(res_box, text="Status:", style="CN.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(res_box, textvariable=self.status_var, style="CNSection.TLabel").grid(
            row=0, column=1, sticky="e"
        )

        ttk.Label(res_box, text="Spadek cisnienia dp [kPa]:", style="CN.TLabel").grid(
            row=1, column=0, sticky="w"
        )
        ttk.Label(
            res_box, textvariable=self.dp_kpa_var, style="CNMonoBold.TLabel", anchor="e"
        ).grid(row=1, column=1, sticky="e")

        ttk.Label(res_box, text="Predkosc wylotowa w [m/s]:", style="CN.TLabel").grid(
            row=2, column=0, sticky="w"
        )
        ttk.Label(
            res_box, textvariable=self.velocity_var, style="CNMonoBold.TLabel", anchor="e"
        ).grid(row=2, column=1, sticky="e")

        self.report_text_widget = tk.Text(
            res_box,
            height=7,
            width=48,
            font=_FONT_MONO,
            state="disabled",
            wrap="word",
        )
        self.report_text_widget.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))

    def select_pipe(self, pipe_id: str) -> None:
        """Programmatically select a pipe ID in the quick-pipe form."""
        self.pipe_id_var.set(pipe_id.strip())

    def load_from_selected_edge(self, edge_id: str | None = None) -> bool:
        """Load geometry, fluid, pressure, and flow from the selected or specified edge."""
        zone = _find_active_zone(self._session)
        if zone is None:
            return False
        target_id = _resolve_selected_edge_id(self._session, edge_id)
        if target_id is None:
            return False
        edge = _find_zone_edge(zone, target_id)
        if edge is None:
            return False

        if edge_id is not None:
            self._last_explicit_edge_id = edge.edge_id
        else:
            self._last_explicit_edge_id = None

        self._custom_snapshots[edge.pipe.pipe_id] = edge.pipe
        self.pipe_id_var.set(edge.pipe.pipe_id)
        self.length_m_var.set(f"{edge.length_m:.3f}")
        elev = edge.elevation_change_m if edge.elevation_change_m is not None else 0.0
        self.elevation_m_var.set(f"{elev:.3f}")

        if zone.fluid_name:
            self.fluid_var.set(zone.fluid_name)

        cond = _extract_edge_conditions(zone, edge, self._session.calc_snapshot())
        self.p_in_var.set(f"{cond.p_in_pa / 1e5:.3f}")
        self.state_mode_var.set(cond.state_mode)
        self.state_value_var.set(f"{cond.state_value:.2f}")
        self.flow_mode_var.set("mass")
        self.flow_unit_var.set("kg/h")
        self.flow_value_var.set(f"{cond.mass_flow_kg_s * 3600.0:.3f}")

        known_fitting_ids = {f.fitting_id for f in self._catalog_repo.list_fittings()}
        loaded_fit: list[tuple[str, int]] = []
        for item in edge.fittings:
            fid = _attr_first(item, "fitting_id")
            if not isinstance(fid, str):
                nested_fit = getattr(item, "fitting", None)
                fid = _attr_first(nested_fit, "fitting_id", default="")
            qty = int(_attr_first(item, "quantity", "count", default=1))
            if fid in known_fitting_ids and qty > 0:
                loaded_fit.append((fid, qty))
        self._loaded_fittings = tuple(loaded_fit)
        self.status_var.set(f"Pobrano dane z rury: {to_ascii_pl(edge.edge_id)}")
        return True

    def run_calculation(self) -> GuiCalculationOutput:
        """Delegate form calculation to coolnet.ui.quick_pipe_calc.calculate_from_form."""
        pipe_id = self.pipe_id_var.get().split("|")[0].strip()
        p_in = _parse_finite_float(self.p_in_var.get(), "Cisnienie wlotowe", positive=True)
        state_val = _parse_finite_float(
            self.state_value_var.get(), "Przegrzanie / dochladzanie", positive=True
        )
        length_m = _parse_finite_float(self.length_m_var.get(), "Dlugosc rury", positive=True)
        elev_m = _parse_finite_float(self.elevation_m_var.get(), "Roznica wysokosci")
        flow_val = _parse_finite_float(self.flow_value_var.get(), "Strumien masy", positive=True)

        form_in = GuiCalculationInput(
            medium_kind="refrigerant",
            fluid_name=self.fluid_var.get().strip() or POPULAR_REFRIGERANTS[0],
            pipe_id=pipe_id,
            p_in=p_in,
            p_unit="bar(a)",
            p_atm_pa=STANDARD_ATMOSPHERE_PA,
            state_mode=self.state_mode_var.get().strip() or "superheat",
            state_value=state_val,
            length_m=length_m,
            elevation_change_m=elev_m,
            flow_mode=self.flow_mode_var.get().strip() or "mass",
            flow_value=flow_val,
            flow_unit=self.flow_unit_var.get().strip() or "kg/h",
            fittings=self._loaded_fittings,
            out_p_unit="bar(a)",
            out_dp_unit="kPa",
        )
        output = calculate_from_form(form_in, repo=self._catalog_repo)
        self._last_output = output
        self.status_var.set(to_ascii_pl(output.headline))

        if output.result is not None:
            dp_pa = _attr_first(
                output.result, "dp_total_pa", "pressure_drop_pa", "delta_p_pa", default=0.0
            )
            vel = _attr_first(
                output.result, "u_out_m_s", "velocity_out_m_s", "velocity_m_s", default=0.0
            )
            self.dp_kpa_var.set(f"{float(dp_pa) / 1e3:.3f}")
            self.velocity_var.set(f"{float(vel):.2f}")
        else:
            self.dp_kpa_var.set("-")
            self.velocity_var.set("-")

        self.report_text_widget.configure(state="normal")
        self.report_text_widget.delete("1.0", "end")
        self.report_text_widget.insert("1.0", to_ascii_pl(output.report_text))
        self.report_text_widget.configure(state="disabled")
        return output

    def apply_to_selected_edge(self, edge_id: str | None = None) -> bool:
        """Apply selected pipe and length to the target edge via a single Undo/Redo edit."""
        zone = _find_active_zone(self._session)
        if zone is None:
            return False
        target_id = _resolve_selected_edge_id(
            self._session, edge_id, fallback_edge_id=self._last_explicit_edge_id
        )
        if target_id is None or _find_zone_edge(zone, target_id) is None:
            return False

        pipe_id = self.pipe_id_var.get().split("|")[0].strip()
        if not pipe_id:
            raise ModulePanelError("Nie wybrano rury do zastosowania.")
        new_length_m = _parse_finite_float(self.length_m_var.get(), "Dlugosc rury", positive=True)

        try:
            new_pipe = self._catalog_repo.snapshot_pipe(pipe_id)
        except (KeyError, ValueError) as exc:
            cached = self._custom_snapshots.get(pipe_id)
            if cached is None:
                raise ModulePanelError(
                    f"Nie znaleziono rury w katalogu: {to_ascii_pl(pipe_id)}"
                ) from exc
            new_pipe = cached

        def _edit_op(current_zone: ProjectZoneSI) -> ProjectZoneSI:
            current_edge = current_zone.get_edge(target_id)
            updated_edge = replace(current_edge, pipe=new_pipe, length_m=new_length_m)
            return upsert_zone_edge(current_zone, updated_edge)

        self._session.apply_zone_edit(
            zone.zone_id,
            _edit_op,
            f"Szybki odcinek: aktualizacja rury {to_ascii_pl(target_id)}",
        )
        if self._on_project_mutated is not None:
            self._on_project_mutated()
        self.status_var.set(f"Zastosowano rure {to_ascii_pl(pipe_id)} do {to_ascii_pl(target_id)}.")
        return True


class FluidModulePanel(ttk.Frame):
    """CoolProp refrigerant saturation table, state-point calculator, and zone writer."""

    def __init__(
        self,
        master: tk.Misc | None,
        session: ProjectSessionController,
        *,
        on_project_mutated: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, style="CN.TFrame", padding=10)
        _configure_panel_styles(self)
        self._session = session
        self._on_project_mutated = on_project_mutated
        self._last_rows: tuple[SaturationRowSI, ...] = ()
        self._last_state: FluidStateCalcResultSI | None = None

        active_zone = _find_active_zone(session)
        initial_fluid = (
            active_zone.fluid_name
            if active_zone is not None and active_zone.fluid_name
            else POPULAR_REFRIGERANTS[0]
        )

        self.fluid_var = tk.StringVar(value=initial_fluid)
        self.t_min_c_var = tk.StringVar(value="-30.0")
        self.t_max_c_var = tk.StringVar(value="45.0")
        self.step_k_var = tk.StringVar(value="5.0")
        self.reference_var = tk.StringVar(value=SaturationReference.DEW.value)

        self.p_bar_var = tk.StringVar(value="3.50")
        self.point_mode_var = tk.StringVar(value="superheat")
        self.point_value_var = tk.StringVar(value="8.0")

        self.calc_t_c_var = tk.StringVar(value="-")
        self.calc_rho_var = tk.StringVar(value="-")
        self.calc_h_kj_var = tk.StringVar(value="-")
        self.calc_s_kj_var = tk.StringVar(value="-")
        self.calc_phase_var = tk.StringVar(value="-")
        self.status_var = tk.StringVar(value="Gotowy modul czynnika chlodniczego.")

        self._build_ui()

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        ttk.Label(
            self,
            text="Czynnik chlodniczy (CoolProp)",
            style="CNTitle.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        top_box = ttk.LabelFrame(
            self,
            text="Tabela nasycenia",
            style="CN.TLabelframe",
            padding=8,
        )
        top_box.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        top_box.columnconfigure(1, weight=1)
        top_box.columnconfigure(3, weight=1)

        ttk.Label(top_box, text="Czynnik:", style="CN.TLabel").grid(
            row=0, column=0, sticky="w", pady=2
        )
        ttk.Combobox(
            top_box,
            textvariable=self.fluid_var,
            values=list(POPULAR_REFRIGERANTS),
            width=14,
        ).grid(row=0, column=1, sticky="e", pady=2)

        ttk.Label(top_box, text="Odniesienie:", style="CN.TLabel").grid(
            row=0, column=2, sticky="w", padx=(8, 0), pady=2
        )
        ttk.Combobox(
            top_box,
            textvariable=self.reference_var,
            values=[r.value for r in SaturationReference],
            state="readonly",
            width=12,
        ).grid(row=0, column=3, sticky="e", pady=2)

        ttk.Label(top_box, text="T_min [degC]:", style="CN.TLabel").grid(
            row=1, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(top_box, self.t_min_c_var, width=10).grid(
            row=1, column=1, sticky="e", pady=2
        )

        ttk.Label(top_box, text="T_max [degC]:", style="CN.TLabel").grid(
            row=1, column=2, sticky="w", padx=(8, 0), pady=2
        )
        _make_numeric_entry(top_box, self.t_max_c_var, width=10).grid(
            row=1, column=3, sticky="e", pady=2
        )

        ttk.Label(top_box, text="Krok dT [K]:", style="CN.TLabel").grid(
            row=2, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(top_box, self.step_k_var, width=10).grid(
            row=2, column=1, sticky="e", pady=2
        )

        ttk.Button(
            top_box,
            text="Odswiez tabele nasycenia",
            style="CN.TButton",
            command=self.refresh_saturation_table,
        ).grid(row=2, column=2, columnspan=2, sticky="e", pady=2)

        cols = ("p_bar", "t_bub", "t_dew", "glide", "rho_l", "rho_v", "h_lat")
        self.sat_tree = ttk.Treeview(
            top_box,
            columns=cols,
            show="headings",
            height=6,
            style="CN.Treeview",
        )
        headings = (
            ("p_bar", "p_sat [bar]", 82),
            ("t_bub", "T_bub [degC]", 88),
            ("t_dew", "T_dew [degC]", 88),
            ("glide", "Poslizg [K]", 78),
            ("rho_l", "rho_L [kg/m3]", 95),
            ("rho_v", "rho_V [kg/m3]", 95),
            ("h_lat", "r [kJ/kg]", 82),
        )
        for col_id, title, width in headings:
            self.sat_tree.heading(col_id, text=title)
            self.sat_tree.column(col_id, width=width, anchor="e")
        self.sat_tree.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(6, 0))

        pt_box = ttk.LabelFrame(
            self,
            text="Kalkulator punktu stanu",
            style="CN.TLabelframe",
            padding=8,
        )
        pt_box.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        pt_box.columnconfigure(1, weight=1)

        ttk.Label(pt_box, text="Cisnienie p [bar(a)]:", style="CN.TLabel").grid(
            row=0, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(pt_box, self.p_bar_var).grid(row=0, column=1, sticky="e", pady=2)

        ttk.Label(pt_box, text="Drugi parametr:", style="CN.TLabel").grid(
            row=1, column=0, sticky="w", pady=2
        )
        ttk.Combobox(
            pt_box,
            textvariable=self.point_mode_var,
            values=["superheat", "subcooling", "temperature"],
            state="readonly",
            width=16,
        ).grid(row=1, column=1, sticky="e", pady=2)

        ttk.Label(pt_box, text="Wartosc [K lub degC]:", style="CN.TLabel").grid(
            row=2, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(pt_box, self.point_value_var).grid(row=2, column=1, sticky="e", pady=2)

        ttk.Button(
            pt_box,
            text="Oblicz punkt stanu",
            style="CN.TButton",
            command=self.calculate_state_point,
        ).grid(row=3, column=0, columnspan=2, sticky="e", pady=(4, 6))

        readouts = (
            ("Temperatura T [degC]:", self.calc_t_c_var),
            ("Gestosc rho [kg/m3]:", self.calc_rho_var),
            ("Entalpia h [kJ/kg]:", self.calc_h_kj_var),
            ("Entropia s [kJ/(kg*K)]:", self.calc_s_kj_var),
            ("Obszar fazowy:", self.calc_phase_var),
        )
        for offset, (lbl, var) in enumerate(readouts, start=4):
            ttk.Label(pt_box, text=lbl, style="CN.TLabel").grid(
                row=offset, column=0, sticky="w", pady=1
            )
            ttk.Label(pt_box, textvariable=var, style="CNMonoBold.TLabel", anchor="e").grid(
                row=offset, column=1, sticky="e", pady=1
            )

        self.apply_zone_btn = ttk.Button(
            self,
            text="Ustaw czynnik i punkt pracy dla aktywnej strefy",
            style="CN.TButton",
            command=self.apply_to_active_zone,
        )
        self.apply_zone_btn.grid(row=3, column=0, sticky="ew", pady=(0, 4))

        ttk.Label(self, textvariable=self.status_var, style="CN.TLabel").grid(
            row=4, column=0, sticky="w"
        )

    def refresh_saturation_table(self) -> tuple[SaturationRowSI, ...]:
        """Compute saturation table and populate right-aligned numeric Treeview."""
        fluid = self.fluid_var.get().strip()
        if not fluid:
            raise ModulePanelError("Nie wybrano czynnika chlodniczego.")
        t_min_k = _parse_finite_float(self.t_min_c_var.get(), "T_min") + 273.15
        t_max_k = _parse_finite_float(self.t_max_c_var.get(), "T_max") + 273.15
        step_k = _parse_finite_float(self.step_k_var.get(), "Krok dT", positive=True)
        try:
            ref = SaturationReference(self.reference_var.get().strip())
            rows = build_saturation_table_si(
                fluid,
                t_min_k=t_min_k,
                t_max_k=t_max_k,
                step_k=step_k,
                reference=ref,
            )
        except (WorkbenchHelperError, ValueError) as exc:
            raise ModulePanelError(to_ascii_pl(str(exc))) from exc

        for iid in self.sat_tree.get_children():
            self.sat_tree.delete(iid)
        for idx, row in enumerate(rows):
            self.sat_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    f"{row.p_sat_pa / 1e5:.3f}",
                    f"{row.t_bubble_k - 273.15:.2f}",
                    f"{row.t_dew_k - 273.15:.2f}",
                    f"{row.glide_k:.2f}",
                    f"{row.rho_liq_kg_m3:.2f}",
                    f"{row.rho_vap_kg_m3:.3f}",
                    f"{row.h_latent_j_kg / 1e3:.2f}",
                ),
            )
        self._last_rows = rows
        self.status_var.set(
            f"Tabela nasycenia {to_ascii_pl(fluid)}: {len(rows)} wierszy."
        )
        return rows

    def calculate_state_point(self) -> FluidStateCalcResultSI | None:
        """Evaluate thermodynamic state point from form parameters."""
        fluid = self.fluid_var.get().strip()
        if not fluid:
            self.status_var.set("Blad: brak nazwy czynnika.")
            self._last_state = None
            return None
        try:
            p_pa = _parse_finite_float(self.p_bar_var.get(), "Cisnienie", positive=True) * 1e5
            mode = self.point_mode_var.get().strip()
            val = _parse_finite_float(self.point_value_var.get(), "Wartosc stanu")

            if mode == "superheat":
                res = evaluate_fluid_point_si(fluid, p_pa, superheat_k=val)
            elif mode == "subcooling":
                res = evaluate_fluid_point_si(fluid, p_pa, subcooling_k=val)
            elif mode == "temperature":
                res = evaluate_fluid_point_si(fluid, p_pa, t_k=val + 273.15)
            else:
                raise ModulePanelError(f"Nieznany tryb punktu stanu: {to_ascii_pl(mode)}")
        except (ModulePanelError, WorkbenchHelperError, ValueError) as exc:
            self.status_var.set(f"Blad obliczen: {to_ascii_pl(str(exc))}")
            self._last_state = None
            return None

        self._last_state = res
        self.calc_t_c_var.set(f"{res.t_k - 273.15:.2f}")
        self.calc_rho_var.set(f"{res.rho_kg_m3:.3f}")
        self.calc_h_kj_var.set(f"{res.h_j_kg / 1e3:.2f}")
        self.calc_s_kj_var.set(f"{res.s_j_kg_k / 1e3:.4f}")
        self.calc_phase_var.set(to_ascii_pl(res.phase.value))
        self.status_var.set(
            f"Obliczono punkt stanu dla {to_ascii_pl(res.fluid)} ({to_ascii_pl(res.phase.value)})."
        )
        return res

    def apply_to_active_zone(self) -> bool:
        """Write fluid name and root operating state into active zone via Undo/Redo."""
        zone = _find_active_zone(self._session)
        if zone is None:
            return False

        state = self.calculate_state_point()
        if state is None:
            return False

        mode = self.point_mode_var.get().strip()
        val = _parse_finite_float(self.point_value_var.get(), "Wartosc stanu")
        if mode == "superheat":
            thermal = ThermalBoundarySpecSI(superheat_k=val)
        elif mode == "subcooling":
            thermal = ThermalBoundarySpecSI(subcooling_k=val)
        else:
            thermal = ThermalBoundarySpecSI(t_k=state.t_k)

        def _edit_op(current_zone: ProjectZoneSI) -> ProjectZoneSI:
            updated_calc = replace(
                current_zone.calculation,
                root_pressure_pa=state.p_abs_pa,
                root_thermal=thermal,
            )
            return replace(
                current_zone,
                fluid_name=state.fluid,
                secondary_fluid=None,
                calculation=updated_calc,
            )

        self._session.apply_zone_edit(
            zone.zone_id,
            _edit_op,
            f"Czynnik: ustawienie {to_ascii_pl(state.fluid)} dla strefy",
        )
        if self._on_project_mutated is not None:
            self._on_project_mutated()
        self.status_var.set(
            f"Zapisano czynnik {to_ascii_pl(state.fluid)} do strefy {to_ascii_pl(zone.zone_id)}."
        )
        return True


__all__ = [
    "WORKBENCH_MODULE_KEYS",
    "FluidModulePanel",
    "ModulePanelError",
    "QuickPipeModulePanel",
    "to_ascii_pl",
]