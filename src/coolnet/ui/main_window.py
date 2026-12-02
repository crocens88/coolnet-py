from __future__ import annotations

import math
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Final

from coolnet.catalog.models import FittingSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_sizing import NetworkSizingError, NetworkSizingResultSI
from coolnet.core.validation import ValidationSeverity
from coolnet.project.models import (
    CanvasPoint2D,
    CoolNetProjectSI,
    DisplayPreferencesSI,
    ProjectUnderlaySI,
    ProjectZoneSI,
)
from coolnet.project.runner import auto_size_project_zone_si
from coolnet.project.templates import (
    ProjectTemplateId,
    create_project_from_template_si,
    list_factory_templates,
)
from coolnet.ui.calc_coordinator import (
    CoordinatorSnapshot,
    CoordinatorState,
    DiagnosticCenterEntry,
)
from coolnet.ui.compliance_panel import ComplianceModulePanel
from coolnet.ui.graph_editing import (
    auto_layout_zone_tree,
    sync_edge_elbows_to_bends,
)
from coolnet.ui.module_panels import (
    WORKBENCH_MODULE_KEYS,
    BomCostModulePanel,
    FittingsModulePanel,
    FluidModulePanel,
    OpexModulePanel,
    QuickPipeModulePanel,
    StartModulePanel,
    to_ascii_pl,
)
from coolnet.ui.quick_pipe_calc import GuiCalculationOutput
from coolnet.ui.schematic_canvas_v2 import (
    ColorSchemeMode,
    SchematicCanvasV2,
    SchematicCanvasV2Error,
)
from coolnet.ui.schematic_panels_v2 import (
    SchematicBottomTablesPanel,
    SchematicInspectorPanel,
    SchematicPanelsV2Error,
)
from coolnet.ui.session_controller import (
    DiagnosticNavigationTarget,
    OpenRecoveryInfo,
    ProjectSessionController,
    RecoveryChoice,
    SessionSelectionState,
    inspect_project_recovery,
)
from coolnet.ui.underlay_geometry import (
    RulerMeasurement2D,
    UnderlayGeometryError,
)
from coolnet.ui.underlay_renderer import (
    UnderlayRenderStatus,
    get_pdf_page_count,
    probe_underlay_image_size,
)
from coolnet.ui.unit_presenter import (
    InspectorFieldBuffer,
    UnitPresenterError,
    parse_localized_float,
)

DEFAULT_WINDOW_TITLE: Final[str] = "CoolNet-Py"
DEFAULT_WINDOW_GEOMETRY: Final[str] = "1280x800"
SNAPSHOT_POLL_INTERVAL_MS: Final[int] = 50
DEFAULT_AUTOSAVE_TIMER_MS: Final[int] = 60_000
PRESSURE_UNIT_CHOICES: Final[tuple[str, ...]] = (
    "bar(a)",
    "bar(g)",
    "kPa(a)",
    "kPa(g)",
    "Pa",
)
PRESSURE_DROP_UNIT_CHOICES: Final[tuple[str, ...]] = ("kPa", "bar", "Pa")
TEMP_UNIT_CHOICES: Final[tuple[str, ...]] = ("°C", "K")
TEMP_DELTA_UNIT_CHOICES: Final[tuple[str, ...]] = ("K", "°C")
LENGTH_UNIT_CHOICES: Final[tuple[str, ...]] = ("m", "mm")
MASS_FLOW_UNIT_CHOICES: Final[tuple[str, ...]] = ("kg/h", "kg/s", "g/s")
UNDERLAY_OPACITY_CHOICES: Final[tuple[str, ...]] = (
    "10%",
    "20%",
    "30%",
    "40%",
    "50%",
    "55%",
    "60%",
    "70%",
    "80%",
    "90%",
    "100%",
)

_MODULE_LABELS: Final[dict[str, str]] = {
    "start": "Start",
    "network": "Siec",
    "quick_pipe": "Szybki odcinek",
    "fluid": "Czynnik",
    "fittings": "Armatura",
    "bom": "BOM/Wycena",
    "opex": "OPEX",
    "compliance": "Zgodnosc",
}


class MainWindowError(ValueError):
    """Domain or UI coordination error raised by CoolNetMainWindow."""


def _format_units_summary(prefs: DisplayPreferencesSI) -> str:
    temp_ascii = to_ascii_pl(prefs.temperature_unit).replace("°", "")
    return (
        f"{prefs.pressure_unit} | {prefs.pressure_drop_unit} | "
        f"{temp_ascii} | {prefs.mass_flow_unit} | "
        f"p_atm={prefs.p_atm_pa:.0f} Pa"
    )


def _enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except (ImportError, AttributeError, OSError):
        pass


class CoolNetMainWindow(ttk.Frame):
    """Main CoolNet-Py application workspace widget built with standard tkinter/ttk."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        session: ProjectSessionController | None = None,
        catalog_repo: CatalogRepository | None = None,
        autosave_interval_ms: int = DEFAULT_AUTOSAVE_TIMER_MS,
        enable_background_timers: bool = True,
    ) -> None:
        if autosave_interval_ms <= 0:
            raise MainWindowError("autosave_interval_ms must be positive.")
        super().__init__(master)

        self._catalog_repo = catalog_repo if catalog_repo is not None else CatalogRepository()
        self._autosave_interval_ms = int(autosave_interval_ms)
        self._enable_background_timers = bool(enable_background_timers)

        self._snapshot_lock = threading.Lock()
        self._pending_snapshot: CoordinatorSnapshot | None = None
        self._last_rendered_snapshot_key: tuple[str, int, int | None] | None = None

        self._destroyed = False
        self._session_closed = False
        self._poll_after_id: str | None = None
        self._autosave_after_id: str | None = None
        self._units_dialog: tk.Toplevel | None = None

        if session is None:
            self._owns_session = True
            default_proj = create_project_from_template_si(
                ProjectTemplateId.DX_SUCTION_BRANCHED,
                repo=self._catalog_repo,
            )
            self._session = ProjectSessionController(
                default_proj,
                on_snapshot=self._enqueue_snapshot,
            )
        else:
            self._owns_session = False
            self._session = session

        self._fitted_zone_ids: set[str] = set()
        self._zone_signature_cache: tuple[tuple[str, str], ...] = ()
        self._diagnostic_entries: tuple[DiagnosticCenterEntry, ...] = ()
        self._recent_files: list[Path] = []
        self._status_text_val = ""
        self._units_summary_val = _format_units_summary(self._session.project.preferences)
        self._active_module_key = "network"

        self._module_frames: dict[str, ttk.Frame] = {}
        self._nav_buttons: dict[str, ttk.Button] = {}

        self._build_menubar()
        self._build_workbench_layout()
        self._build_status_bar()

        self.switch_module("network")

        if self._session.active_zone_id is not None:
            self._canvas_widget.ensure_active_zone_positions(record_history=False)
            self._canvas_widget.fit_to_zone()
            self._fitted_zone_ids.add(self._session.active_zone_id)

        self._seed_quick_pipe_from_active_zone()
        self.refresh_all_views()

        if self._enable_background_timers:
            self._schedule_poll_timer()
            self._schedule_autosave_timer()

    @property
    def session(self) -> ProjectSessionController:
        return self._session

    @property
    def catalog_repo(self) -> CatalogRepository:
        return self._catalog_repo

    @property
    def canvas_widget(self) -> SchematicCanvasV2:
        return self._canvas_widget

    @property
    def active_module_key(self) -> str:
        return self._active_module_key

    @property
    def units_summary_text(self) -> str:
        return self._units_summary_val

    @property
    def start_panel(self) -> StartModulePanel:
        return self._start_panel

    @property
    def inspector_panel(self) -> SchematicInspectorPanel:
        return self._inspector_panel

    @property
    def bottom_tables_panel(self) -> SchematicBottomTablesPanel:
        return self._bottom_tables_panel

    @property
    def quick_pipe_panel(self) -> QuickPipeModulePanel:
        return self._quick_pipe_panel

    @property
    def fluid_panel(self) -> FluidModulePanel:
        return self._fluid_panel

    @property
    def fittings_panel(self) -> FittingsModulePanel:
        return self._fittings_panel

    @property
    def bom_panel(self) -> BomCostModulePanel:
        return self._bom_panel

    @property
    def opex_panel(self) -> OpexModulePanel:
        return self._opex_panel

    @property
    def compliance_panel(self) -> ComplianceModulePanel:
        return self._compliance_panel

    @property
    def bottom_notebook(self) -> ttk.Notebook:
        return self._bottom_tables_panel.notebook

    @property
    def nodes_tree(self) -> ttk.Treeview:
        return self._bottom_tables_panel.nodes_tree

    @property
    def edges_tree(self) -> ttk.Treeview:
        return self._bottom_tables_panel.edges_tree

    @property
    def diagnostics_tree(self) -> ttk.Treeview:
        return self._bottom_tables_panel.diagnostics_tree

    @property
    def inspector_buffers(self) -> dict[str, InspectorFieldBuffer]:
        return self._inspector_panel.inspector_buffers

    @property
    def status_text(self) -> str:
        return self._status_text_val

    @property
    def diagnostic_entries(self) -> tuple[DiagnosticCenterEntry, ...]:
        return self._diagnostic_entries

    def _enqueue_snapshot(self, snapshot: CoordinatorSnapshot) -> None:
        with self._snapshot_lock:
            self._pending_snapshot = snapshot

    def notify_snapshot(self, snapshot: CoordinatorSnapshot) -> None:
        self._enqueue_snapshot(snapshot)

    def process_pending_snapshots(self) -> bool:
        if self._destroyed:
            return False
        with self._snapshot_lock:
            pending = self._pending_snapshot
            self._pending_snapshot = None

        current = self._session.calc_snapshot()
        current_key = (
            current.state.value,
            current.latest_revision_id,
            current.result_revision_id,
        )
        if pending is None and current_key == self._last_rendered_snapshot_key:
            return False

        self.refresh_all_views()
        return True

    def _schedule_poll_timer(self) -> None:
        if self._destroyed:
            return
        try:
            self._poll_after_id = self.after(
                SNAPSHOT_POLL_INTERVAL_MS,
                self._on_poll_timer,
            )
        except tk.TclError:
            self._poll_after_id = None

    def _on_poll_timer(self) -> None:
        self._poll_after_id = None
        if self._destroyed:
            return
        self.process_pending_snapshots()
        self._schedule_poll_timer()

    def _schedule_autosave_timer(self) -> None:
        if self._destroyed:
            return
        try:
            self._autosave_after_id = self.after(
                self._autosave_interval_ms,
                self._on_autosave_timer,
            )
        except tk.TclError:
            self._autosave_after_id = None

    def _on_autosave_timer(self) -> None:
        self._autosave_after_id = None
        if self._destroyed:
            return
        try:
            self._session.run_autosave_if_needed()
        except OSError as exc:
            self._set_status(f"Blad autozapisu: {exc}")
        self._schedule_autosave_timer()

    def destroy(self) -> None:
        if not self._destroyed:
            self._destroyed = True
            for timer_id in (self._poll_after_id, self._autosave_after_id):
                if timer_id is not None:
                    try:
                        self.after_cancel(timer_id)
                    except tk.TclError:
                        pass
            self._poll_after_id = None
            self._autosave_after_id = None
            if self._units_dialog is not None:
                try:
                    self._units_dialog.destroy()
                except tk.TclError:
                    pass
                self._units_dialog = None
            if self._owns_session and not self._session_closed:
                try:
                    self._session.close(discard_unsaved=False)
                except (OSError, RuntimeError, ValueError):
                    pass
                self._session_closed = True
        try:
            super().destroy()
        except tk.TclError:
            pass

    def _build_menubar(self) -> None:
        try:
            top = self.winfo_toplevel()
        except tk.TclError:
            return
        if not isinstance(top, (tk.Tk, tk.Toplevel)):
            return

        menubar = tk.Menu(top)
        file_menu = tk.Menu(menubar, tearoff=False)
        tmpl_menu = tk.Menu(file_menu, tearoff=False)
        for tmpl in list_factory_templates():
            tmpl_menu.add_command(
                label=f"{to_ascii_pl(tmpl.title)} ({tmpl.template_id.value})",
                command=lambda tid=tmpl.template_id: self.load_template(tid),
            )
        file_menu.add_cascade(label="Nowy z szablonu", menu=tmpl_menu)
        file_menu.add_command(label="Otworz...", command=self._on_open_dialog)
        file_menu.add_command(label="Zapisz", command=self._on_save_action)
        file_menu.add_command(label="Zapisz jako...", command=self._on_save_as_dialog)
        file_menu.add_separator()
        file_menu.add_command(label="Zamknij", command=self._on_close_menu_action)
        menubar.add_cascade(label="Plik", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=False)
        edit_menu.add_command(label="Cofnij", command=self._on_undo)
        edit_menu.add_command(label="Ponow", command=self._on_redo)
        edit_menu.add_separator()
        edit_menu.add_command(
            label="Usun zaznaczone",
            command=self._on_delete_selected,
        )
        menubar.add_cascade(label="Edycja", menu=edit_menu)

        view_menu = tk.Menu(menubar, tearoff=False)
        view_menu.add_command(label="Dopasuj widok", command=self._on_fit_to_zone)
        view_menu.add_command(label="Auto-uklad strefy", command=self._on_auto_layout)
        view_menu.add_separator()
        view_menu.add_command(
            label="Jednostki wyswietlania...",
            command=self.open_units_preferences_dialog,
        )
        menubar.add_cascade(label="Widok", menu=view_menu)

        try:
            top.configure(menu=menubar)
        except tk.TclError:
            pass

    def _build_workbench_layout(self) -> None:
        body = ttk.Frame(self)
        body.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        rail = ttk.Frame(body, padding=(4, 6))
        rail.pack(side=tk.LEFT, fill=tk.Y)
        ttk.Label(rail, text="Moduly", anchor=tk.W).pack(
            side=tk.TOP,
            fill=tk.X,
            pady=(0, 6),
        )
        for key in WORKBENCH_MODULE_KEYS:
            btn = ttk.Button(
                rail,
                text=_MODULE_LABELS.get(key, key),
                width=16,
                command=lambda k=key: self.switch_module(k),
            )
            btn.pack(side=tk.TOP, fill=tk.X, pady=2)
            self._nav_buttons[key] = btn

        ttk.Separator(body, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y)

        self._module_host = ttk.Frame(body)
        self._module_host.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._start_panel = StartModulePanel(
            self._module_host,
            on_navigate_module=self.switch_module,
            on_open_template=self._on_start_open_template,
            on_open_recent=self._on_start_open_recent,
            recent_files=self._recent_files,
        )
        self._network_frame = ttk.Frame(self._module_host)
        self._build_network_module(self._network_frame)

        self._quick_pipe_panel = QuickPipeModulePanel(
            self._module_host,
            self._session,
            self._catalog_repo,
            on_project_mutated=self._on_project_mutated,
        )
        self._fluid_panel = FluidModulePanel(
            self._module_host,
            self._session,
            on_project_mutated=self._on_project_mutated,
        )
        self._fittings_panel = FittingsModulePanel(
            self._module_host,
            self._session,
            self._catalog_repo,
            on_project_mutated=self._on_project_mutated,
        )
        self._bom_panel = BomCostModulePanel(
            self._module_host,
            self._session,
        )
        self._opex_panel = OpexModulePanel(
            self._module_host,
            self._session,
            self._catalog_repo,
            on_project_mutated=self._on_project_mutated,
        )
        self._compliance_panel = ComplianceModulePanel(
            self._module_host,
            self._session,
            on_project_mutated=self._on_project_mutated,
        )

        self._module_frames = {
            "start": self._start_panel,
            "network": self._network_frame,
            "quick_pipe": self._quick_pipe_panel,
            "fluid": self._fluid_panel,
            "fittings": self._fittings_panel,
            "bom": self._bom_panel,
            "opex": self._opex_panel,
            "compliance": self._compliance_panel,
        }

    def _build_network_module(self, parent: ttk.Frame) -> None:
        zone_bar = ttk.Frame(parent, padding=(4, 4))
        zone_bar.pack(side=tk.TOP, fill=tk.X)

        ttk.Label(zone_bar, text="Strefa:").pack(side=tk.LEFT, padx=(0, 4))
        self._zone_combo_var = tk.StringVar(value="")
        self._zone_combo = ttk.Combobox(
            zone_bar,
            textvariable=self._zone_combo_var,
            values=(),
            state="readonly",
            width=20,
        )
        self._zone_combo.pack(side=tk.LEFT, padx=(0, 6))
        self._zone_combo.bind("<<ComboboxSelected>>", self._on_zone_combo_selected)

        self._zone_cards_frame = ttk.Frame(zone_bar)
        self._zone_cards_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self._auto_size_btn = ttk.Button(
            zone_bar,
            text="Auto-dobor sieci",
            command=self.auto_size_active_zone,
        )
        self._auto_size_btn.pack(side=tk.LEFT, padx=2)
        ttk.Button(
            zone_bar,
            text="Dopasuj widok",
            command=self._on_fit_to_zone,
        ).pack(side=tk.LEFT, padx=2)
        self._undo_btn = ttk.Button(zone_bar, text="Cofnij", command=self._on_undo)
        self._undo_btn.pack(side=tk.LEFT, padx=2)
        self._redo_btn = ttk.Button(zone_bar, text="Ponow", command=self._on_redo)
        self._redo_btn.pack(side=tk.LEFT, padx=2)

        ttk.Separator(zone_bar, orient=tk.VERTICAL).pack(
            side=tk.LEFT,
            fill=tk.Y,
            padx=6,
        )
        self._color_scheme_var = tk.StringVar(value=ColorSchemeMode.DIAGNOSTIC.value)
        ttk.Radiobutton(
            zone_bar,
            text="Diagnostyka",
            value=ColorSchemeMode.DIAGNOSTIC.value,
            variable=self._color_scheme_var,
            command=self._on_color_scheme_changed,
        ).pack(side=tk.LEFT, padx=2)
        ttk.Radiobutton(
            zone_bar,
            text="Strefa",
            value=ColorSchemeMode.ZONE.value,
            variable=self._color_scheme_var,
            command=self._on_color_scheme_changed,
        ).pack(side=tk.LEFT, padx=2)

        underlay_bar = ttk.Frame(parent, padding=(4, 0, 4, 4))
        underlay_bar.pack(side=tk.TOP, fill=tk.X)

        self._underlay_load_btn = ttk.Button(
            underlay_bar,
            text="Podklad PDF/PNG/JPG",
            command=self._on_load_underlay_dialog,
        )
        self._underlay_load_btn.pack(side=tk.LEFT, padx=(0, 4))

        self._underlay_toggle_btn = ttk.Button(
            underlay_bar,
            text="Pokaz/Ukryj",
            command=self._on_toggle_underlay_visibility,
        )
        self._underlay_toggle_btn.pack(side=tk.LEFT, padx=2)

        ttk.Label(underlay_bar, text="Krycie:").pack(side=tk.LEFT, padx=(8, 4))
        self._underlay_opacity_var = tk.StringVar(value="55%")
        self._underlay_opacity_combo = ttk.Combobox(
            underlay_bar,
            textvariable=self._underlay_opacity_var,
            values=UNDERLAY_OPACITY_CHOICES,
            state="disabled",
            width=6,
        )
        self._underlay_opacity_combo.pack(side=tk.LEFT, padx=2)
        self._underlay_opacity_combo.bind(
            "<<ComboboxSelected>>",
            self._on_underlay_opacity_selected,
        )

        self._underlay_remove_btn = ttk.Button(
            underlay_bar,
            text="Usun podklad",
            command=self._on_remove_underlay,
        )
        self._underlay_remove_btn.pack(side=tk.LEFT, padx=(6, 2))

        ttk.Separator(underlay_bar, orient=tk.VERTICAL).pack(
            side=tk.LEFT,
            fill=tk.Y,
            padx=6,
        )
        self._underlay_calibrate_btn = ttk.Button(
            underlay_bar,
            text="Kalibruj skale",
            command=self._on_calibrate_underlay_tool,
        )
        self._underlay_calibrate_btn.pack(side=tk.LEFT, padx=2)

        self._underlay_ruler_btn = ttk.Button(
            underlay_bar,
            text="Miarka",
            command=self._on_measure_ruler_tool,
        )
        self._underlay_ruler_btn.pack(side=tk.LEFT, padx=2)

        self._underlay_apply_len_btn = ttk.Button(
            underlay_bar,
            text="Przepisz L",
            command=self._on_apply_ruler_length,
        )
        self._underlay_apply_len_btn.pack(side=tk.LEFT, padx=2)

        self._underlay_scale_var = tk.StringVar(value="Skala: brak")
        self._underlay_scale_label = ttk.Label(
            underlay_bar,
            textvariable=self._underlay_scale_var,
        )
        self._underlay_scale_label.pack(side=tk.LEFT, padx=(8, 2))

        vertical_pane = ttk.PanedWindow(parent, orient=tk.VERTICAL)
        vertical_pane.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        upper_pane = ttk.PanedWindow(vertical_pane, orient=tk.HORIZONTAL)
        vertical_pane.add(upper_pane, weight=3)

        self._canvas_widget = SchematicCanvasV2(
            upper_pane,
            self._session,
            self._catalog_repo,
            snap_to_grid=True,
            show_grid=True,
            on_selection_changed=self._on_canvas_selection_changed,
            on_project_mutated=self._on_project_mutated,
            on_open_in_quick_pipe=self._on_open_edge_in_quick_pipe,
            on_open_in_fittings=self._on_open_edge_in_fittings,
            on_status_message=self._set_status,
            on_calibration_points_selected=self._on_canvas_calibration_points_selected,
            on_ruler_updated=self._on_canvas_ruler_updated,
        )
        upper_pane.add(self._canvas_widget, weight=3)

        self._inspector_panel = SchematicInspectorPanel(
            upper_pane,
            self._session,
            self._catalog_repo,
            on_project_mutated=self._on_project_mutated,
            on_status_message=self._set_status,
        )
        upper_pane.add(self._inspector_panel, weight=1)

        self._bottom_tables_panel = SchematicBottomTablesPanel(
            vertical_pane,
            self._session,
            on_selection_changed=self._on_bottom_selection_changed,
            on_center_target=self._on_center_target,
            on_diagnostic_navigated=self._on_diagnostic_navigated,
        )
        vertical_pane.add(self._bottom_tables_panel, weight=1)

    def _build_status_bar(self) -> None:
        bar = ttk.Frame(self, padding=(6, 2))
        bar.pack(side=tk.BOTTOM, fill=tk.X)

        self._status_var = tk.StringVar(value="")
        ttk.Label(bar, textvariable=self._status_var, anchor=tk.W).pack(
            side=tk.LEFT,
            fill=tk.X,
            expand=True,
        )

        self._units_var = tk.StringVar(value=self._units_summary_val)
        self._units_btn = ttk.Button(
            bar,
            textvariable=self._units_var,
            command=self.open_units_preferences_dialog,
        )
        self._units_btn.pack(side=tk.RIGHT, padx=(6, 0))

    def _set_status(self, message: str) -> None:
        self._status_text_val = message
        if not self._destroyed:
            try:
                self._status_var.set(message)
            except tk.TclError:
                pass

    def _update_units_indicator(self, prefs: DisplayPreferencesSI) -> None:
        self._units_summary_val = _format_units_summary(prefs)
        if not self._destroyed:
            try:
                self._units_var.set(self._units_summary_val)
            except tk.TclError:
                pass

    def switch_module(self, module_key: str) -> None:
        if module_key not in WORKBENCH_MODULE_KEYS:
            raise MainWindowError(f"Unknown workbench module: {module_key!r}")
        for key, frame in self._module_frames.items():
            if key == module_key:
                frame.pack(fill=tk.BOTH, expand=True)
            else:
                frame.pack_forget()
        self._active_module_key = module_key
        for key, btn in self._nav_buttons.items():
            try:
                btn.state(["disabled"] if key == module_key else ["!disabled"])
            except tk.TclError:
                pass
        if module_key == "bom":
            self._bom_panel.on_session_updated()
        elif module_key == "compliance":
            self._compliance_panel.on_session_updated()
        elif module_key == "network":
            self._canvas_widget.redraw()
            self._inspector_panel.refresh()
            self._bottom_tables_panel.refresh()

    def open_units_preferences_dialog(self) -> tk.Toplevel:
        if self._units_dialog is not None:
            try:
                if self._units_dialog.winfo_exists():
                    self._units_dialog.lift()
                    return self._units_dialog
            except tk.TclError:
                pass
            self._units_dialog = None

        dlg = tk.Toplevel(self)
        dlg.title("Jednostki wyswietlania")
        dlg.transient(self.winfo_toplevel())
        self._units_dialog = dlg

        prefs = self._session.project.preferences
        p_var = tk.StringVar(value=prefs.pressure_unit)
        dp_var = tk.StringVar(value=prefs.pressure_drop_unit)
        t_var = tk.StringVar(value=prefs.temperature_unit)
        dt_var = tk.StringVar(value=prefs.temp_delta_unit)
        len_var = tk.StringVar(value=prefs.length_unit)
        flow_var = tk.StringVar(value=prefs.mass_flow_unit)
        patm_var = tk.StringVar(value=f"{prefs.p_atm_pa:.6g}")

        body = ttk.Frame(dlg, padding=10)
        body.pack(fill=tk.BOTH, expand=True)

        rows: tuple[tuple[str, tk.StringVar, tuple[str, ...]], ...] = (
            ("Cisnienie (p):", p_var, PRESSURE_UNIT_CHOICES),
            ("Spadek cisnienia (dP):", dp_var, PRESSURE_DROP_UNIT_CHOICES),
            ("Temperatura (T):", t_var, TEMP_UNIT_CHOICES),
            ("Roznica temp. (dT):", dt_var, TEMP_DELTA_UNIT_CHOICES),
            ("Dlugosc (L):", len_var, LENGTH_UNIT_CHOICES),
            ("Strumien masy:", flow_var, MASS_FLOW_UNIT_CHOICES),
        )
        for row_idx, (label_txt, var, choices) in enumerate(rows):
            ttk.Label(body, text=label_txt).grid(
                row=row_idx,
                column=0,
                sticky=tk.W,
                padx=4,
                pady=3,
            )
            ttk.Combobox(
                body,
                textvariable=var,
                values=choices,
                state="readonly",
                width=12,
            ).grid(row=row_idx, column=1, sticky=tk.EW, padx=4, pady=3)

        patm_row = len(rows)
        ttk.Label(body, text="Cisnienie atm. [Pa]:").grid(
            row=patm_row,
            column=0,
            sticky=tk.W,
            padx=4,
            pady=3,
        )
        ttk.Entry(body, textvariable=patm_var, width=14).grid(
            row=patm_row,
            column=1,
            sticky=tk.EW,
            padx=4,
            pady=3,
        )

        def _close_dialog() -> None:
            self._units_dialog = None
            try:
                dlg.destroy()
            except tk.TclError:
                pass

        def _apply_dialog() -> None:
            cur = self._session.project.preferences
            try:
                p_atm = parse_localized_float(patm_var.get())
                if p_atm <= 0.0:
                    raise ValueError("Atmospheric pressure must be positive.")
                new_prefs = DisplayPreferencesSI(
                    p_atm_pa=p_atm,
                    pressure_unit=p_var.get(),
                    pressure_drop_unit=dp_var.get(),
                    temperature_unit=t_var.get(),
                    temp_delta_unit=dt_var.get(),
                    length_unit=len_var.get(),
                    diameter_unit=cur.diameter_unit,
                    mass_flow_unit=flow_var.get(),
                    power_unit=cur.power_unit,
                )
            except (UnitPresenterError, ValueError) as exc:
                self._set_status(f"Blad ustawien jednostek: {exc}")
                return
            self.set_display_preferences(new_prefs)
            _close_dialog()

        btn_bar = ttk.Frame(body)
        btn_bar.grid(row=patm_row + 1, column=0, columnspan=2, sticky=tk.E, pady=(8, 0))
        ttk.Button(btn_bar, text="Anuluj", command=_close_dialog).pack(
            side=tk.RIGHT,
            padx=3,
        )
        ttk.Button(btn_bar, text="Zastosuj", command=_apply_dialog).pack(
            side=tk.RIGHT,
            padx=3,
        )
        dlg.protocol("WM_DELETE_WINDOW", _close_dialog)
        return dlg

    def refresh_all_views(self) -> None:
        self._refresh_views_internal(include_inspector=True)

    def _refresh_views_internal(self, *, include_inspector: bool) -> None:
        if self._destroyed:
            return

        project = self._session.project
        proj_name = getattr(project.metadata, "name", "") or DEFAULT_WINDOW_TITLE
        dirty_suffix = " *" if self._session.is_dirty else ""
        try:
            top = self.winfo_toplevel()
            if isinstance(top, (tk.Tk, tk.Toplevel)):
                top.title(f"{DEFAULT_WINDOW_TITLE} - {proj_name}{dirty_suffix}")
        except tk.TclError:
            pass

        self._undo_btn.configure(
            state="normal" if self._session.can_undo else "disabled"
        )
        self._redo_btn.configure(
            state="normal" if self._session.can_redo else "disabled"
        )

        self._update_units_indicator(project.preferences)
        self._sync_zone_selector(project.zones, self._session.active_zone_id)

        if self._session.active_zone_id is not None:
            self._canvas_widget.ensure_active_zone_positions(record_history=False)
        self._canvas_widget.redraw()

        snap = self._session.calc_snapshot()
        self._last_rendered_snapshot_key = (
            snap.state.value,
            snap.latest_revision_id,
            snap.result_revision_id,
        )
        self._diagnostic_entries = snap.diagnostic_entries

        self._sync_underlay_controls()
        self._bottom_tables_panel.refresh()
        if include_inspector:
            self._inspector_panel.refresh()
        self._compliance_panel.on_session_updated()
        self._refresh_status_from_snapshot(snap)
        frame = self._canvas_widget.last_underlay_frame
        if (
            frame is not None
            and frame.status in (
                UnderlayRenderStatus.MISSING_FILE,
                UnderlayRenderStatus.LOAD_ERROR,
            )
            and frame.message_ascii_pl
        ):
            self._set_status(frame.message_ascii_pl)

    def _active_underlay_zone(self) -> ProjectZoneSI | None:
        zone_id = self._session.active_zone_id
        if zone_id is None:
            return None
        for zone in self._session.project.zones:
            if zone.zone_id == zone_id:
                return zone
        return None

    def _resolve_stored_underlay_path(self, image_path: Path | str) -> str:
        raw_path = Path(image_path)
        if self._session.project_path is not None:
            base_dir = self._session.project_path.parent.resolve()
            try:
                resolved = raw_path.resolve()
                return resolved.relative_to(base_dir).as_posix()
            except (ValueError, OSError):
                pass
        return str(image_path)

    def _sync_underlay_controls(self) -> None:
        zone = self._active_underlay_zone()
        has_zone = zone is not None
        has_underlay = zone is not None and zone.underlay is not None
        self._underlay_load_btn.configure(state="normal" if has_zone else "disabled")
        self._underlay_toggle_btn.configure(
            state="normal" if has_underlay else "disabled"
        )
        self._underlay_remove_btn.configure(
            state="normal" if has_underlay else "disabled"
        )
        self._underlay_opacity_combo.configure(
            state="readonly" if has_underlay else "disabled"
        )
        self._underlay_calibrate_btn.configure(
            state="normal" if has_underlay else "disabled"
        )
        self._underlay_ruler_btn.configure(
            state="normal" if has_zone else "disabled"
        )
        measurement = (
            self._canvas_widget.ruler_measurement
            if hasattr(self, "_canvas_widget")
            else None
        )
        can_apply_len = (
            measurement is not None
            and measurement.is_calibrated
            and measurement.total_physical_length_m is not None
        )
        self._underlay_apply_len_btn.configure(
            state="normal" if can_apply_len else "disabled"
        )
        if has_underlay and zone is not None and zone.underlay is not None:
            pct = int(round(zone.underlay.opacity * 100.0))
            self._underlay_opacity_var.set(f"{pct}%")
            scale = zone.underlay.meters_per_world_unit
            scale_txt = (
                f"Skala: {scale:.4g} m/jedn."
                if scale is not None
                else "Skala: nieskalibrowany"
            )
            if can_apply_len and measurement is not None:
                scale_txt += (
                    f" | Miarka: {measurement.total_physical_length_m:.2f} m"
                )
            self._underlay_scale_var.set(scale_txt)
        else:
            self._underlay_opacity_var.set("55%")
            self._underlay_scale_var.set("Skala: brak")

    def load_zone_underlay(
        self,
        image_path: Path | str,
        *,
        opacity: float = 0.55,
        pdf_page_index: int = 0,
        pdf_render_dpi: float = 150.0,
    ) -> ProjectUnderlaySI | None:
        zone = self._active_underlay_zone()
        if zone is None:
            self._set_status("Brak aktywnej strefy do wczytania podkladu.")
            return None
        if isinstance(opacity, bool) or not isinstance(opacity, (int, float)):
            self._set_status("Niepoprawne krycie podkladu.")
            return None
        opacity_val = float(opacity)
        if not math.isfinite(opacity_val):
            self._set_status("Niepoprawne krycie podkladu.")
            return None
        clamped_opacity = max(0.05, min(1.0, opacity_val))

        try:
            info = probe_underlay_image_size(
                image_path,
                pdf_page_index=pdf_page_index,
                pdf_render_dpi=pdf_render_dpi,
            )
        except (FileNotFoundError, ValueError, OSError) as exc:
            self._set_status(to_ascii_pl(f"Blad wczytywania podkladu: {exc}"))
            return None

        stored_path = self._resolve_stored_underlay_path(image_path)
        underlay = ProjectUnderlaySI(
            image_path=stored_path,
            image_width_px=info.width_px,
            image_height_px=info.height_px,
            opacity=clamped_opacity,
            visible=True,
            locked=True,
            pdf_page_index=pdf_page_index,
            pdf_render_dpi=pdf_render_dpi,
        )
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: replace(z, underlay=underlay),
            "Wczytaj podklad",
        )
        self.refresh_all_views()
        frame = self._canvas_widget.last_underlay_frame
        if frame is None or frame.status not in (
            UnderlayRenderStatus.MISSING_FILE,
            UnderlayRenderStatus.LOAD_ERROR,
        ):
            self._set_status(
                f"Wczytano podklad ({info.width_px}x{info.height_px} px)."
            )
        return underlay

    def toggle_zone_underlay_visibility(self, visible: bool | None = None) -> bool:
        zone = self._active_underlay_zone()
        if zone is None or zone.underlay is None:
            return False
        new_visible = (
            not zone.underlay.visible if visible is None else bool(visible)
        )
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: (
                replace(z, underlay=replace(z.underlay, visible=new_visible))
                if z.underlay is not None
                else z
            ),
            "Widocznosc podkladu",
        )
        self.refresh_all_views()
        self._set_status(
            "Podklad widoczny." if new_visible else "Podklad ukryty."
        )
        return True

    def set_zone_underlay_opacity(self, opacity: float) -> bool:
        zone = self._active_underlay_zone()
        if zone is None or zone.underlay is None:
            return False
        if isinstance(opacity, bool) or not isinstance(opacity, (int, float)):
            return False
        val = float(opacity)
        if not math.isfinite(val):
            return False
        clamped = max(0.05, min(1.0, val))
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: (
                replace(z, underlay=replace(z.underlay, opacity=clamped))
                if z.underlay is not None
                else z
            ),
            "Krycie podkladu",
        )
        self.refresh_all_views()
        self._set_status(f"Krycie podkladu: {int(round(clamped * 100.0))}%.")
        return True

    def remove_zone_underlay(self) -> bool:
        zone = self._active_underlay_zone()
        if zone is None or zone.underlay is None:
            return False
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: replace(z, underlay=None),
            "Usun podklad",
        )
        self.refresh_all_views()
        self._set_status("Usunieto podklad.")
        return True

    def _on_load_underlay_dialog(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self,
            title="Wybierz podklad PDF/PNG/JPG",
            filetypes=[
                ("Podklady (*.pdf *.png *.jpg *.jpeg)", "*.pdf *.png *.jpg *.jpeg"),
                ("PDF (*.pdf)", "*.pdf"),
                ("Obrazy (*.png *.jpg *.jpeg)", "*.png *.jpg *.jpeg"),
                ("Wszystkie pliki", "*.*"),
            ],
        )
        if not selected:
            return
        page_index = 0
        if Path(selected).suffix.lower() == ".pdf":
            try:
                page_count = get_pdf_page_count(selected)
            except (FileNotFoundError, ValueError, OSError) as exc:
                self._set_status(to_ascii_pl(f"Blad wczytywania podkladu: {exc}"))
                return
            if page_count > 1:
                chosen = simpledialog.askinteger(
                    "Strona PDF",
                    f"Wybierz numer strony (1-{page_count}):",
                    minvalue=1,
                    maxvalue=page_count,
                    initialvalue=1,
                    parent=self,
                )
                if chosen is None:
                    return
                page_index = chosen - 1
        self.load_zone_underlay(selected, pdf_page_index=page_index)

    def _on_toggle_underlay_visibility(self) -> None:
        self.toggle_zone_underlay_visibility()

    def _on_underlay_opacity_selected(self, _event: object = None) -> None:
        raw = self._underlay_opacity_var.get().strip().rstrip("%")
        try:
            pct = float(raw)
        except ValueError:
            return
        self.set_zone_underlay_opacity(pct / 100.0)

    def _on_remove_underlay(self) -> None:
        self.remove_zone_underlay()

    def start_underlay_calibration_tool(self) -> bool:
        try:
            self._canvas_widget.set_tool_calibrate_underlay()
        except SchematicCanvasV2Error as exc:
            self._set_status(to_ascii_pl(str(exc)))
            return False
        return True

    def start_measure_ruler_tool(self) -> bool:
        self._canvas_widget.set_tool_measure_ruler()
        self._sync_underlay_controls()
        return True

    def calibrate_zone_underlay_from_points(
        self,
        p1_world: CanvasPoint2D,
        p2_world: CanvasPoint2D,
        real_distance_m: float,
    ) -> ProjectUnderlaySI:
        updated = self._canvas_widget.apply_underlay_calibration(
            real_distance_m,
            p1_world=p1_world,
            p2_world=p2_world,
        )
        self.refresh_all_views()
        return updated

    def apply_ruler_length_to_selected_edge(
        self,
        edge_id: str | None = None,
    ) -> float | None:
        try:
            length_m = self._canvas_widget.apply_ruler_length_to_selected_edge(
                edge_id=edge_id
            )
        except SchematicCanvasV2Error as exc:
            self._set_status(to_ascii_pl(str(exc)))
            return None
        self.refresh_all_views()
        return length_m

    def _on_calibrate_underlay_tool(self) -> None:
        self.start_underlay_calibration_tool()

    def _on_measure_ruler_tool(self) -> None:
        self.start_measure_ruler_tool()

    def _on_apply_ruler_length(self) -> None:
        self.apply_ruler_length_to_selected_edge()

    def _on_canvas_calibration_points_selected(
        self,
        p1: CanvasPoint2D,
        p2: CanvasPoint2D,
    ) -> None:
        dist = simpledialog.askfloat(
            "Kalibracja podkladu",
            "Podaj rzeczywista odleglosc miedzy punktami [m]:",
            minvalue=1e-6,
            parent=self,
        )
        if dist is None:
            self._canvas_widget.clear_calibration_points()
            self._canvas_widget.set_tool_select()
            return
        try:
            self.calibrate_zone_underlay_from_points(p1, p2, dist)
        except (UnderlayGeometryError, SchematicCanvasV2Error) as exc:
            self._set_status(to_ascii_pl(str(exc)))
            self._canvas_widget.clear_calibration_points()

    def _on_canvas_ruler_updated(
        self,
        _measurement: RulerMeasurement2D | None,
    ) -> None:
        self._sync_underlay_controls()

    def _sync_zone_selector(
        self,
        zones: tuple[ProjectZoneSI, ...],
        active_zone_id: str | None,
    ) -> None:
        sig = tuple((z.zone_id, z.name) for z in zones)
        if sig != self._zone_signature_cache:
            self._zone_signature_cache = sig
            self._zone_combo.configure(values=[z.zone_id for z in zones])
            for child in self._zone_cards_frame.winfo_children():
                child.destroy()
            for zone in zones:
                ttk.Button(
                    self._zone_cards_frame,
                    text=f"{to_ascii_pl(zone.name)} [{zone.zone_id}]",
                    command=lambda zid=zone.zone_id: self.select_zone(zid),
                ).pack(side=tk.LEFT, padx=2)
        self._zone_combo_var.set(active_zone_id or "")

    def _refresh_status_from_snapshot(self, snap: CoordinatorSnapshot) -> None:
        if snap.state == CoordinatorState.CALCULATING:
            state_str = "Przeliczanie..."
        elif snap.state == CoordinatorState.UP_TO_DATE:
            state_str = "Aktualny"
        else:
            state_str = "Gotowy"

        err_cnt = sum(
            1
            for d in snap.diagnostic_entries
            if d.severity == ValidationSeverity.ERROR
        )
        warn_cnt = sum(
            1
            for d in snap.diagnostic_entries
            if d.severity == ValidationSeverity.WARNING
        )
        self._set_status(
            f"Stan: {state_str} | Bledy: {err_cnt} | Ostrzezenia: {warn_cnt}"
        )

    def select_zone(self, zone_id: str) -> None:
        try:
            self._session.set_active_zone(zone_id)
        except (KeyError, ValueError) as exc:
            raise MainWindowError(f"Cannot select zone {zone_id!r}: {exc}") from exc

        self._canvas_widget.ensure_active_zone_positions(record_history=False)
        if zone_id not in self._fitted_zone_ids:
            self._canvas_widget.fit_to_zone()
            self._fitted_zone_ids.add(zone_id)
        self.refresh_all_views()

    def set_display_preferences(self, new_prefs: DisplayPreferencesSI) -> None:
        old_prefs = self._session.project.preferences
        self._session.update_display_preferences(new_prefs)
        if new_prefs == old_prefs:
            self._update_units_indicator(new_prefs)
            return
        self._inspector_panel.on_preferences_changed(old_prefs, new_prefs)
        self._refresh_views_internal(include_inspector=False)

    def set_inspector_field_text(self, field_name: str, new_text: str) -> None:
        try:
            self._inspector_panel.set_field_text(field_name, new_text)
        except (SchematicPanelsV2Error, KeyError, ValueError) as exc:
            raise MainWindowError(str(exc)) from exc

    def apply_inspector_changes(self) -> bool:
        ok = self._inspector_panel.apply_changes()
        if ok:
            self._on_project_mutated()
        return ok

    def _resolve_default_elbow_90_snapshot(self) -> FittingSnapshotSI:
        fittings = self._catalog_repo.list_fittings()
        if not fittings:
            raise MainWindowError("Catalog contains no fittings for 90-deg sync.")

        ranked = sorted(
            fittings,
            key=lambda f: (
                "elbow" in f.fitting_id.lower() and "90" in f.fitting_id.lower(),
                "std" in f.fitting_id.lower() or "standard" in f.fitting_id.lower(),
                "elbow" in f.fitting_id.lower(),
            ),
            reverse=True,
        )
        return self._catalog_repo.snapshot_fitting(ranked[0].fitting_id)

    def sync_selected_edge_elbows_to_bends(
        self,
        elbow_fitting_id: str | None = None,
    ) -> bool:
        sel = self._session.selection
        if (
            sel.active_zone_id is None
            or len(sel.selected_edge_ids) != 1
            or sel.selected_node_ids
        ):
            self._set_status("Zaznacz dokladnie 1 rure do synchronizacji kolan.")
            return False

        zone_id = sel.active_zone_id
        edge_id = sel.selected_edge_ids[0]
        try:
            elbow_snap = (
                self._catalog_repo.snapshot_fitting(elbow_fitting_id)
                if elbow_fitting_id is not None
                else self._resolve_default_elbow_90_snapshot()
            )
            self._session.apply_zone_edit(
                zone_id,
                lambda z: sync_edge_elbows_to_bends(z, edge_id, elbow_snap),
                f"Sync 90-deg elbows on edge {edge_id}",
            )
        except (KeyError, ValueError) as exc:
            self._set_status(f"Blad synchronizacji kolan: {exc}")
            return False

        self._on_project_mutated()
        return True

    def auto_size_active_zone(
        self,
        *,
        material_id: str | None = None,
    ) -> NetworkSizingResultSI | None:
        zid = self._session.active_zone_id
        if zid is None:
            self._set_status("Auto-dobor sieci: brak aktywnej strefy.")
            return None

        try:
            zone = self._session.project.get_zone(zid)
        except (KeyError, ValueError) as exc:
            self._set_status(f"Auto-dobor sieci: brak strefy ({to_ascii_pl(str(exc))}).")
            return None

        if not zone.edges:
            self._set_status("Auto-dobor sieci: strefa nie zawiera odcinkow rurociagow.")
            return None

        eff_material_id = (
            material_id if material_id is not None else zone.edges[0].pipe.material_id
        )
        try:
            pipe_specs = self._catalog_repo.list_pipes(material_id=eff_material_id)
            candidates = tuple(
                sorted(
                    (self._catalog_repo.snapshot_pipe(spec.pipe_id) for spec in pipe_specs),
                    key=lambda p: (p.inner_diameter_m, p.max_pressure_pa, p.pipe_id),
                )
            )
        except (KeyError, ValueError) as exc:
            self._set_status(
                f"Auto-dobor sieci: blad katalogu ({to_ascii_pl(str(exc))})."
            )
            return None

        if not candidates:
            mat_label = to_ascii_pl(eff_material_id)
            self._set_status(
                f"Auto-dobor sieci: brak kandydatow rur dla materialu {mat_label}."
            )
            return None

        try:
            sized_zone, result = auto_size_project_zone_si(zone, candidates)
        except (NetworkSizingError, ValueError) as exc:
            self._set_status(f"Auto-dobor sieci: blad ({to_ascii_pl(str(exc))}).")
            return None

        self._session.apply_zone_edit(
            zid,
            lambda _z: sized_zone,
            f"Auto-size zone {zid}",
            immediate_calc=True,
        )
        modified_count = sum(1 for summary in result.edge_summaries if summary.was_modified)
        double_riser_count = len(result.double_risers)
        # FIX: Set status after _on_project_mutated to avoid snapshot status overwrite
        self._on_project_mutated()
        self._set_status(
            f"Auto-dobor sieci [{result.status.value}]: "
            f"zmieniono={modified_count}, piony_podwojne={double_riser_count}"
        )
        return result

    def navigate_to_diagnostic_index(self, index: int) -> DiagnosticNavigationTarget:
        if index < 0 or index >= len(self._diagnostic_entries):
            raise MainWindowError(f"Diagnostic index out of range: {index}")

        self.switch_module("network")
        target = self._bottom_tables_panel.navigate_to_diagnostic_index(index)
        self._canvas_widget.ensure_active_zone_positions(record_history=False)
        self._fitted_zone_ids.add(target.zone_id)
        self.refresh_all_views()
        self._canvas_widget.center_on_target(
            target.target_kind.value,
            target.target_id,
        )
        self._canvas_widget.redraw()
        if target.field_name:
            self._inspector_panel.focus_field(target.field_name)
        return target

    def _record_recent_file(self, path: Path) -> None:
        resolved = Path(path)
        self._recent_files = [p for p in self._recent_files if p != resolved]
        self._recent_files.insert(0, resolved)
        self._recent_files = self._recent_files[:8]
        self._start_panel.set_recent_files(self._recent_files)

    def load_template(
        self,
        template_id: ProjectTemplateId | str,
    ) -> CoolNetProjectSI:
        proj = create_project_from_template_si(template_id, repo=self._catalog_repo)
        loaded = self._session.new_project(proj, immediate_calc=True)
        self._fitted_zone_ids.clear()
        self._zone_signature_cache = ()
        if self._session.active_zone_id is not None:
            self._canvas_widget.ensure_active_zone_positions(record_history=False)
            self._canvas_widget.fit_to_zone()
            self._fitted_zone_ids.add(self._session.active_zone_id)
        self.refresh_all_views()
        self._bom_panel.on_session_updated()
        return loaded

    def open_project_path(
        self,
        path: Path | str,
        *,
        recovery_resolver: Callable[[OpenRecoveryInfo], RecoveryChoice] | None = None,
    ) -> CoolNetProjectSI:
        info = inspect_project_recovery(path)
        choice = RecoveryChoice.OPEN_MAIN
        if info.has_autosave and info.autosave_is_newer:
            if recovery_resolver is not None:
                choice = recovery_resolver(info)
            else:
                restore = messagebox.askyesno(
                    "Odzyskiwanie autozapisu",
                    "Znaleziono nowszy plik autozapisu. Czy przywrocic autozapis?",
                    parent=self,
                )
                choice = (
                    RecoveryChoice.RESTORE_AUTOSAVE
                    if restore
                    else RecoveryChoice.DISCARD_AUTOSAVE_AND_OPEN_MAIN
                )

        loaded = self._session.open_project(
            path,
            recovery_choice=choice,
            immediate_calc=True,
        )
        self._fitted_zone_ids.clear()
        self._zone_signature_cache = ()
        self._record_recent_file(Path(path))
        if self._session.active_zone_id is not None:
            self._canvas_widget.ensure_active_zone_positions(record_history=False)
            self._canvas_widget.fit_to_zone()
            self._fitted_zone_ids.add(self._session.active_zone_id)
        self.refresh_all_views()
        self._bom_panel.on_session_updated()
        return loaded

    def save_project_to_path(self, path: Path | str | None = None) -> Path:
        if path is not None:
            saved_path = self._session.save_as(path)
        elif self._session.project_path is not None:
            saved_path = self._session.save()
        else:
            raise MainWindowError("Project path is not set; specify a target path.")
        self._record_recent_file(saved_path)
        self.refresh_all_views()
        return saved_path

    def request_close(
        self,
        *,
        unsaved_resolver: Callable[[], str] | None = None,
    ) -> bool:
        if not self._session.is_dirty:
            self._session.close(discard_unsaved=False)
            self._session_closed = True
            return True

        if unsaved_resolver is not None:
            decision = unsaved_resolver().strip().lower()
        else:
            ans = messagebox.askyesnocancel(
                "Niezapisane zmiany",
                "Projekt ma niezapisane zmiany. Zapisac przed zamknieciem?",
                parent=self,
            )
            decision = "cancel" if ans is None else ("save" if ans else "discard")

        if decision == "cancel":
            return False
        if decision == "discard":
            self._session.close(discard_unsaved=True)
            self._session_closed = True
            return True
        if decision == "save":
            if self._session.project_path is not None:
                self._session.save()
            elif unsaved_resolver is not None:
                raise MainWindowError(
                    "Cannot save dirty project without project_path during close."
                )
            else:
                chosen = filedialog.asksaveasfilename(
                    parent=self,
                    defaultextension=".coolnet.json",
                    filetypes=[
                        ("CoolNet Project", "*.coolnet.json"),
                        ("JSON", "*.json"),
                        ("All files", "*.*"),
                    ],
                )
                if not chosen:
                    return False
                self._session.save_as(chosen)
            self._session.close(discard_unsaved=False)
            self._session_closed = True
            return True

        raise MainWindowError(f"Unsupported close decision: {decision!r}")

    def _seed_quick_pipe_from_active_zone(self) -> None:
        zid = self._session.active_zone_id
        if zid is None:
            return
        try:
            zone = self._session.project.get_zone(zid)
        except KeyError:
            return
        if zone.edges:
            self._quick_pipe_panel.load_from_selected_edge(zone.edges[0].edge_id)

    def run_quick_calculator(self) -> GuiCalculationOutput:
        return self._quick_pipe_panel.run_calculation()

    def _on_start_open_template(self, template_id: ProjectTemplateId) -> None:
        self.load_template(template_id)
        self.switch_module("network")

    def _on_start_open_recent(self, path: Path) -> None:
        try:
            self.open_project_path(path)
            self.switch_module("network")
        except (OSError, ValueError) as exc:
            self._set_status(f"Blad otwierania pliku: {exc}")

    def _on_open_dialog(self) -> None:
        chosen = filedialog.askopenfilename(
            parent=self,
            filetypes=[
                ("CoolNet Project", "*.coolnet.json"),
                ("JSON", "*.json"),
                ("All files", "*.*"),
            ],
        )
        if chosen:
            try:
                self.open_project_path(chosen)
            except (OSError, ValueError) as exc:
                self._set_status(f"Blad otwierania pliku: {exc}")

    def _on_save_action(self) -> None:
        if self._session.project_path is not None:
            try:
                self.save_project_to_path()
            except OSError as exc:
                self._set_status(f"Blad zapisu: {exc}")
        else:
            self._on_save_as_dialog()

    def _on_save_as_dialog(self) -> None:
        chosen = filedialog.asksaveasfilename(
            parent=self,
            defaultextension=".coolnet.json",
            filetypes=[
                ("CoolNet Project", "*.coolnet.json"),
                ("JSON", "*.json"),
                ("All files", "*.*"),
            ],
        )
        if chosen:
            try:
                self.save_project_to_path(chosen)
            except OSError as exc:
                self._set_status(f"Blad zapisu: {exc}")

    def _on_close_menu_action(self) -> None:
        if self.request_close():
            try:
                self.winfo_toplevel().destroy()
            except tk.TclError:
                pass

    def _on_undo(self) -> None:
        if self._session.can_undo:
            self._session.undo()
            self._on_project_mutated()

    def _on_redo(self) -> None:
        if self._session.can_redo:
            self._session.redo()
            self._on_project_mutated()

    def _on_delete_selected(self) -> None:
        if self._canvas_widget.delete_selected_elements():
            self._on_project_mutated()

    def _on_fit_to_zone(self) -> None:
        if self._session.active_zone_id is not None:
            self._canvas_widget.fit_to_zone()
            self._canvas_widget.redraw()

    def _on_auto_layout(self) -> None:
        zid = self._session.active_zone_id
        if zid is None:
            return
        self._session.apply_zone_edit(
            zid,
            lambda z: auto_layout_zone_tree(z, only_missing_positions=False),
            f"Auto-layout zone {zid}",
        )
        self._canvas_widget.fit_to_zone()
        self._on_project_mutated()

    def _on_color_scheme_changed(self) -> None:
        self._canvas_widget.set_color_scheme(
            ColorSchemeMode(self._color_scheme_var.get())
        )

    def _on_zone_combo_selected(self, _event: object = None) -> None:
        zid = self._zone_combo_var.get().strip()
        if zid and zid != self._session.active_zone_id:
            self.select_zone(zid)

    def _on_project_mutated(self) -> None:
        self.refresh_all_views()
        self._bom_panel.on_session_updated()

    def _on_canvas_selection_changed(
        self,
        _selection: SessionSelectionState,
    ) -> None:
        self.refresh_all_views()

    def _on_bottom_selection_changed(
        self,
        _selection: SessionSelectionState,
    ) -> None:
        self.refresh_all_views()

    def _on_center_target(self, target_kind: str, target_id: str | None) -> None:
        self._canvas_widget.center_on_target(target_kind, target_id)
        self._canvas_widget.redraw()

    def _on_diagnostic_navigated(self, target: DiagnosticNavigationTarget) -> None:
        self.switch_module("network")
        self._canvas_widget.ensure_active_zone_positions(record_history=False)
        self._fitted_zone_ids.add(target.zone_id)
        self.refresh_all_views()
        self._canvas_widget.center_on_target(
            target.target_kind.value,
            target.target_id,
        )
        self._canvas_widget.redraw()
        if target.field_name:
            self._inspector_panel.focus_field(target.field_name)

    def _on_open_edge_in_quick_pipe(self, edge_id: str) -> None:
        self._session.set_selection(edge_ids=(edge_id,))
        self._quick_pipe_panel.load_from_selected_edge(edge_id)
        self.switch_module("quick_pipe")

    def _on_open_edge_in_fittings(self, edge_id: str) -> None:
        self._session.set_selection(edge_ids=(edge_id,))
        self.switch_module("fittings")


def launch_main_window(
    *,
    project_path: Path | str | None = None,
    template_id: ProjectTemplateId | str | None = None,
) -> None:
    if project_path is not None and template_id is not None:
        raise MainWindowError("Specify at most one of project_path or template_id.")

    _enable_windows_dpi_awareness()

    root = tk.Tk()
    root.title(DEFAULT_WINDOW_TITLE)
    root.geometry(DEFAULT_WINDOW_GEOMETRY)

    window = CoolNetMainWindow(root)
    window.pack(fill=tk.BOTH, expand=True)

    if project_path is not None:
        window.open_project_path(project_path)
    elif template_id is not None:
        window.load_template(template_id)

    def _on_delete_window() -> None:
        if window.request_close():
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", _on_delete_window)
    root.mainloop()