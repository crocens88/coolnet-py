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
from pathlib import Path
from tkinter import ttk
from typing import Any, Final

from coolnet.catalog.models import FittingSpecSI, PipeSnapshotSI, PipeSpecSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_solver import ThermalBoundarySpecSI
from coolnet.core.pipe_solver import BoundaryStateInputSI
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.thermo import SaturationReference
from coolnet.core.units import STANDARD_ATMOSPHERE_PA
from coolnet.project.models import ProjectEdgeSI, ProjectZoneSI, upsert_zone_edge
from coolnet.project.templates import (
    ProjectTemplateId,
    ProjectTemplateInfo,
    list_factory_templates,
)
from coolnet.ui.bom_opex import (
    BomOpexError,
    OpexComparisonResult,
    PriceCatalog,
    ProjectBomCostReport,
    compare_pipe_opex_capex,
    compute_project_bom_and_cost,
    default_price_catalog,
    export_price_catalog_csv,
    import_price_catalog_csv,
    load_price_catalog_json,
    save_price_catalog_json,
)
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
    ValveLossConversionSI,
    WorkbenchHelperError,
    apply_pipe_to_edge,
    build_saturation_table_si,
    convert_local_loss_metrics_si,
    evaluate_fluid_point_si,
)

WORKBENCH_MODULE_KEYS: Final[tuple[str, ...]] = (
    "start",
    "network",
    "quick_pipe",
    "fluid",
    "fittings",
    "bom",
    "opex",
    "compliance",
)

_WORKING_MODULE_TILES: Final[tuple[tuple[str, str, str], ...]] = (
    (
        "network",
        "Siec rurociagow",
        "Edytor grafu stref, obliczenia sieciowe i diagnostyka",
    ),
    (
        "quick_pipe",
        "Szybki odcinek",
        "Pojedyncza rura z dwukierunkowa synchronizacja ze strefa",
    ),
    (
        "fluid",
        "Czynnik (CoolProp)",
        "Tabela nasycenia, kalkulator punktu stanu i zapis do strefy",
    ),
    (
        "fittings",
        "Armatura (Kv / zeta)",
        "Przelicznik Kv <-> zeta <-> Leq oraz koszyk oporow miejscowych",
    ),
    (
        "bom",
        "BOM i Wycena",
        "Zestawienie rur, armatury, ladunku CO2e oraz cennik CAPEX",
    ),
    (
        "opex",
        "OPEX / Dobor ekon.",
        "Porownanie sasiednich srednic, SPBT i ochrona powrotu oleju",
    ),
    (
        "compliance",
        "Zgodnosc normowa",
        "Ocena EN 378, F-gaz (UE 2024/573) oraz klasyfikacja PED 2014/68/UE",
    ),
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


class StartModulePanel(ttk.Frame):
    """Welcome workbench screen with module tiles, factory templates, and recent files."""

    def __init__(
        self,
        master: tk.Misc | None = None,
        *,
        on_navigate_module: Callable[[str], None] | None = None,
        on_open_template: Callable[[ProjectTemplateId], None] | None = None,
        on_open_recent: Callable[[Path], None] | None = None,
        recent_files: Sequence[Path | str] = (),
    ) -> None:
        super().__init__(master, style="CN.TFrame", padding=10)
        _configure_panel_styles(self)
        self._on_navigate_module = on_navigate_module
        self._on_open_template = on_open_template
        self._on_open_recent = on_open_recent
        self._templates: tuple[ProjectTemplateInfo, ...] = list_factory_templates()
        self._recent_files: tuple[Path, ...] = ()

        self._build_ui()
        self.set_recent_files(recent_files)

    @property
    def recent_files(self) -> tuple[Path, ...]:
        """Return currently configured recent project paths."""
        return self._recent_files

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        header = ttk.Frame(self, style="CN.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        header.columnconfigure(0, weight=1)

        ttk.Label(
            header,
            text="CoolNet Workbench - Ekran startowy",
            style="CNTitle.TLabel",
        ).grid(row=0, column=0, sticky="w")

        self.new_project_btn = ttk.Button(
            header,
            text="Nowy projekt",
            style="CN.TButton",
            command=lambda: self.trigger_template(ProjectTemplateId.EMPTY),
        )
        self.new_project_btn.grid(row=0, column=1, sticky="e")

        tiles_box = ttk.LabelFrame(
            self,
            text=f"Moduly robocze ({len(_WORKING_MODULE_TILES)})",
            style="CN.TLabelframe",
            padding=8,
        )
        tiles_box.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        tiles_box.columnconfigure(0, weight=1)
        tiles_box.columnconfigure(1, weight=1)

        self._tile_buttons: dict[str, ttk.Button] = {}
        for idx, (mod_key, title, desc) in enumerate(_WORKING_MODULE_TILES):
            r_idx, c_idx = divmod(idx, 2)
            card = ttk.LabelFrame(
                tiles_box,
                text=to_ascii_pl(title),
                style="CN.TLabelframe",
                padding=6,
            )
            card.grid(row=r_idx, column=c_idx, sticky="nsew", padx=4, pady=4)
            card.columnconfigure(0, weight=1)

            ttk.Label(
                card,
                text=to_ascii_pl(desc),
                style="CN.TLabel",
                wraplength=240,
            ).grid(row=0, column=0, sticky="w", pady=(0, 4))

            btn = ttk.Button(
                card,
                text=f"Otworz: {to_ascii_pl(title)}",
                style="CN.TButton",
                command=lambda k=mod_key: self.trigger_module(k),
            )
            btn.grid(row=1, column=0, sticky="e")
            self._tile_buttons[mod_key] = btn

        tpl_box = ttk.LabelFrame(
            self,
            text="Szablony fabryczne",
            style="CN.TLabelframe",
            padding=8,
        )
        tpl_box.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        tpl_box.columnconfigure(0, weight=1)

        self.template_tree = ttk.Treeview(
            tpl_box,
            columns=("title", "zones", "description"),
            show="headings",
            height=5,
            style="CN.Treeview",
        )
        self.template_tree.heading("title", text="Szablon")
        self.template_tree.heading("zones", text="Strefy")
        self.template_tree.heading("description", text="Opis")
        self.template_tree.column("title", width=170, anchor="w")
        self.template_tree.column("zones", width=65, anchor="e")
        self.template_tree.column("description", width=280, anchor="w")
        self.template_tree.grid(row=0, column=0, sticky="ew")

        for tpl in self._templates:
            self.template_tree.insert(
                "",
                "end",
                iid=tpl.template_id.value,
                values=(
                    to_ascii_pl(tpl.title),
                    f"{tpl.zone_count:d}",
                    to_ascii_pl(tpl.description),
                ),
            )
        if self._templates:
            self.template_tree.selection_set(self._templates[0].template_id.value)

        ttk.Button(
            tpl_box,
            text="Utworz z wybranego szablonu",
            style="CN.TButton",
            command=self._open_selected_template,
        ).grid(row=1, column=0, sticky="e", pady=(6, 0))

        recent_box = ttk.LabelFrame(
            self,
            text="Ostatnie pliki",
            style="CN.TLabelframe",
            padding=8,
        )
        recent_box.grid(row=3, column=0, sticky="nsew")
        recent_box.columnconfigure(0, weight=1)

        self.recent_tree = ttk.Treeview(
            recent_box,
            columns=("nr", "name", "path"),
            show="headings",
            height=4,
            style="CN.Treeview",
        )
        self.recent_tree.heading("nr", text="Lp")
        self.recent_tree.heading("name", text="Plik")
        self.recent_tree.heading("path", text="Sciezka")
        self.recent_tree.column("nr", width=45, anchor="e")
        self.recent_tree.column("name", width=150, anchor="w")
        self.recent_tree.column("path", width=310, anchor="w")
        self.recent_tree.grid(row=0, column=0, sticky="ew")

        ttk.Button(
            recent_box,
            text="Otworz wybrany plik",
            style="CN.TButton",
            command=self._open_selected_recent,
        ).grid(row=1, column=0, sticky="e", pady=(6, 0))

    def set_recent_files(self, paths: Sequence[Path | str]) -> None:
        """Replace the displayed recent project files list."""
        self._recent_files = tuple(Path(p) for p in paths)
        for iid in self.recent_tree.get_children():
            self.recent_tree.delete(iid)
        for idx, path in enumerate(self._recent_files):
            self.recent_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    f"{idx + 1:d}",
                    to_ascii_pl(path.name),
                    to_ascii_pl(str(path)),
                ),
            )
        if self._recent_files:
            self.recent_tree.selection_set("0")

    def trigger_module(self, key: str) -> None:
        """Navigate to a workbench module by key."""
        if key not in WORKBENCH_MODULE_KEYS:
            raise ModulePanelError(f"Nieznany klucz modulu: {to_ascii_pl(key)}")
        if self._on_navigate_module is not None:
            self._on_navigate_module(key)

    def trigger_template(self, template_id: ProjectTemplateId) -> None:
        """Open a factory template by ProjectTemplateId."""
        try:
            resolved = ProjectTemplateId(template_id)
        except ValueError as exc:
            raise ModulePanelError(
                f"Nieznany szablon fabryczny: {to_ascii_pl(str(template_id))}"
            ) from exc
        if self._on_open_template is not None:
            self._on_open_template(resolved)

    def trigger_recent(self, path: Path | str) -> None:
        """Invoke the recent-file callback for the given path."""
        resolved = Path(path)
        if self._on_open_recent is not None:
            self._on_open_recent(resolved)

    def _open_selected_template(self) -> None:
        sel = self.template_tree.selection()
        if sel:
            self.trigger_template(ProjectTemplateId(sel[0]))

    def _open_selected_recent(self) -> None:
        sel = self.recent_tree.selection()
        if sel:
            idx = int(sel[0])
            if 0 <= idx < len(self._recent_files):
                self.trigger_recent(self._recent_files[idx])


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


@dataclass(frozen=True, slots=True)
class _BasketItem:
    label: str
    quantity: int
    unit_zeta: float

    @property
    def total_zeta(self) -> float:
        return self.quantity * self.unit_zeta


class FittingsModulePanel(ttk.Frame):
    """Local pressure-loss converter (Kv <-> zeta <-> Leq) and fitting basket for an edge."""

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
        self._fittings: tuple[FittingSpecSI, ...] = catalog_repo.list_fittings()
        self._last_conversion: ValveLossConversionSI | None = None
        self._basket: list[_BasketItem] = []

        self.d_in_mm_var = tk.StringVar(value="25.0")
        self.roughness_mm_var = tk.StringVar(value="0.0015")
        self.metric_mode_var = tk.StringVar(value="kv")
        self.metric_val_var = tk.StringVar(value="8.0")
        self.item_label_var = tk.StringVar(value="Zawor odcinajacy")
        self.item_qty_var = tk.StringVar(value="1")

        self.out_zeta_var = tk.StringVar(value="-")
        self.out_kv_var = tk.StringVar(value="-")
        self.out_leq_m_var = tk.StringVar(value="-")
        self.out_leq_d_var = tk.StringVar(value="-")
        self.basket_sum_var = tk.StringVar(value="0.0000")
        self.status_var = tk.StringVar(value="Gotowy przelicznik armatury.")

        self._build_ui()

    @property
    def basket_zeta_sum(self) -> float:
        """Return total zeta accumulated in the fittings basket."""
        return float(sum(item.total_zeta for item in self._basket))

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        ttk.Label(
            self,
            text="Armatura i opory miejscowe (Kv / zeta / Leq)",
            style="CNTitle.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        conv_box = ttk.LabelFrame(
            self,
            text="Przelicznik Kv <-> zeta <-> Leq",
            style="CN.TLabelframe",
            padding=8,
        )
        conv_box.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        conv_box.columnconfigure(1, weight=1)

        ttk.Label(conv_box, text="Srednica wew. d_w [mm]:", style="CN.TLabel").grid(
            row=0, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(conv_box, self.d_in_mm_var).grid(row=0, column=1, sticky="e", pady=2)

        ttk.Label(conv_box, text="Chropowatosc k [mm]:", style="CN.TLabel").grid(
            row=1, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(conv_box, self.roughness_mm_var).grid(
            row=1, column=1, sticky="e", pady=2
        )

        ttk.Label(conv_box, text="Wielkosc wejsciowa:", style="CN.TLabel").grid(
            row=2, column=0, sticky="w", pady=2
        )
        ttk.Combobox(
            conv_box,
            textvariable=self.metric_mode_var,
            values=["kv", "zeta", "leq_m", "leq_over_d"],
            state="readonly",
            width=16,
        ).grid(row=2, column=1, sticky="e", pady=2)

        ttk.Label(conv_box, text="Wartosc parametru:", style="CN.TLabel").grid(
            row=3, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(conv_box, self.metric_val_var).grid(row=3, column=1, sticky="e", pady=2)

        if self._fittings:
            ttk.Label(conv_box, text="Wzorzec z katalogu:", style="CN.TLabel").grid(
                row=4, column=0, sticky="w", pady=2
            )
            self._catalog_combo = ttk.Combobox(
                conv_box,
                values=[f"{f.fitting_id} | {to_ascii_pl(f.name)}" for f in self._fittings],
                state="readonly",
                width=26,
            )
            self._catalog_combo.grid(row=4, column=1, sticky="e", pady=2)
            self._catalog_combo.bind("<<ComboboxSelected>>", self._on_catalog_fitting_picked)

        ttk.Button(
            conv_box,
            text="Przelicz opor miejscowy",
            style="CN.TButton",
            command=self.convert_current_input,
        ).grid(row=5, column=0, columnspan=2, sticky="e", pady=(4, 6))

        for r_idx, (lbl, var) in enumerate(
            (
                ("Wspolczynnik zeta [-]:", self.out_zeta_var),
                ("Wspolczynnik Kv [m3/h]:", self.out_kv_var),
                ("Dlugosc rownowazna Leq [m]:", self.out_leq_m_var),
                ("Stosunek Leq / D [-]:", self.out_leq_d_var),
            ),
            start=6,
        ):
            ttk.Label(conv_box, text=lbl, style="CN.TLabel").grid(
                row=r_idx, column=0, sticky="w", pady=1
            )
            ttk.Label(conv_box, textvariable=var, style="CNMonoBold.TLabel", anchor="e").grid(
                row=r_idx, column=1, sticky="e", pady=1
            )

        basket_box = ttk.LabelFrame(
            self,
            text="Koszyk wybranych elementow",
            style="CN.TLabelframe",
            padding=8,
        )
        basket_box.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        basket_box.columnconfigure(1, weight=1)

        ttk.Label(basket_box, text="Opis elementu:", style="CN.TLabel").grid(
            row=0, column=0, sticky="w", pady=2
        )
        ttk.Entry(basket_box, textvariable=self.item_label_var, width=22, font=_FONT_LABEL).grid(
            row=0, column=1, sticky="e", pady=2
        )

        ttk.Label(basket_box, text="Ilosc [szt]:", style="CN.TLabel").grid(
            row=1, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(basket_box, self.item_qty_var, width=8).grid(
            row=1, column=1, sticky="e", pady=2
        )

        btn_row = ttk.Frame(basket_box, style="CN.TFrame")
        btn_row.grid(row=2, column=0, columnspan=2, sticky="e", pady=(4, 6))
        ttk.Button(
            btn_row,
            text="Dodaj do koszyka",
            style="CN.TButton",
            command=lambda: self.add_converted_to_basket(
                self.item_label_var.get().strip() or "Element"
            ),
        ).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(
            btn_row,
            text="Wyczysc koszyk",
            style="CN.TButton",
            command=self.clear_basket,
        ).grid(row=0, column=1)

        self.basket_tree = ttk.Treeview(
            basket_box,
            columns=("label", "qty", "zeta_u", "zeta_tot"),
            show="headings",
            height=4,
            style="CN.Treeview",
        )
        self.basket_tree.heading("label", text="Element")
        self.basket_tree.heading("qty", text="Szt")
        self.basket_tree.heading("zeta_u", text="zeta_jedn")
        self.basket_tree.heading("zeta_tot", text="zeta_suma")
        self.basket_tree.column("label", width=165, anchor="w")
        self.basket_tree.column("qty", width=55, anchor="e")
        self.basket_tree.column("zeta_u", width=90, anchor="e")
        self.basket_tree.column("zeta_tot", width=95, anchor="e")
        self.basket_tree.grid(row=3, column=0, columnspan=2, sticky="ew")

        ttk.Label(basket_box, text="Suma zeta koszyka [-]:", style="CN.TLabel").grid(
            row=4, column=0, sticky="w", pady=(6, 0)
        )
        ttk.Label(
            basket_box, textvariable=self.basket_sum_var, style="CNMonoBold.TLabel", anchor="e"
        ).grid(row=4, column=1, sticky="e", pady=(6, 0))

        ttk.Button(
            self,
            text="Dodaj sume oporow do zaznaczonej rury",
            style="CN.TButton",
            command=self.apply_sum_to_selected_edge,
        ).grid(row=3, column=0, sticky="ew", pady=(0, 4))

        ttk.Label(self, textvariable=self.status_var, style="CN.TLabel").grid(
            row=4, column=0, sticky="w"
        )

    def _on_catalog_fitting_picked(self, _event: object) -> None:
        raw = self._catalog_combo.get()
        fid = raw.split("|")[0].strip()
        for fit in self._fittings:
            if fit.fitting_id == fid:
                mode_val = fit.model_type.value
                if mode_val in ("kv", "zeta", "leq_m", "leq_over_d"):
                    self.metric_mode_var.set(mode_val)
                    self.metric_val_var.set(f"{fit.parameter_value:g}")
                    self.item_label_var.set(to_ascii_pl(fit.name))
                break

    def convert_current_input(self) -> ValveLossConversionSI | None:
        """Convert entered Kv / zeta / Leq metric into full local-loss metrics."""
        try:
            d_in_m = (
                _parse_finite_float(self.d_in_mm_var.get(), "Srednica wew.", positive=True) * 1e-3
            )
            rough_m = (
                _parse_finite_float(
                    self.roughness_mm_var.get(), "Chropowatosc", non_negative=True
                )
                * 1e-3
            )
            mode = self.metric_mode_var.get().strip()
            val = _parse_finite_float(self.metric_val_var.get(), "Wartosc parametru", positive=True)

            kwargs: dict[str, float] = {}
            if mode == "kv":
                kwargs["kv_m3_h"] = val
            elif mode == "zeta":
                kwargs["zeta"] = val
            elif mode == "leq_m":
                kwargs["leq_m"] = val
            elif mode == "leq_over_d":
                kwargs["leq_over_d"] = val
            else:
                raise ModulePanelError(f"Nieznana metryka oporu: {to_ascii_pl(mode)}")

            conv = convert_local_loss_metrics_si(d_in_m, roughness_m=rough_m, **kwargs)
        except (ModulePanelError, WorkbenchHelperError, ValueError) as exc:
            self.status_var.set(f"Blad przeliczenia: {to_ascii_pl(str(exc))}")
            self._last_conversion = None
            return None

        self._last_conversion = conv
        self.out_zeta_var.set(f"{conv.zeta:.4f}")
        self.out_kv_var.set(f"{conv.kv_m3_h:.3f}" if conv.kv_m3_h is not None else "-")
        self.out_leq_m_var.set(f"{conv.leq_m:.3f}")
        self.out_leq_d_var.set(f"{conv.leq_over_d:.1f}")
        self.status_var.set("Przeliczono parametry oporu miejscowego.")
        return conv

    def add_converted_to_basket(self, label: str = "Element") -> float:
        """Add last (or freshly evaluated) local-loss item to the basket and return sum."""
        conv = self._last_conversion
        if conv is None:
            conv = self.convert_current_input()
        if conv is None:
            raise ModulePanelError("Brak poprawnego przeliczenia oporu do dodania do koszyka.")

        qty_float = _parse_finite_float(self.item_qty_var.get(), "Ilosc", positive=True)
        qty = max(1, int(round(qty_float)))
        clean_label = to_ascii_pl(label.strip() or "Element")
        self._basket.append(_BasketItem(label=clean_label, quantity=qty, unit_zeta=conv.zeta))
        self._refresh_basket_view()
        return self.basket_zeta_sum

    def clear_basket(self) -> None:
        """Empty all items from the fittings basket."""
        self._basket.clear()
        self._refresh_basket_view()
        self.status_var.set("Wyczyszczono koszyk armatury.")

    def _refresh_basket_view(self) -> None:
        for iid in self.basket_tree.get_children():
            self.basket_tree.delete(iid)
        for idx, item in enumerate(self._basket):
            self.basket_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    item.label,
                    f"{item.quantity:d}",
                    f"{item.unit_zeta:.4f}",
                    f"{item.total_zeta:.4f}",
                ),
            )
        self.basket_sum_var.set(f"{self.basket_zeta_sum:.4f}")

    def apply_sum_to_selected_edge(self, edge_id: str | None = None) -> bool:
        """Increment edge.zeta_extra by basket_zeta_sum via Undo/Redo."""
        delta_zeta = self.basket_zeta_sum
        if delta_zeta <= 0.0:
            return False
        zone = _find_active_zone(self._session)
        if zone is None:
            return False
        target_id = _resolve_selected_edge_id(self._session, edge_id)
        if target_id is None or _find_zone_edge(zone, target_id) is None:
            return False

        def _edit_op(current_zone: ProjectZoneSI) -> ProjectZoneSI:
            current_edge = current_zone.get_edge(target_id)
            updated_edge = replace(
                current_edge,
                zeta_extra=current_edge.zeta_extra + delta_zeta,
            )
            return upsert_zone_edge(current_zone, updated_edge)

        self._session.apply_zone_edit(
            zone.zone_id,
            _edit_op,
            f"Armatura: dodanie d_zeta={delta_zeta:.3f} do {to_ascii_pl(target_id)}",
        )
        if self._on_project_mutated is not None:
            self._on_project_mutated()
        self.status_var.set(
            f"Dodano zeta={delta_zeta:.4f} do rury {to_ascii_pl(target_id)}."
        )
        return True


class BomCostModulePanel(ttk.Frame):
    """Bill of Materials, refrigerant CO2e charge, and CAPEX panel with live-sync."""

    def __init__(
        self,
        master: tk.Misc | None,
        session: ProjectSessionController,
        *,
        price_catalog: PriceCatalog | None = None,
    ) -> None:
        super().__init__(master, style="CN.TFrame", padding=10)
        _configure_panel_styles(self)
        self._session = session
        self._price_catalog: PriceCatalog = (
            price_catalog if price_catalog is not None else default_price_catalog()
        )
        self._last_report: ProjectBomCostReport | None = None

        self.live_sync_var = tk.BooleanVar(value=True)
        self.pipe_spare_pct_var = tk.StringVar(value="10.0")
        self.fitting_spare_pct_var = tk.StringVar(value="5.0")
        self.insulate_discharge_var = tk.BooleanVar(value=False)

        self.charge_kg_var = tk.StringVar(value="-")
        self.co2e_t_var = tk.StringVar(value="-")
        self.pipes_capex_var = tk.StringVar(value="-")
        self.insul_capex_var = tk.StringVar(value="-")
        self.fittings_capex_var = tk.StringVar(value="-")
        self.fluid_capex_var = tk.StringVar(value="-")
        self.total_capex_var = tk.StringVar(value="-")
        self.status_var = tk.StringVar(value="Gotowy modul BOM i wyceny CAPEX.")

        self._build_ui()

    @property
    def last_report(self) -> ProjectBomCostReport | None:
        """Return the last calculated BOM & CAPEX report."""
        return self._last_report

    @property
    def price_catalog(self) -> PriceCatalog:
        """Return the active PriceCatalog."""
        return self._price_catalog

    @property
    def live_sync(self) -> bool:
        """Return True when automatic BOM recalculation on session updates is active."""
        return bool(self.live_sync_var.get())

    def set_live_sync(self, enabled: bool) -> None:
        """Enable or disable live synchronization with the active network."""
        self.live_sync_var.set(bool(enabled))

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        ttk.Label(
            self,
            text="BOM i Wycena projektu (CAPEX + CO2e)",
            style="CNTitle.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        cfg_box = ttk.LabelFrame(
            self,
            text="Opcje zestawienia i zapas montazowy",
            style="CN.TLabelframe",
            padding=8,
        )
        cfg_box.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        cfg_box.columnconfigure(1, weight=1)
        cfg_box.columnconfigure(3, weight=1)

        ttk.Checkbutton(
            cfg_box,
            text="Live-sync z aktywna siecia",
            variable=self.live_sync_var,
            style="CN.TCheckbutton",
        ).grid(row=0, column=0, columnspan=2, sticky="w")

        ttk.Checkbutton(
            cfg_box,
            text="Izoluj tloczenie",
            variable=self.insulate_discharge_var,
            style="CN.TCheckbutton",
        ).grid(row=0, column=2, columnspan=2, sticky="e")

        ttk.Label(cfg_box, text="Zapas rur [%]:", style="CN.TLabel").grid(
            row=1, column=0, sticky="w", pady=2
        )
        _make_numeric_entry(cfg_box, self.pipe_spare_pct_var, width=8).grid(
            row=1, column=1, sticky="e", pady=2
        )

        ttk.Label(cfg_box, text="Zapas armatury [%]:", style="CN.TLabel").grid(
            row=1, column=2, sticky="w", padx=(8, 0), pady=2
        )
        _make_numeric_entry(cfg_box, self.fitting_spare_pct_var, width=8).grid(
            row=1, column=3, sticky="e", pady=2
        )

        ttk.Button(
            cfg_box,
            text="Przelicz BOM i CAPEX",
            style="CN.TButton",
            command=self.refresh_bom,
        ).grid(row=2, column=0, columnspan=4, sticky="e", pady=(4, 0))

        pipes_box = ttk.LabelFrame(
            self,
            text="Zestawienie rur",
            style="CN.TLabelframe",
            padding=6,
        )
        pipes_box.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        pipes_box.columnconfigure(0, weight=1)

        self.pipe_tree = ttk.Treeview(
            pipes_box,
            columns=("pipe", "l_net", "l_gross", "mass", "capex"),
            show="headings",
            height=4,
            style="CN.Treeview",
        )
        for cid, heading, width, anchor in (
            ("pipe", "Rura", 150, "w"),
            ("l_net", "L_net [m]", 80, "e"),
            ("l_gross", "L_brut [m]", 85, "e"),
            ("mass", "Masa [kg]", 80, "e"),
            ("capex", "Koszt", 90, "e"),
        ):
            self.pipe_tree.heading(cid, text=heading)
            self.pipe_tree.column(cid, width=width, anchor=anchor)
        self.pipe_tree.grid(row=0, column=0, sticky="ew")

        fit_box = ttk.LabelFrame(
            self,
            text="Zestawienie armatury",
            style="CN.TLabelframe",
            padding=6,
        )
        fit_box.grid(row=3, column=0, sticky="ew", pady=(0, 6))
        fit_box.columnconfigure(0, weight=1)

        self.fitting_tree = ttk.Treeview(
            fit_box,
            columns=("fitting", "q_net", "q_gross", "capex"),
            show="headings",
            height=3,
            style="CN.Treeview",
        )
        for cid, heading, width, anchor in (
            ("fitting", "Armatura", 210, "w"),
            ("q_net", "Szt net", 80, "e"),
            ("q_gross", "Szt brut", 85, "e"),
            ("capex", "Koszt", 95, "e"),
        ):
            self.fitting_tree.heading(cid, text=heading)
            self.fitting_tree.column(cid, width=width, anchor=anchor)
        self.fitting_tree.grid(row=0, column=0, sticky="ew")

        sum_box = ttk.LabelFrame(
            self,
            text="Ladunek czynnika i podsumowanie CAPEX",
            style="CN.TLabelframe",
            padding=8,
        )
        sum_box.grid(row=4, column=0, sticky="ew")
        sum_box.columnconfigure(1, weight=1)

        summary_items = (
            ("Ladunek czynnika [kg]:", self.charge_kg_var),
            ("Ekwiwalent emisji [t CO2e]:", self.co2e_t_var),
            ("CAPEX rury:", self.pipes_capex_var),
            ("CAPEX izolacja:", self.insul_capex_var),
            ("CAPEX armatura:", self.fittings_capex_var),
            ("CAPEX czynnik:", self.fluid_capex_var),
            ("CAPEX razem (znany):", self.total_capex_var),
        )
        for idx, (lbl, var) in enumerate(summary_items):
            ttk.Label(sum_box, text=lbl, style="CN.TLabel").grid(
                row=idx, column=0, sticky="w", pady=1
            )
            ttk.Label(sum_box, textvariable=var, style="CNMonoBold.TLabel", anchor="e").grid(
                row=idx, column=1, sticky="e", pady=1
            )

        ttk.Label(self, textvariable=self.status_var, style="CN.TLabel").grid(
            row=5, column=0, sticky="w", pady=(4, 0)
        )

    def refresh_bom(self) -> ProjectBomCostReport:
        """Compute full BOM, refrigerant CO2e, and CAPEX report for current project."""
        pipe_spare = (
            _parse_finite_float(self.pipe_spare_pct_var.get(), "Zapas rur", non_negative=True)
            / 100.0
        )
        fit_spare = (
            _parse_finite_float(
                self.fitting_spare_pct_var.get(), "Zapas armatury", non_negative=True
            )
            / 100.0
        )
        snap = self._session.calc_snapshot()
        calc_report = getattr(snap, "report", None)

        try:
            bom = compute_project_bom_and_cost(
                self._session.project,
                report=calc_report,
                catalog=self._price_catalog,
                pipe_spare_factor=pipe_spare,
                fitting_spare_factor=fit_spare,
                insulate_discharge=bool(self.insulate_discharge_var.get()),
            )
        except (BomOpexError, ValueError) as exc:
            raise ModulePanelError(to_ascii_pl(str(exc))) from exc

        self._last_report = bom
        self._populate_bom_views(bom)
        return bom

    def _populate_bom_views(self, bom: ProjectBomCostReport) -> None:
        cur = to_ascii_pl(self._price_catalog.currency)
        for iid in self.pipe_tree.get_children():
            self.pipe_tree.delete(iid)
        for idx, row in enumerate(bom.pipe_rows):
            label = str(_attr_first(row, "label", "pipe_label", "pipe_id", default="Rura"))
            l_net = float(_attr_first(row, "net_length_m", "length_net_m", default=0.0))
            l_gross = float(_attr_first(row, "gross_length_m", "length_gross_m", default=0.0))
            mass = float(
                _attr_first(
                    row, "dry_mass_gross_kg", "gross_mass_kg", "dry_mass_kg", default=0.0
                )
            )
            cost = float(
                _attr_first(row, "total_capex", "pipe_capex", "total_cost", default=0.0)
            )
            self.pipe_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    to_ascii_pl(label),
                    f"{l_net:.2f}",
                    f"{l_gross:.2f}",
                    f"{mass:.2f}",
                    f"{cost:.2f} {cur}",
                ),
            )

        for iid in self.fitting_tree.get_children():
            self.fitting_tree.delete(iid)
        for idx, row in enumerate(bom.fitting_rows):
            name = str(_attr_first(row, "name", "fitting_name", "fitting_id", default="Element"))
            q_net = float(_attr_first(row, "net_quantity", "net_count", "count", default=0.0))
            q_gross = float(
                _attr_first(row, "gross_quantity", "gross_count", "quantity", default=0.0)
            )
            cost = float(
                _attr_first(row, "total_capex", "fittings_capex", "total_cost", default=0.0)
            )
            self.fitting_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(
                    to_ascii_pl(name),
                    f"{q_net:g}",
                    f"{q_gross:g}",
                    f"{cost:.2f} {cur}",
                ),
            )

        self.charge_kg_var.set(
            f"{bom.total_fluid_charge_kg:.3f}" if bom.total_fluid_charge_kg is not None else "-"
        )
        self.co2e_t_var.set(
            f"{bom.total_co2e_tonnes:.4f}" if bom.total_co2e_tonnes is not None else "-"
        )
        self.pipes_capex_var.set(f"{bom.pipes_capex:.2f} {cur}")
        self.insul_capex_var.set(f"{bom.insulation_capex:.2f} {cur}")
        self.fittings_capex_var.set(f"{bom.fittings_capex:.2f} {cur}")
        self.fluid_capex_var.set(
            f"{bom.fluid_capex:.2f} {cur}" if bom.fluid_capex is not None else "-"
        )
        self.total_capex_var.set(f"{bom.total_capex_known:.2f} {cur}")
        capex_txt = f"{bom.total_capex_known:.2f} {cur}"
        self.status_var.set(
            f"Odswiezono BOM ({len(bom.pipe_rows)} poz. rur, CAPEX={capex_txt})."
        )

    def on_session_updated(self) -> ProjectBomCostReport | None:
        """Auto-recalculate BOM when live_sync is enabled; otherwise return None."""
        if not self.live_sync:
            return None
        return self.refresh_bom()

    def load_catalog_from_path(self, path: Path | str) -> PriceCatalog:
        """Load price catalog from a .json or .csv file."""
        resolved = Path(path)
        suffix = resolved.suffix.lower()
        try:
            if suffix == ".json":
                catalog = load_price_catalog_json(resolved, missing_ok=False)
            elif suffix == ".csv":
                catalog = import_price_catalog_csv(resolved, base_catalog=self._price_catalog)
            else:
                raise ModulePanelError(
                    f"Nieobslugiwane rozszerzenie cennika: {to_ascii_pl(suffix)}"
                )
        except (BomOpexError, OSError, ValueError) as exc:
            if isinstance(exc, ModulePanelError):
                raise
            raise ModulePanelError(to_ascii_pl(str(exc))) from exc

        self._price_catalog = catalog
        if self.live_sync:
            self.refresh_bom()
        self.status_var.set(f"Wczytano cennik z pliku: {to_ascii_pl(resolved.name)}")
        return catalog

    def save_catalog_to_path(self, path: Path | str) -> Path:
        """Save active price catalog to a .json or .csv file."""
        resolved = Path(path)
        suffix = resolved.suffix.lower()
        try:
            if suffix == ".json":
                saved = save_price_catalog_json(self._price_catalog, resolved)
            elif suffix == ".csv":
                saved = export_price_catalog_csv(self._price_catalog, resolved)
            else:
                raise ModulePanelError(
                    f"Nieobslugiwane rozszerzenie zapisu cennika: {to_ascii_pl(suffix)}"
                )
        except (BomOpexError, OSError, ValueError) as exc:
            if isinstance(exc, ModulePanelError):
                raise
            raise ModulePanelError(to_ascii_pl(str(exc))) from exc

        self.status_var.set(f"Zapisano cennik do pliku: {to_ascii_pl(saved.name)}")
        return saved


class OpexModulePanel(ttk.Frame):
    """Economic diameter selector comparing adjacent pipe sizes (CAPEX vs OPEX & oil return)."""

    def __init__(
        self,
        master: tk.Misc | None,
        session: ProjectSessionController,
        catalog_repo: CatalogRepository,
        *,
        price_catalog: PriceCatalog | None = None,
        on_project_mutated: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, style="CN.TFrame", padding=10)
        _configure_panel_styles(self)
        self._session = session
        self._catalog_repo = catalog_repo
        self._price_catalog: PriceCatalog = (
            price_catalog if price_catalog is not None else default_price_catalog()
        )
        self._on_project_mutated = on_project_mutated

        self._pipes: tuple[PipeSpecSI, ...] = catalog_repo.list_pipes()
        self._pipe_ids: tuple[str, ...] = tuple(p.pipe_id for p in self._pipes)
        self._custom_snapshots: dict[str, PipeSnapshotSI] = {}
        self._loaded_edge_extra: tuple[Any, ...] = ((), 0.0, 0.0, None, 1.0)
        self._last_explicit_edge_id: str | None = None
        self._last_comparison: OpexComparisonResult | None = None

        pipe_a_default = self._pipe_ids[0] if self._pipe_ids else ""
        pipe_b_default = self._pipe_ids[1] if len(self._pipe_ids) > 1 else pipe_a_default

        self.pipe_a_var = tk.StringVar(value=pipe_a_default)
        self.pipe_b_var = tk.StringVar(value=pipe_b_default)
        self.zone_type_var = tk.StringVar(value=PipelineZone.SUCTION.value)
        self.fluid_var = tk.StringVar(value=POPULAR_REFRIGERANTS[0])
        self.length_m_var = tk.StringVar(value="25.0")
        self.mass_flow_kg_h_var = tk.StringVar(value="180.0")
        self.p_bar_var = tk.StringVar(value="3.50")
        self.state_k_var = tk.StringVar(value="8.0")
        self.cooling_kw_var = tk.StringVar(value="20.0")
        self.cop_base_var = tk.StringVar(value="3.0")
        self.max_spbt_var = tk.StringVar(value="5.0")

        self.delta_capex_var = tk.StringVar(value="-")
        self.annual_saving_var = tk.StringVar(value="-")
        self.spbt_var = tk.StringVar(value="-")
        self.winner_var = tk.StringVar(value="-")
        self.reason_var = tk.StringVar(value="-")
        self.status_var = tk.StringVar(value="Gotowy modul porownania OPEX / CAPEX.")

        self._build_ui()

    @property
    def last_comparison(self) -> OpexComparisonResult | None:
        """Return the last evaluated OPEX vs CAPEX comparison result."""
        return self._last_comparison

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)

        ttk.Label(
            self,
            text="OPEX / Dobor ekonomiczny srednicy",
            style="CNTitle.TLabel",
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        bar = ttk.Frame(self, style="CN.TFrame")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(
            bar,
            text="Pobierz z zaznaczonej rury",
            style="CN.TButton",
            command=self.load_from_selected_edge,
        ).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(
            bar,
            text="Porownaj srednice",
            style="CN.TButton",
            command=self.run_comparison,
        ).grid(row=0, column=1, padx=(0, 6))
        ttk.Button(
            bar,
            text="Zastosuj wygrana srednice do rury",
            style="CN.TButton",
            command=self.apply_winner_to_selected_edge,
        ).grid(row=0, column=2)

        form = ttk.LabelFrame(
            self,
            text="Porownywane warianty i warunki pracy",
            style="CN.TLabelframe",
            padding=8,
        )
        form.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="Rura bazowa A (ID):", style="CN.TLabel").grid(
            row=0, column=0, sticky="w", pady=2
        )
        ttk.Combobox(
            form, textvariable=self.pipe_a_var, values=list(self._pipe_ids), width=22
        ).grid(row=0, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Rura sasiednia B (ID):", style="CN.TLabel").grid(
            row=1, column=0, sticky="w", pady=2
        )
        ttk.Combobox(
            form, textvariable=self.pipe_b_var, values=list(self._pipe_ids), width=22
        ).grid(row=1, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Typ strefy:", style="CN.TLabel").grid(
            row=2, column=0, sticky="w", pady=2
        )
        ttk.Combobox(
            form,
            textvariable=self.zone_type_var,
            values=[z.value for z in PipelineZone],
            state="readonly",
            width=18,
        ).grid(row=2, column=1, sticky="e", pady=2)

        ttk.Label(form, text="Czynnik:", style="CN.TLabel").grid(
            row=3, column=0, sticky="w", pady=2
        )
        ttk.Combobox(
            form,
            textvariable=self.fluid_var,
            values=list(POPULAR_REFRIGERANTS),
            width=18,
        ).grid(row=3, column=1, sticky="e", pady=2)

        numeric_fields = (
            ("Dlugosc L [m]:", self.length_m_var),
            ("Strumien masy [kg/h]:", self.mass_flow_kg_h_var),
            ("Cisnienie p [bar(a)]:", self.p_bar_var),
            ("dT_sh / dT_sc [K]:", self.state_k_var),
            ("Wydajnosc chlodnicza Q0 [kW]:", self.cooling_kw_var),
            ("COP bazowy [-]:", self.cop_base_var),
            ("Maks. akceptowalny SPBT [lata]:", self.max_spbt_var),
        )
        for idx, (lbl, var) in enumerate(numeric_fields, start=4):
            ttk.Label(form, text=lbl, style="CN.TLabel").grid(
                row=idx, column=0, sticky="w", pady=2
            )
            _make_numeric_entry(form, var).grid(row=idx, column=1, sticky="e", pady=2)

        res_box = ttk.LabelFrame(
            self,
            text="Wynik analizy ekonomicznej (SPBT i powrot oleju)",
            style="CN.TLabelframe",
            padding=8,
        )
        res_box.grid(row=3, column=0, sticky="nsew")
        res_box.columnconfigure(1, weight=1)

        self.comp_tree = ttk.Treeview(
            res_box,
            columns=("variant", "pipe", "capex", "opex"),
            show="headings",
            height=2,
            style="CN.Treeview",
        )
        for cid, heading, width, anchor in (
            ("variant", "Wariant", 110, "w"),
            ("pipe", "Rura", 140, "w"),
            ("capex", "CAPEX", 105, "e"),
            ("opex", "OPEX / rok", 110, "e"),
        ):
            self.comp_tree.heading(cid, text=heading)
            self.comp_tree.column(cid, width=width, anchor=anchor)
        self.comp_tree.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))

        kpis = (
            ("Przyrost dCAPEX:", self.delta_capex_var),
            ("Roczna oszczednosc OPEX:", self.annual_saving_var),
            ("Prosty czas zwrotu SPBT [lata]:", self.spbt_var),
            ("Rekomendowana rura:", self.winner_var),
        )
        for idx, (lbl, var) in enumerate(kpis, start=1):
            ttk.Label(res_box, text=lbl, style="CN.TLabel").grid(
                row=idx, column=0, sticky="w", pady=1
            )
            ttk.Label(res_box, textvariable=var, style="CNMonoBold.TLabel", anchor="e").grid(
                row=idx, column=1, sticky="e", pady=1
            )

        ttk.Label(
            res_box,
            textvariable=self.reason_var,
            style="CN.TLabel",
            wraplength=440,
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(4, 0))

        ttk.Label(self, textvariable=self.status_var, style="CN.TLabel").grid(
            row=4, column=0, sticky="w", pady=(4, 0)
        )

    def _pick_adjacent_pipe_id(self, base_pipe: PipeSnapshotSI) -> str:
        same_mat = sorted(
            self._catalog_repo.list_pipes(material_id=base_pipe.material_id),
            key=lambda p: (p.inner_diameter_m, p.outer_diameter_m),
        )
        for spec in same_mat:
            if spec.inner_diameter_m > base_pipe.inner_diameter_m + 1e-9:
                return spec.pipe_id
        smaller = [
            spec
            for spec in same_mat
            if spec.inner_diameter_m < base_pipe.inner_diameter_m - 1e-9
        ]
        if smaller:
            return smaller[-1].pipe_id
        for spec in sorted(self._pipes, key=lambda p: p.inner_diameter_m):
            if spec.pipe_id != base_pipe.pipe_id:
                return spec.pipe_id
        return base_pipe.pipe_id

    def _resolve_snapshot(self, pipe_id: str) -> PipeSnapshotSI:
        clean_id = pipe_id.split("|")[0].strip()
        try:
            return self._catalog_repo.snapshot_pipe(clean_id)
        except (KeyError, ValueError) as exc:
            cached = self._custom_snapshots.get(clean_id)
            if cached is not None:
                return cached
            raise ModulePanelError(
                f"Nieznana rura w porownaniu OPEX: {to_ascii_pl(clean_id)}"
            ) from exc

    def load_from_selected_edge(self, edge_id: str | None = None) -> bool:
        """Populate pipe_a, next larger same-material pipe_b, and edge operating state."""
        zone = _find_active_zone(self._session)
        if zone is None:
            return False
        target_id = _resolve_selected_edge_id(self._session, edge_id)
        if target_id is None:
            return False
        edge = _find_zone_edge(zone, target_id)
        if edge is None:
            return False

        self._last_explicit_edge_id = edge.edge_id if edge_id is not None else None
        self._custom_snapshots[edge.pipe.pipe_id] = edge.pipe

        adj_pipe_id = self._pick_adjacent_pipe_id(edge.pipe)
        self.pipe_a_var.set(edge.pipe.pipe_id)
        self.pipe_b_var.set(adj_pipe_id)
        self.zone_type_var.set(zone.zone_type.value)
        if zone.fluid_name:
            self.fluid_var.set(zone.fluid_name)
        self.length_m_var.set(f"{edge.length_m:.3f}")

        cond = _extract_edge_conditions(zone, edge, self._session.calc_snapshot())
        self.p_bar_var.set(f"{cond.p_in_pa / 1e5:.3f}")
        self.state_k_var.set(f"{cond.state_value:.2f}")
        self.mass_flow_kg_h_var.set(f"{cond.mass_flow_kg_s * 3600.0:.3f}")

        elev = edge.elevation_change_m if edge.elevation_change_m is not None else 0.0
        self._loaded_edge_extra = (
            edge.fittings,
            edge.zeta_extra,
            elev,
            zone.secondary_fluid,
            zone.calculation.zone_min_load_fraction,
        )
        p_a_txt = to_ascii_pl(edge.pipe.pipe_id)
        p_b_txt = to_ascii_pl(adj_pipe_id)
        self.status_var.set(f"Pobrano rure {p_a_txt} oraz sasiednia {p_b_txt}.")
        return True

    def run_comparison(self) -> OpexComparisonResult | None:
        """Run economic CAPEX/OPEX comparison for the two selected diameters."""
        try:
            pipe_a = self._resolve_snapshot(self.pipe_a_var.get())
            pipe_b = self._resolve_snapshot(self.pipe_b_var.get())
            zone_type = PipelineZone(self.zone_type_var.get().strip())
            length_m = _parse_finite_float(self.length_m_var.get(), "Dlugosc L", positive=True)
            mass_flow_kg_s = (
                _parse_finite_float(
                    self.mass_flow_kg_h_var.get(), "Strumien masy", positive=True
                )
                / 3600.0
            )
            p_pa = _parse_finite_float(self.p_bar_var.get(), "Cisnienie", positive=True) * 1e5
            state_k = _parse_finite_float(
                self.state_k_var.get(), "Przegrzanie / dochladzanie", positive=True
            )
            cooling_w = (
                _parse_finite_float(
                    self.cooling_kw_var.get(), "Wydajnosc chlodnicza", positive=True
                )
                * 1e3
            )
            cop_base = _parse_finite_float(self.cop_base_var.get(), "COP bazowy", positive=True)
            max_spbt = _parse_finite_float(
                self.max_spbt_var.get(), "Maks. SPBT", positive=True
            )

            fittings, zeta_extra, elev_m, sec_fluid, min_load = self._loaded_edge_extra
            if zone_type == PipelineZone.LIQUID:
                boundary = BoundaryStateInputSI(p_abs_pa=p_pa, subcooling_k=state_k)
            elif zone_type == PipelineZone.SECONDARY_FLUID:
                boundary = BoundaryStateInputSI(p_abs_pa=p_pa, t_k=273.15 + state_k)
            else:
                boundary = BoundaryStateInputSI(p_abs_pa=p_pa, superheat_k=state_k)

            fluid_name = (
                None
                if zone_type == PipelineZone.SECONDARY_FLUID and sec_fluid is not None
                else (self.fluid_var.get().strip() or POPULAR_REFRIGERANTS[0])
            )

            comp = compare_pipe_opex_capex(
                pipe_a=pipe_a,
                pipe_b=pipe_b,
                zone=zone_type,
                length_m=length_m,
                mass_flow_kg_s=mass_flow_kg_s,
                boundary=boundary,
                fluid_name=fluid_name,
                secondary_fluid=sec_fluid if zone_type == PipelineZone.SECONDARY_FLUID else None,
                elevation_change_m=float(elev_m),
                fittings=fittings,
                zeta_extra=float(zeta_extra),
                min_load_fraction=float(min_load),
                cooling_capacity_w=cooling_w,
                cop_base=cop_base,
                max_acceptable_spbt_years=max_spbt,
                catalog=self._price_catalog,
            )
        except (ModulePanelError, BomOpexError, ValueError) as exc:
            self.status_var.set(f"Blad porownania OPEX: {to_ascii_pl(str(exc))}")
            self._last_comparison = None
            return None

        self._last_comparison = comp
        self._populate_comparison_view(comp)
        return comp

    def _populate_comparison_view(self, comp: OpexComparisonResult) -> None:
        cur = to_ascii_pl(self._price_catalog.currency)
        for iid in self.comp_tree.get_children():
            self.comp_tree.delete(iid)

        for idx, (tag, opt) in enumerate(
            (("Mniejsza", comp.smaller_option), ("Wieksza", comp.larger_option))
        ):
            opt_pipe = getattr(opt, "pipe", None)
            p_label = to_ascii_pl(
                str(_attr_first(opt_pipe, "pipe_id", "label", default=tag))
            )
            capex = float(
                _attr_first(opt, "total_capex", "capex_total", "capex", default=0.0)
            )
            opex = float(
                _attr_first(
                    opt,
                    "annual_opex",
                    "opex_annual",
                    "annual_energy_cost",
                    "opex_per_year",
                    default=0.0,
                )
            )
            self.comp_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(tag, p_label, f"{capex:.2f} {cur}", f"{opex:.2f} {cur}"),
            )

        self.delta_capex_var.set(f"{comp.delta_capex:.2f} {cur}")
        self.annual_saving_var.set(f"{comp.annual_opex_saving:.2f} {cur}/rok")
        self.spbt_var.set(
            f"{comp.spbt_years:.2f}" if comp.spbt_years is not None else "brak zwrotu"
        )
        self.winner_var.set(to_ascii_pl(comp.recommended_pipe.pipe_id))
        self.reason_var.set(to_ascii_pl(comp.recommendation_reason_ascii_pl))
        self.status_var.set(
            f"Zwyciezca OPEX/CAPEX: {to_ascii_pl(comp.recommended_pipe.pipe_id)}"
        )

    def apply_winner_to_selected_edge(self, edge_id: str | None = None) -> bool:
        """Apply recommended_pipe from last_comparison to selected edge via Undo/Redo."""
        if self._last_comparison is None:
            return False
        zone = _find_active_zone(self._session)
        if zone is None:
            return False
        target_id = _resolve_selected_edge_id(
            self._session, edge_id, fallback_edge_id=self._last_explicit_edge_id
        )
        if target_id is None or _find_zone_edge(zone, target_id) is None:
            return False

        winner = self._last_comparison.recommended_pipe
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: apply_pipe_to_edge(z, target_id, winner),
            f"OPEX: zastosowanie rury {to_ascii_pl(winner.pipe_id)} do {to_ascii_pl(target_id)}",
        )
        if self._on_project_mutated is not None:
            self._on_project_mutated()
        self.status_var.set(
            f"Zastosowano zwycieska rure {to_ascii_pl(winner.pipe_id)} do {to_ascii_pl(target_id)}."
        )
        return True


__all__ = [
    "WORKBENCH_MODULE_KEYS",
    "BomCostModulePanel",
    "FittingsModulePanel",
    "FluidModulePanel",
    "ModulePanelError",
    "OpexModulePanel",
    "QuickPipeModulePanel",
    "StartModulePanel",
    "to_ascii_pl",
]