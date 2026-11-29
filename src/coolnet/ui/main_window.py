"""Main Tkinter/ttk workspace window integrating all CoolNet-Py M5 UI layers."""

from __future__ import annotations

import threading
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Final

from coolnet.catalog.models import FittingSnapshotSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_topology import NodeRole
from coolnet.core.units import STANDARD_ATMOSPHERE_PA
from coolnet.core.validation import ValidationSeverity
from coolnet.gui_sandbox import (
    POPULAR_REFRIGERANTS,
    GuiCalculationInput,
    GuiCalculationOutput,
    build_demo_presets,
    calculate_from_form,
)
from coolnet.project.models import (
    CoolNetProjectSI,
    DisplayPreferencesSI,
    ProjectEdgeSI,
    ProjectNodeSI,
    ProjectZoneSI,
    upsert_zone_edge,
    upsert_zone_node,
)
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
from coolnet.ui.canvas_widget import CanvasInteractionMode, SchematicCanvasWidget
from coolnet.ui.graph_editing import (
    auto_layout_zone_tree,
    compare_edge_bends_to_elbows,
    sync_edge_elbows_to_bends,
)
from coolnet.ui.session_controller import (
    DiagnosticNavigationTarget,
    OpenRecoveryInfo,
    ProjectSessionController,
    RecoveryChoice,
    SessionSelectionState,
    inspect_project_recovery,
)
from coolnet.ui.unit_presenter import (
    DisplayQuantityKind,
    InspectorFieldBuffer,
    UnitPresenterError,
    create_inspector_field,
    edit_inspector_field_text,
    parse_localized_float,
    refresh_inspector_field_units,
    resolve_inspector_field_si,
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

_OPTIONAL_BUFFER_FIELDS: Final[frozenset[str]] = frozenset(
    {"elevation_m", "elevation_change_m"}
)
_BUFFER_FIELD_KINDS: Final[dict[str, DisplayQuantityKind]] = {
    "elevation_m": DisplayQuantityKind.LENGTH,
    "length_m": DisplayQuantityKind.LENGTH,
    "elevation_change_m": DisplayQuantityKind.LENGTH,
    "ambient_heat_w": DisplayQuantityKind.POWER,
}


class MainWindowError(ValueError):
    """Domain or UI coordination error raised by CoolNetMainWindow."""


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
        self._status_text_val = ""

        self._updating_prefs_ui = False
        self._updating_inspector_programmatically = False
        self._updating_tables_programmatically = False

        self._inspector_target_key: tuple[str | None, str, str] | None = None
        self._inspector_loaded_model: ProjectNodeSI | ProjectEdgeSI | None = None
        self._inspector_buffers: dict[str, InspectorFieldBuffer] = {}
        self._inspector_vars: dict[str, tk.StringVar] = {}
        self._inspector_unit_labels: dict[str, ttk.Label] = {}
        self._inspector_widgets: dict[str, tk.Widget] = {}
        self._zeta_extra_edited = False
        self._bends_info_var = tk.StringVar(value="")

        self._build_menubar()
        self._build_toolbar()
        self._build_main_notebooks()
        self._build_status_bar()

        if self._session.active_zone_id is not None:
            self._canvas_widget.ensure_active_zone_positions(record_history=False)
            self._canvas_widget.fit_to_zone()
            self._fitted_zone_ids.add(self._session.active_zone_id)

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
    def canvas_widget(self) -> SchematicCanvasWidget:
        return self._canvas_widget

    @property
    def main_notebook(self) -> ttk.Notebook:
        return self._main_notebook

    @property
    def bottom_notebook(self) -> ttk.Notebook:
        return self._bottom_notebook

    @property
    def nodes_tree(self) -> ttk.Treeview:
        return self._nodes_tree

    @property
    def edges_tree(self) -> ttk.Treeview:
        return self._edges_tree

    @property
    def diagnostics_tree(self) -> ttk.Treeview:
        return self._diagnostics_tree

    @property
    def inspector_buffers(self) -> dict[str, InspectorFieldBuffer]:
        return dict(self._inspector_buffers)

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
        """Thread-safe entry point for external CoordinatorSnapshot notifications."""
        self._enqueue_snapshot(snapshot)

    def process_pending_snapshots(self) -> bool:
        """Consume buffered coordinator snapshots on the Tkinter main thread."""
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
        """Cancel scheduled timers and release owned background resources cleanly."""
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
                label=f"{tmpl.title} ({tmpl.template_id.value})",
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
        view_menu.add_command(
            label="Dopasuj kadr",
            command=self._on_fit_to_zone,
        )
        view_menu.add_command(
            label="Auto-uklad strefy",
            command=self._on_auto_layout,
        )
        menubar.add_cascade(label="Widok", menu=view_menu)

        try:
            top.configure(menu=menubar)
        except tk.TclError:
            pass

    def _build_toolbar(self) -> None:
        outer = ttk.Frame(self, padding=(4, 2))
        outer.pack(side=tk.TOP, fill=tk.X)

        row1 = ttk.Frame(outer)
        row1.pack(side=tk.TOP, fill=tk.X, pady=(0, 2))

        self._templates_info = list_factory_templates()
        tmpl_ids = [t.template_id.value for t in self._templates_info]
        default_tid = (
            ProjectTemplateId.DX_SUCTION_BRANCHED.value
            if ProjectTemplateId.DX_SUCTION_BRANCHED.value in tmpl_ids
            else (tmpl_ids[0] if tmpl_ids else "")
        )
        self._template_var = tk.StringVar(value=default_tid)
        ttk.Label(row1, text="Szablon:").pack(side=tk.LEFT, padx=(0, 2))
        self._template_combo = ttk.Combobox(
            row1,
            textvariable=self._template_var,
            values=tmpl_ids,
            state="readonly",
            width=22,
        )
        self._template_combo.pack(side=tk.LEFT, padx=2)
        ttk.Button(
            row1,
            text="Nowy",
            command=self._on_new_from_toolbar,
        ).pack(side=tk.LEFT, padx=2)
        ttk.Button(row1, text="Otworz", command=self._on_open_dialog).pack(
            side=tk.LEFT, padx=2
        )
        ttk.Button(row1, text="Zapisz", command=self._on_save_action).pack(
            side=tk.LEFT, padx=2
        )
        ttk.Button(
            row1,
            text="Zapisz jako",
            command=self._on_save_as_dialog,
        ).pack(side=tk.LEFT, padx=2)

        ttk.Separator(row1, orient=tk.VERTICAL).pack(
            side=tk.LEFT, fill=tk.Y, padx=4
        )
        self._undo_btn = ttk.Button(row1, text="Cofnij", command=self._on_undo)
        self._undo_btn.pack(side=tk.LEFT, padx=2)
        self._redo_btn = ttk.Button(row1, text="Ponow", command=self._on_redo)
        self._redo_btn.pack(side=tk.LEFT, padx=2)

        ttk.Separator(row1, orient=tk.VERTICAL).pack(
            side=tk.LEFT, fill=tk.Y, padx=4
        )
        self._mode_var = tk.StringVar(value=CanvasInteractionMode.SELECT.value)
        for mode_label, mode_enum in (
            ("SELECT", CanvasInteractionMode.SELECT),
            ("PAN", CanvasInteractionMode.PAN),
            ("SPLIT_EDGE", CanvasInteractionMode.SPLIT_EDGE),
        ):
            ttk.Radiobutton(
                row1,
                text=mode_label,
                value=mode_enum.value,
                variable=self._mode_var,
                command=self._on_canvas_mode_changed,
            ).pack(side=tk.LEFT, padx=2)

        self._show_grid_var = tk.BooleanVar(value=True)
        self._snap_grid_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            row1,
            text="Siatka",
            variable=self._show_grid_var,
            command=self._on_grid_toggle,
        ).pack(side=tk.LEFT, padx=2)
        ttk.Checkbutton(
            row1,
            text="Przyciagaj",
            variable=self._snap_grid_var,
            command=self._on_snap_toggle,
        ).pack(side=tk.LEFT, padx=2)
        ttk.Button(
            row1,
            text="Dopasuj kadr",
            command=self._on_fit_to_zone,
        ).pack(side=tk.LEFT, padx=2)
        ttk.Button(
            row1,
            text="Auto-uklad",
            command=self._on_auto_layout,
        ).pack(side=tk.LEFT, padx=2)

        row2 = ttk.Frame(outer)
        row2.pack(side=tk.TOP, fill=tk.X)
        prefs = self._session.project.preferences

        self._pref_p_var = tk.StringVar(value=prefs.pressure_unit)
        self._pref_dp_var = tk.StringVar(value=prefs.pressure_drop_unit)
        self._pref_t_var = tk.StringVar(value=prefs.temperature_unit)
        self._pref_dt_var = tk.StringVar(value=prefs.temp_delta_unit)
        self._pref_len_var = tk.StringVar(value=prefs.length_unit)
        self._pref_flow_var = tk.StringVar(value=prefs.mass_flow_unit)
        self._pref_patm_var = tk.StringVar(value=f"{prefs.p_atm_pa:.6g}")

        unit_specs: tuple[tuple[str, tk.StringVar, tuple[str, ...], int], ...] = (
            ("p:", self._pref_p_var, PRESSURE_UNIT_CHOICES, 7),
            ("dP:", self._pref_dp_var, PRESSURE_DROP_UNIT_CHOICES, 6),
            ("T:", self._pref_t_var, TEMP_UNIT_CHOICES, 5),
            ("dT:", self._pref_dt_var, TEMP_DELTA_UNIT_CHOICES, 5),
            ("L:", self._pref_len_var, LENGTH_UNIT_CHOICES, 5),
            ("m_dot:", self._pref_flow_var, MASS_FLOW_UNIT_CHOICES, 6),
        )
        for lbl_txt, var, choices, width in unit_specs:
            ttk.Label(row2, text=lbl_txt).pack(side=tk.LEFT, padx=(4, 1))
            cb = ttk.Combobox(
                row2,
                textvariable=var,
                values=choices,
                state="readonly",
                width=width,
            )
            cb.pack(side=tk.LEFT, padx=1)
            cb.bind("<<ComboboxSelected>>", self._on_unit_Toolbar_changed)

        ttk.Label(row2, text="p_atm [Pa]:").pack(side=tk.LEFT, padx=(6, 2))
        patm_entry = ttk.Entry(row2, textvariable=self._pref_patm_var, width=9)
        patm_entry.pack(side=tk.LEFT, padx=1)
        patm_entry.bind("<Return>", self._on_unit_Toolbar_changed)
        ttk.Button(
            row2,
            text="Zastosuj jednostki",
            command=self._on_unit_Toolbar_changed,
        ).pack(side=tk.LEFT, padx=4)

    def _build_main_notebooks(self) -> None:
        self._main_notebook = ttk.Notebook(self)
        self._main_notebook.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self._network_tab = ttk.Frame(self._main_notebook)
        self._quick_calc_tab = ttk.Frame(self._main_notebook)
        self._main_notebook.add(self._network_tab, text="Schemat sieci")
        self._main_notebook.add(
            self._quick_calc_tab,
            text="Szybki kalkulator odcinka",
        )

        self._build_network_tab(self._network_tab)
        self._build_quick_calc_tab(self._quick_calc_tab)

    def _build_network_tab(self, parent: ttk.Frame) -> None:
        zone_bar = ttk.Frame(parent, padding=(4, 2))
        zone_bar.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(zone_bar, text="Strefy:").pack(side=tk.LEFT, padx=(0, 4))

        self._zone_combo_var = tk.StringVar(value="")
        self._zone_combo = ttk.Combobox(
            zone_bar,
            textvariable=self._zone_combo_var,
            values=(),
            state="readonly",
            width=24,
        )
        self._zone_combo.pack(side=tk.LEFT, padx=(0, 6))
        self._zone_combo.bind("<<ComboboxSelected>>", self._on_zone_combo_selected)

        self._zone_cards_frame = ttk.Frame(zone_bar)
        self._zone_cards_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)

        vertical_pane = ttk.PanedWindow(parent, orient=tk.VERTICAL)
        vertical_pane.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        upper_pane = ttk.PanedWindow(vertical_pane, orient=tk.HORIZONTAL)
        vertical_pane.add(upper_pane, weight=3)

        self._canvas_widget = SchematicCanvasWidget(
            upper_pane,
            self._session,
            snap_to_grid=True,
            show_grid=True,
            on_selection_changed=self._on_canvas_selection_changed,
            on_zone_edited=self._on_canvas_zone_edited,
            on_error=self._on_canvas_error,
        )
        upper_pane.add(self._canvas_widget, weight=3)

        inspector_outer = ttk.LabelFrame(
            upper_pane,
            text="Inspektor wlasciwosci",
            padding=6,
        )
        upper_pane.add(inspector_outer, weight=1)
        self._inspector_body = ttk.Frame(inspector_outer)
        self._inspector_body.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self._bottom_notebook = ttk.Notebook(vertical_pane)
        vertical_pane.add(self._bottom_notebook, weight=1)

        nodes_frame = ttk.Frame(self._bottom_notebook)
        edges_frame = ttk.Frame(self._bottom_notebook)
        diag_frame = ttk.Frame(self._bottom_notebook)
        self._bottom_notebook.add(nodes_frame, text="Tabela wezlow")
        self._bottom_notebook.add(edges_frame, text="Tabela rur")
        self._bottom_notebook.add(diag_frame, text="Centrum Diagnostyki")

        self._nodes_tree = self._create_scrolled_treeview(
            nodes_frame,
            columns=(
                "node_id",
                "label",
                "role",
                "elevation",
                "pressure",
                "temperature",
                "mass_flow",
                "status",
            ),
            headings=(
                "ID",
                "Etykieta",
                "Rola",
                "Rzedna",
                "Cisnienie",
                "Temp.",
                "Przeplyw",
                "Stan",
            ),
        )
        self._nodes_tree.bind("<ButtonRelease-1>", self._on_nodes_tree_click)

        self._edges_tree = self._create_scrolled_treeview(
            edges_frame,
            columns=(
                "edge_id",
                "source",
                "target",
                "pipe",
                "diameter",
                "length",
                "mass_flow",
                "velocity",
                "dp_tot",
                "dt_sat",
                "status",
            ),
            headings=(
                "ID",
                "Od",
                "Do",
                "Rura",
                "d_wew",
                "Dlugosc",
                "Przeplyw",
                "Predkosc",
                "dP_calk",
                "dT_sat",
                "Stan",
            ),
        )
        self._edges_tree.bind("<ButtonRelease-1>", self._on_edges_tree_click)

        self._diagnostics_tree = self._create_scrolled_treeview(
            diag_frame,
            columns=("severity", "zone", "target", "field", "code", "message"),
            headings=("Poziom", "Strefa", "Obiekt", "Pole", "Kod", "Komunikat"),
        )
        self._diagnostics_tree.bind(
            "<ButtonRelease-1>",
            self._on_diagnostics_tree_click,
        )
        self._diagnostics_tree.bind(
            "<Double-1>",
            self._on_diagnostics_tree_click,
        )

    def _create_scrolled_treeview(
        self,
        parent: ttk.Frame,
        *,
        columns: tuple[str, ...],
        headings: tuple[str, ...],
    ) -> ttk.Treeview:
        tree = ttk.Treeview(
            parent,
            columns=columns,
            show="headings",
            height=6,
        )
        yscroll = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=yscroll.set)
        for col, head in zip(columns, headings, strict=True):
            tree.heading(col, text=head)
            tree.column(col, width=95, anchor=tk.W)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        yscroll.pack(side=tk.RIGHT, fill=tk.Y)
        return tree

    def _build_quick_calc_tab(self, parent: ttk.Frame) -> None:
        presets = build_demo_presets(self._catalog_repo)
        self._quick_presets = presets
        preset_names = list(presets.keys())

        pipes = self._catalog_repo.list_pipes()
        pipe_ids = [p.pipe_id for p in pipes]
        default_pipe_id = pipe_ids[0] if pipe_ids else ""
        default_fluid = POPULAR_REFRIGERANTS[0] if POPULAR_REFRIGERANTS else "R448A"

        initial_preset = GuiCalculationInput(
            medium_kind="refrigerant",
            fluid_name=default_fluid,
            pipe_id=default_pipe_id,
        )
        selected_preset_name = ""
        for pname, pval in presets.items():
            if pval.medium_kind == "refrigerant":
                initial_preset = pval
                selected_preset_name = pname
                break
        else:
            if preset_names:
                selected_preset_name = preset_names[0]
                initial_preset = presets[selected_preset_name]

        self._quick_base_input = initial_preset

        form_frame = ttk.LabelFrame(
            parent,
            text="Parametry pojedynczego odcinka",
            padding=8,
        )
        form_frame.pack(side=tk.TOP, fill=tk.X, padx=8, pady=6)

        self._qc_preset_var = tk.StringVar(value=selected_preset_name)
        self._qc_fluid_var = tk.StringVar(value=initial_preset.fluid_name)
        self._qc_pipe_var = tk.StringVar(value=initial_preset.pipe_id)
        self._qc_pin_var = tk.StringVar(value=f"{initial_preset.p_in:.6g}")
        self._qc_punit_var = tk.StringVar(value=initial_preset.p_unit)
        self._qc_smode_var = tk.StringVar(value=initial_preset.state_mode)
        self._qc_sval_var = tk.StringVar(value=f"{initial_preset.state_value:.6g}")
        self._qc_len_var = tk.StringVar(value=f"{initial_preset.length_m:.6g}")
        self._qc_elev_var = tk.StringVar(
            value=f"{initial_preset.elevation_change_m:.6g}"
        )
        self._qc_flow_var = tk.StringVar(value=f"{initial_preset.flow_value:.6g}")
        self._qc_funit_var = tk.StringVar(value=initial_preset.flow_unit)

        if preset_names:
            ttk.Label(form_frame, text="Preset:").grid(
                row=0, column=0, sticky=tk.W, padx=4, pady=2
            )
            preset_cb = ttk.Combobox(
                form_frame,
                textvariable=self._qc_preset_var,
                values=preset_names,
                state="readonly",
                width=28,
            )
            preset_cb.grid(row=0, column=1, sticky=tk.EW, padx=4, pady=2)
            preset_cb.bind("<<ComboboxSelected>>", self._on_quick_preset_selected)

        ttk.Label(form_frame, text="Czynnik:").grid(
            row=0, column=2, sticky=tk.W, padx=4, pady=2
        )
        ttk.Combobox(
            form_frame,
            textvariable=self._qc_fluid_var,
            values=list(POPULAR_REFRIGERANTS),
            width=16,
        ).grid(row=0, column=3, sticky=tk.EW, padx=4, pady=2)

        ttk.Label(form_frame, text="Rura (ID):").grid(
            row=1, column=0, sticky=tk.W, padx=4, pady=2
        )
        ttk.Combobox(
            form_frame,
            textvariable=self._qc_pipe_var,
            values=pipe_ids,
            width=28,
        ).grid(row=1, column=1, sticky=tk.EW, padx=4, pady=2)

        ttk.Label(form_frame, text="Cisnienie wlotowe:").grid(
            row=1, column=2, sticky=tk.W, padx=4, pady=2
        )
        pin_box = ttk.Frame(form_frame)
        pin_box.grid(row=1, column=3, sticky=tk.EW, padx=4, pady=2)
        ttk.Entry(pin_box, textvariable=self._qc_pin_var, width=10).pack(
            side=tk.LEFT
        )
        ttk.Combobox(
            pin_box,
            textvariable=self._qc_punit_var,
            values=PRESSURE_UNIT_CHOICES,
            state="readonly",
            width=7,
        ).pack(side=tk.LEFT, padx=(4, 0))

        ttk.Label(form_frame, text="Stan wlotowy:").grid(
            row=2, column=0, sticky=tk.W, padx=4, pady=2
        )
        state_box = ttk.Frame(form_frame)
        state_box.grid(row=2, column=1, sticky=tk.EW, padx=4, pady=2)
        ttk.Combobox(
            state_box,
            textvariable=self._qc_smode_var,
            values=("superheat", "subcooling", "temperature"),
            state="readonly",
            width=13,
        ).pack(side=tk.LEFT)
        ttk.Entry(state_box, textvariable=self._qc_sval_var, width=10).pack(
            side=tk.LEFT, padx=(4, 0)
        )

        ttk.Label(form_frame, text="Dlugosc [m]:").grid(
            row=2, column=2, sticky=tk.W, padx=4, pady=2
        )
        ttk.Entry(form_frame, textvariable=self._qc_len_var, width=14).grid(
            row=2, column=3, sticky=tk.EW, padx=4, pady=2
        )

        ttk.Label(form_frame, text="Roznica wys. [m]:").grid(
            row=3, column=0, sticky=tk.W, padx=4, pady=2
        )
        ttk.Entry(form_frame, textvariable=self._qc_elev_var, width=14).grid(
            row=3, column=1, sticky=tk.EW, padx=4, pady=2
        )

        ttk.Label(form_frame, text="Strumien / moc:").grid(
            row=3, column=2, sticky=tk.W, padx=4, pady=2
        )
        flow_box = ttk.Frame(form_frame)
        flow_box.grid(row=3, column=3, sticky=tk.EW, padx=4, pady=2)
        ttk.Entry(flow_box, textvariable=self._qc_flow_var, width=10).pack(
            side=tk.LEFT
        )
        ttk.Combobox(
            flow_box,
            textvariable=self._qc_funit_var,
            values=MASS_FLOW_UNIT_CHOICES,
            width=7,
        ).pack(side=tk.LEFT, padx=(4, 0))

        ttk.Button(
            form_frame,
            text="Oblicz",
            command=self._on_quick_calc_clicked,
        ).grid(row=4, column=0, columnspan=4, sticky=tk.W, padx=4, pady=(6, 2))

        out_frame = ttk.LabelFrame(parent, text="Wynik obliczen", padding=6)
        out_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        self._quick_result_text = tk.Text(out_frame, height=14, wrap=tk.WORD)
        self._quick_result_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        qscroll = ttk.Scrollbar(
            out_frame,
            orient=tk.VERTICAL,
            command=self._quick_result_text.yview,
        )
        self._quick_result_text.configure(yscrollcommand=qscroll.set)
        qscroll.pack(side=tk.RIGHT, fill=tk.Y)

    def _build_status_bar(self) -> None:
        bar = ttk.Frame(self, padding=(6, 2))
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        self._status_var = tk.StringVar(value="")
        ttk.Label(bar, textvariable=self._status_var, anchor=tk.W).pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )

    def _set_status(self, message: str) -> None:
        self._status_text_val = message
        if not self._destroyed:
            try:
                self._status_var.set(message)
            except tk.TclError:
                pass

    def refresh_all_views(self) -> None:
        """Synchronize title, zone selector, canvas, tables, inspector, and status."""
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

        self._sync_preferences_toolbar(project.preferences)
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

        self._refresh_tables()
        self._refresh_diagnostics_table()
        self._refresh_inspector()
        self._refresh_status_from_snapshot(snap)

    def _sync_preferences_toolbar(self, prefs: DisplayPreferencesSI) -> None:
        self._updating_prefs_ui = True
        try:
            self._pref_p_var.set(prefs.pressure_unit)
            self._pref_dp_var.set(prefs.pressure_drop_unit)
            self._pref_t_var.set(prefs.temperature_unit)
            self._pref_dt_var.set(prefs.temp_delta_unit)
            self._pref_len_var.set(prefs.length_unit)
            self._pref_flow_var.set(prefs.mass_flow_unit)
            self._pref_patm_var.set(f"{prefs.p_atm_pa:.6g}")
        finally:
            self._updating_prefs_ui = False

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
                    text=f"{zone.name} [{zone.zone_id}]",
                    command=lambda zid=zone.zone_id: self.select_zone(zid),
                ).pack(side=tk.LEFT, padx=2)
        self._zone_combo_var.set(active_zone_id or "")

    def _refresh_tables(self) -> None:
        self._updating_tables_programmatically = True
        try:
            self._nodes_tree.delete(*self._nodes_tree.get_children())
            self._edges_tree.delete(*self._edges_tree.get_children())

            if self._session.active_zone_id is None:
                return

            view = self._session.build_zone_presentation_view()
            for nrow in view.node_rows:
                self._nodes_tree.insert(
                    "",
                    tk.END,
                    iid=nrow.node_id,
                    values=(
                        nrow.node_id,
                        nrow.label,
                        nrow.role,
                        nrow.elevation_display,
                        nrow.pressure_display,
                        nrow.temperature_display,
                        nrow.mass_flow_display,
                        str(nrow.visual_level),
                    ),
                )
            for erow in view.edge_rows:
                self._edges_tree.insert(
                    "",
                    tk.END,
                    iid=erow.edge_id,
                    values=(
                        erow.edge_id,
                        erow.source_node_id,
                        erow.target_node_id,
                        erow.pipe_label,
                        erow.inner_diameter_display,
                        erow.length_display,
                        erow.mass_flow_display,
                        erow.velocity_display,
                        erow.delta_p_tot_display,
                        erow.delta_t_sat_display,
                        str(erow.visual_level),
                    ),
                )

            sel = self._session.selection
            valid_nodes = [
                nid for nid in sel.selected_node_ids if self._nodes_tree.exists(nid)
            ]
            valid_edges = [
                eid for eid in sel.selected_edge_ids if self._edges_tree.exists(eid)
            ]
            self._nodes_tree.selection_set(valid_nodes)
            self._edges_tree.selection_set(valid_edges)
        finally:
            self._updating_tables_programmatically = False

    def _refresh_diagnostics_table(self) -> None:
        self._diagnostics_tree.delete(*self._diagnostics_tree.get_children())
        for idx, entry in enumerate(self._diagnostic_entries):
            target_txt = (
                f"{entry.target_kind.value}:{entry.target_id}"
                if entry.target_id
                else entry.target_kind.value
            )
            self._diagnostics_tree.insert(
                "",
                tk.END,
                iid=str(idx),
                values=(
                    entry.severity.value,
                    f"{entry.zone_name} ({entry.zone_id})",
                    target_txt,
                    entry.field_name,
                    entry.code,
                    entry.message,
                ),
            )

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
        """Switch active zone, ensure coordinates, fit camera on first visit, refresh."""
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
        """Switch display units on the fly without rerunning physics or drifting SI."""
        old_prefs = self._session.project.preferences
        self._session.update_display_preferences(new_prefs)

        self._updating_inspector_programmatically = True
        try:
            for fname, buf in list(self._inspector_buffers.items()):
                refreshed = refresh_inspector_field_units(buf, old_prefs, new_prefs)
                self._inspector_buffers[fname] = refreshed
                if fname in self._inspector_vars:
                    self._inspector_vars[fname].set(refreshed.display_text)
                if fname in self._inspector_unit_labels:
                    self._inspector_unit_labels[fname].configure(
                        text=refreshed.unit_symbol
                    )
            for fname, kind in _BUFFER_FIELD_KINDS.items():
                if fname not in self._inspector_buffers and fname in self._inspector_unit_labels:
                    probe = create_inspector_field(fname, 0.0, kind, new_prefs)
                    self._inspector_unit_labels[fname].configure(
                        text=probe.unit_symbol
                    )
        finally:
            self._updating_inspector_programmatically = False

        self.refresh_all_views()

    def _refresh_inspector(self) -> None:
        sel = self._session.selection
        zone_id = sel.active_zone_id

        if (
            zone_id is not None
            and len(sel.selected_node_ids) == 1
            and not sel.selected_edge_ids
        ):
            nid = sel.selected_node_ids[0]
            try:
                node = self._session.project.get_zone(zone_id).get_node(nid)
            except KeyError:
                self._render_summary_inspector(sel)
                return
            tkey = (zone_id, "node", nid)
            if tkey == self._inspector_target_key and node == self._inspector_loaded_model:
                return
            self._render_node_inspector(zone_id, node)
            return

        if (
            zone_id is not None
            and len(sel.selected_edge_ids) == 1
            and not sel.selected_node_ids
        ):
            eid = sel.selected_edge_ids[0]
            try:
                zone = self._session.project.get_zone(zone_id)
                edge = zone.get_edge(eid)
            except KeyError:
                self._render_summary_inspector(sel)
                return
            tkey = (zone_id, "edge", eid)
            if tkey == self._inspector_target_key and edge == self._inspector_loaded_model:
                self._update_edge_bends_summary(zone, eid)
                return
            self._render_edge_inspector(zone, edge)
            return

        self._render_summary_inspector(sel)

    def _clear_inspector_body(self) -> None:
        for child in self._inspector_body.winfo_children():
            child.destroy()
        self._inspector_buffers.clear()
        self._inspector_vars.clear()
        self._inspector_unit_labels.clear()
        self._inspector_widgets.clear()
        self._zeta_extra_edited = False

    def _render_summary_inspector(self, sel: SessionSelectionState) -> None:
        self._clear_inspector_body()
        self._inspector_target_key = None
        self._inspector_loaded_model = None
        msg = (
            f"Zaznaczono wezlow: {len(sel.selected_node_ids)}, "
            f"rur: {len(sel.selected_edge_ids)}"
        )
        ttk.Label(self._inspector_body, text=msg, wraplength=240).pack(
            side=tk.TOP, anchor=tk.W, pady=4
        )

    def _render_node_inspector(self, zone_id: str, node: ProjectNodeSI) -> None:
        self._updating_inspector_programmatically = True
        try:
            self._clear_inspector_body()
            self._inspector_target_key = (zone_id, "node", node.node_id)
            self._inspector_loaded_model = node
            prefs = self._session.project.preferences

            ttk.Label(
                self._inspector_body,
                text=f"Wezel: {node.node_id}",
            ).grid(row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, 4))

            lbl_var = tk.StringVar(value=node.label)
            self._inspector_vars["label"] = lbl_var
            ttk.Label(self._inspector_body, text="Etykieta:").grid(
                row=1, column=0, sticky=tk.W, pady=2
            )
            lbl_entry = ttk.Entry(
                self._inspector_body,
                textvariable=lbl_var,
                width=18,
            )
            lbl_entry.grid(row=1, column=1, columnspan=2, sticky=tk.EW, pady=2)
            self._inspector_widgets["label"] = lbl_entry

            role_var = tk.StringVar(value=node.role.value)
            self._inspector_vars["role"] = role_var
            ttk.Label(self._inspector_body, text="Rola:").grid(
                row=2, column=0, sticky=tk.W, pady=2
            )
            role_cb = ttk.Combobox(
                self._inspector_body,
                textvariable=role_var,
                values=[r.value for r in NodeRole],
                state="readonly",
                width=16,
            )
            role_cb.grid(row=2, column=1, columnspan=2, sticky=tk.EW, pady=2)
            self._inspector_widgets["role"] = role_cb

            self._add_buffered_inspector_row(
                row=3,
                label_text="Rzedna:",
                field_name="elevation_m",
                si_value=node.elevation_m,
                kind=DisplayQuantityKind.LENGTH,
                prefs=prefs,
            )

            ttk.Button(
                self._inspector_body,
                text="Zastosuj zmiany",
                command=self.apply_inspector_changes,
            ).grid(row=4, column=0, columnspan=3, sticky=tk.EW, pady=(8, 2))
        finally:
            self._updating_inspector_programmatically = False

    def _render_edge_inspector(
        self,
        zone: ProjectZoneSI,
        edge: ProjectEdgeSI,
    ) -> None:
        self._updating_inspector_programmatically = True
        try:
            self._clear_inspector_body()
            self._inspector_target_key = (zone.zone_id, "edge", edge.edge_id)
            self._inspector_loaded_model = edge
            prefs = self._session.project.preferences

            ttk.Label(
                self._inspector_body,
                text=(
                    f"Rura: {edge.edge_id} "
                    f"({edge.source_node_id} -> {edge.target_node_id})"
                ),
            ).grid(row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, 4))

            pipe_ids = [p.pipe_id for p in self._catalog_repo.list_pipes()]
            if edge.pipe.pipe_id not in pipe_ids:
                pipe_ids.insert(0, edge.pipe.pipe_id)
            pipe_var = tk.StringVar(value=edge.pipe.pipe_id)
            self._inspector_vars["pipe_id"] = pipe_var
            ttk.Label(self._inspector_body, text="Rura katalog:").grid(
                row=1, column=0, sticky=tk.W, pady=2
            )
            pipe_cb = ttk.Combobox(
                self._inspector_body,
                textvariable=pipe_var,
                values=pipe_ids,
                state="readonly",
                width=18,
            )
            pipe_cb.grid(row=1, column=1, columnspan=2, sticky=tk.EW, pady=2)
            self._inspector_widgets["pipe_id"] = pipe_cb

            self._add_buffered_inspector_row(
                row=2,
                label_text="Dlugosc:",
                field_name="length_m",
                si_value=edge.length_m,
                kind=DisplayQuantityKind.LENGTH,
                prefs=prefs,
            )
            self._add_buffered_inspector_row(
                row=3,
                label_text="dZ:",
                field_name="elevation_change_m",
                si_value=edge.elevation_change_m,
                kind=DisplayQuantityKind.LENGTH,
                prefs=prefs,
            )
            self._add_buffered_inspector_row(
                row=4,
                label_text="Cieplo otoczenia:",
                field_name="ambient_heat_w",
                si_value=edge.ambient_heat_w,
                kind=DisplayQuantityKind.POWER,
                prefs=prefs,
            )

            zeta_var = tk.StringVar(value=f"{edge.zeta_extra:.6g}")
            zeta_var.trace_add("write", self._on_zeta_var_written)
            self._inspector_vars["zeta_extra"] = zeta_var
            ttk.Label(self._inspector_body, text="Zeta dodatk.:").grid(
                row=5, column=0, sticky=tk.W, pady=2
            )
            zeta_entry = ttk.Entry(
                self._inspector_body,
                textvariable=zeta_var,
                width=14,
            )
            zeta_entry.grid(row=5, column=1, sticky=tk.EW, pady=2)
            ttk.Label(self._inspector_body, text="-").grid(
                row=5, column=2, sticky=tk.W, padx=(4, 0)
            )
            self._inspector_widgets["zeta_extra"] = zeta_entry

            ttk.Button(
                self._inspector_body,
                text="Zastosuj zmiany",
                command=self.apply_inspector_changes,
            ).grid(row=6, column=0, columnspan=3, sticky=tk.EW, pady=(8, 4))

            ttk.Separator(self._inspector_body, orient=tk.HORIZONTAL).grid(
                row=7, column=0, columnspan=3, sticky=tk.EW, pady=4
            )
            self._update_edge_bends_summary(zone, edge.edge_id)
            ttk.Label(
                self._inspector_body,
                textvariable=self._bends_info_var,
                wraplength=240,
            ).grid(row=8, column=0, columnspan=3, sticky=tk.W, pady=2)
            ttk.Button(
                self._inspector_body,
                text="Synchronizuj kolana 90° ze schematem 2D",
                command=self.sync_selected_edge_elbows_to_bends,
            ).grid(row=9, column=0, columnspan=3, sticky=tk.EW, pady=(4, 2))
        finally:
            self._updating_inspector_programmatically = False

    def _add_buffered_inspector_row(
        self,
        *,
        row: int,
        label_text: str,
        field_name: str,
        si_value: float | None,
        kind: DisplayQuantityKind,
        prefs: DisplayPreferencesSI,
    ) -> None:
        if si_value is not None:
            buf = create_inspector_field(field_name, si_value, kind, prefs)
            self._inspector_buffers[field_name] = buf
            initial_text = buf.display_text
            unit_symbol = buf.unit_symbol
        else:
            probe = create_inspector_field(field_name, 0.0, kind, prefs)
            initial_text = ""
            unit_symbol = probe.unit_symbol

        var = tk.StringVar(value=initial_text)
        var.trace_add(
            "write",
            lambda *_args, fn=field_name: self._on_buffered_var_written(fn),
        )
        self._inspector_vars[field_name] = var

        ttk.Label(self._inspector_body, text=label_text).grid(
            row=row, column=0, sticky=tk.W, pady=2
        )
        entry = ttk.Entry(self._inspector_body, textvariable=var, width=14)
        entry.grid(row=row, column=1, sticky=tk.EW, pady=2)
        entry.bind("<Return>", lambda _e: self.apply_inspector_changes())
        unit_lbl = ttk.Label(self._inspector_body, text=unit_symbol)
        unit_lbl.grid(row=row, column=2, sticky=tk.W, padx=(4, 0))

        self._inspector_unit_labels[field_name] = unit_lbl
        self._inspector_widgets[field_name] = entry

    def _update_edge_bends_summary(self, zone: ProjectZoneSI, edge_id: str) -> None:
        cmp_res = compare_edge_bends_to_elbows(zone, edge_id)
        self._bends_info_var.set(
            f"Zakrety 2D: {cmp_res.bends_2d} | "
            f"Kolana 90°: {cmp_res.installed_elbows_90} | "
            f"Roznica: {cmp_res.discrepancy:+d}"
        )

    def _on_buffered_var_written(self, field_name: str) -> None:
        if self._updating_inspector_programmatically:
            return
        new_text = self._inspector_vars[field_name].get()
        if field_name in self._inspector_buffers:
            self._inspector_buffers[field_name] = edit_inspector_field_text(
                self._inspector_buffers[field_name],
                new_text,
            )
        else:
            kind = _BUFFER_FIELD_KINDS[field_name]
            prefs = self._session.project.preferences
            seed = create_inspector_field(field_name, 0.0, kind, prefs)
            self._inspector_buffers[field_name] = edit_inspector_field_text(
                seed,
                new_text,
            )

    def _on_zeta_var_written(self, *_args: object) -> None:
        if not self._updating_inspector_programmatically:
            self._zeta_extra_edited = True

    def set_inspector_field_text(self, field_name: str, new_text: str) -> None:
        """Programmatically edit an active inspector field and mark buffer edited."""
        if field_name not in self._inspector_vars:
            raise MainWindowError(
                f"Field {field_name!r} is not active in the current inspector."
            )
        self._updating_inspector_programmatically = True
        try:
            self._inspector_vars[field_name].set(new_text)
        finally:
            self._updating_inspector_programmatically = False

        if field_name in _BUFFER_FIELD_KINDS:
            self._on_buffered_var_written(field_name)
        elif field_name == "zeta_extra":
            self._zeta_extra_edited = True

    def _resolve_buffered_field_value(
        self,
        field_name: str,
        prefs: DisplayPreferencesSI,
    ) -> float | None:
        optional = field_name in _OPTIONAL_BUFFER_FIELDS
        if field_name not in self._inspector_buffers:
            if optional:
                return None
            raise MainWindowError(f"Missing inspector buffer for {field_name!r}.")

        buf = self._inspector_buffers[field_name]
        if optional and buf.is_edited and buf.display_text.strip() == "":
            return None
        return resolve_inspector_field_si(buf, prefs)

    def apply_inspector_changes(self) -> bool:
        """Validate and commit active inspector fields to the SI project model."""
        if self._inspector_target_key is None or self._inspector_loaded_model is None:
            self._set_status("Brak pojedynczego zaznaczenia do edycji w inspektorze.")
            return False

        zone_id, target_type, target_id = self._inspector_target_key
        if zone_id is None:
            self._set_status("Brak aktywnej strefy.")
            return False

        prefs = self._session.project.preferences
        try:
            zone = self._session.project.get_zone(zone_id)
            if target_type == "node":
                cur_node = zone.get_node(target_id)
                label_val = self._inspector_vars["label"].get()
                role_val = NodeRole(self._inspector_vars["role"].get())
                elev_si = self._resolve_buffered_field_value("elevation_m", prefs)
                updated_node = ProjectNodeSI(
                    node_id=cur_node.node_id,
                    role=role_val,
                    label=label_val,
                    elevation_m=elev_si,
                    canvas_pos=cur_node.canvas_pos,
                )
                self._session.apply_zone_edit(
                    zone_id,
                    lambda z: upsert_zone_node(z, updated_node),
                    f"Edit node {cur_node.node_id}",
                )
            elif target_type == "edge":
                cur_edge = zone.get_edge(target_id)
                pipe_id_val = self._inspector_vars["pipe_id"].get().strip()
                pipe_snap = (
                    cur_edge.pipe
                    if pipe_id_val == cur_edge.pipe.pipe_id
                    else self._catalog_repo.snapshot_pipe(pipe_id_val)
                )
                len_si = self._resolve_buffered_field_value("length_m", prefs)
                if len_si is None or len_si <= 0.0:
                    raise ValueError("Pipe length must be greater than zero.")
                dz_si = self._resolve_buffered_field_value(
                    "elevation_change_m",
                    prefs,
                )
                q_si = self._resolve_buffered_field_value("ambient_heat_w", prefs)
                if q_si is None:
                    raise ValueError("Ambient heat cannot be empty.")

                if self._zeta_extra_edited:
                    zeta_si = parse_localized_float(
                        self._inspector_vars["zeta_extra"].get()
                    )
                    if zeta_si < 0.0:
                        raise ValueError("zeta_extra must be non-negative.")
                else:
                    zeta_si = cur_edge.zeta_extra

                updated_edge = ProjectEdgeSI(
                    edge_id=cur_edge.edge_id,
                    source_node_id=cur_edge.source_node_id,
                    target_node_id=cur_edge.target_node_id,
                    pipe=pipe_snap,
                    length_m=len_si,
                    elevation_change_m=dz_si,
                    fittings=cur_edge.fittings,
                    area_changes=cur_edge.area_changes,
                    zeta_extra=zeta_si,
                    ambient_heat_w=q_si,
                    waypoints=cur_edge.waypoints,
                )
                self._session.apply_zone_edit(
                    zone_id,
                    lambda z: upsert_zone_edge(z, updated_edge),
                    f"Edit edge {cur_edge.edge_id}",
                )
            else:
                return False
        except (UnitPresenterError, ValueError, KeyError) as exc:
            self._set_status(f"Blad inspektora: {exc}")
            return False

        self._inspector_loaded_model = None
        self.refresh_all_views()
        return True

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
        """Explicitly synchronize 90-degree elbows on the selected pipe to 2D bends."""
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

        self._inspector_loaded_model = None
        self.refresh_all_views()
        return True

    def navigate_to_diagnostic_index(self, index: int) -> DiagnosticNavigationTarget:
        """Navigate zone, selection, canvas camera, and inspector focus to an issue."""
        if index < 0 or index >= len(self._diagnostic_entries):
            raise MainWindowError(f"Diagnostic index out of range: {index}")

        entry = self._diagnostic_entries[index]
        target = self._session.navigate_to_diagnostic(entry)

        try:
            self._main_notebook.select(self._network_tab)
        except tk.TclError:
            pass

        self._canvas_widget.ensure_active_zone_positions(record_history=False)
        self._fitted_zone_ids.add(target.zone_id)
        self.refresh_all_views()
        self._canvas_widget.center_on_target(
            target.target_kind.value,
            target.target_id,
        )
        self._canvas_widget.redraw()

        widget = self._inspector_widgets.get(target.field_name)
        if widget is not None:
            try:
                widget.focus_set()
            except tk.TclError:
                pass
        return target

    def load_template(
        self,
        template_id: ProjectTemplateId | str,
    ) -> CoolNetProjectSI:
        """Create a project from a factory template and load it into the session."""
        proj = create_project_from_template_si(template_id, repo=self._catalog_repo)
        loaded = self._session.new_project(proj, immediate_calc=True)
        self._fitted_zone_ids.clear()
        self._inspector_loaded_model = None
        if self._session.active_zone_id is not None:
            self._canvas_widget.ensure_active_zone_positions(record_history=False)
            self._canvas_widget.fit_to_zone()
            self._fitted_zone_ids.add(self._session.active_zone_id)
        self.refresh_all_views()
        return loaded

    def open_project_path(
        self,
        path: Path | str,
        *,
        recovery_resolver: Callable[[OpenRecoveryInfo], RecoveryChoice] | None = None,
    ) -> CoolNetProjectSI:
        """Open project file with optional newer-autosave recovery resolution."""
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
        self._inspector_loaded_model = None
        if self._session.active_zone_id is not None:
            self._canvas_widget.ensure_active_zone_positions(record_history=False)
            self._canvas_widget.fit_to_zone()
            self._fitted_zone_ids.add(self._session.active_zone_id)
        self.refresh_all_views()
        return loaded

    def save_project_to_path(self, path: Path | str | None = None) -> Path:
        """Save current project in place or to a newly provided path."""
        if path is not None:
            saved_path = self._session.save_as(path)
        elif self._session.project_path is not None:
            saved_path = self._session.save()
        else:
            raise MainWindowError("Project path is not set; specify a target path.")
        self.refresh_all_views()
        return saved_path

    def request_close(
        self,
        *,
        unsaved_resolver: Callable[[], str] | None = None,
    ) -> bool:
        """Guard unsaved changes and close the underlying session when approved."""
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

    def run_quick_calculator(self) -> GuiCalculationOutput:
        """Run single-segment calculation via headless gui_sandbox.calculate_from_form."""
        try:
            p_in = parse_localized_float(self._qc_pin_var.get())
            s_val = parse_localized_float(self._qc_sval_var.get())
            length_m = parse_localized_float(self._qc_len_var.get())
            elev_m = parse_localized_float(self._qc_elev_var.get())
            flow_val = parse_localized_float(self._qc_flow_var.get())
        except (UnitPresenterError, ValueError) as exc:
            raise MainWindowError(f"Invalid quick calculator input: {exc}") from exc

        base = self._quick_base_input
        prefs = self._session.project.preferences
        form = GuiCalculationInput(
            medium_kind=base.medium_kind,
            fluid_name=self._qc_fluid_var.get().strip(),
            glycol_percent=base.glycol_percent,
            glycol_conc_basis=base.glycol_conc_basis,
            pipe_id=self._qc_pipe_var.get().strip(),
            p_in=p_in,
            p_unit=self._qc_punit_var.get().strip(),
            p_atm_pa=prefs.p_atm_pa if prefs.p_atm_pa > 0 else STANDARD_ATMOSPHERE_PA,
            state_mode=self._qc_smode_var.get().strip(),
            state_value=s_val,
            length_m=length_m,
            elevation_change_m=elev_m,
            flow_mode=base.flow_mode,
            flow_value=flow_val,
            flow_unit=self._qc_funit_var.get().strip(),
            power_delta_t_k=base.power_delta_t_k,
            direction=base.direction,
            fittings=base.fittings,
            out_p_unit=prefs.pressure_unit,
            out_dp_unit=prefs.pressure_drop_unit,
        )
        output = calculate_from_form(form, repo=self._catalog_repo)
        try:
            self._quick_result_text.delete("1.0", tk.END)
            self._quick_result_text.insert("1.0", output.report_text)
        except tk.TclError:
            pass
        return output

    def _on_quick_preset_selected(self, _event: object = None) -> None:
        pname = self._qc_preset_var.get()
        preset = self._quick_presets.get(pname)
        if preset is None:
            return
        self._quick_base_input = preset
        self._qc_fluid_var.set(preset.fluid_name)
        self._qc_pipe_var.set(preset.pipe_id)
        self._qc_pin_var.set(f"{preset.p_in:.6g}")
        self._qc_punit_var.set(preset.p_unit)
        self._qc_smode_var.set(preset.state_mode)
        self._qc_sval_var.set(f"{preset.state_value:.6g}")
        self._qc_len_var.set(f"{preset.length_m:.6g}")
        self._qc_elev_var.set(f"{preset.elevation_change_m:.6g}")
        self._qc_flow_var.set(f"{preset.flow_value:.6g}")
        self._qc_funit_var.set(preset.flow_unit)

    def _on_quick_calc_clicked(self) -> None:
        try:
            out = self.run_quick_calculator()
            self._set_status(out.headline)
        except MainWindowError as exc:
            self._set_status(f"Blad szybkiego kalkulatora: {exc}")

    def _on_new_from_toolbar(self) -> None:
        tid = self._template_var.get().strip()
        if tid:
            self.load_template(tid)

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
            self._inspector_loaded_model = None
            self.refresh_all_views()

    def _on_redo(self) -> None:
        if self._session.can_redo:
            self._session.redo()
            self._inspector_loaded_model = None
            self.refresh_all_views()

    def _on_delete_selected(self) -> None:
        if self._canvas_widget.delete_selected_elements():
            self._inspector_loaded_model = None
            self.refresh_all_views()

    def _on_canvas_mode_changed(self) -> None:
        self._canvas_widget.set_mode(CanvasInteractionMode(self._mode_var.get()))

    def _on_grid_toggle(self) -> None:
        self._canvas_widget.set_show_grid(bool(self._show_grid_var.get()))

    def _on_snap_toggle(self) -> None:
        self._canvas_widget.set_snap_to_grid(bool(self._snap_grid_var.get()))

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
        self._inspector_loaded_model = None
        self.refresh_all_views()

    def _on_unit_Toolbar_changed(self, _event: object = None) -> None:
        if self._updating_prefs_ui:
            return
        cur = self._session.project.preferences
        try:
            p_atm = parse_localized_float(self._pref_patm_var.get())
            if p_atm <= 0.0:
                raise ValueError("Atmospheric pressure must be positive.")
            new_prefs = DisplayPreferencesSI(
                p_atm_pa=p_atm,
                pressure_unit=self._pref_p_var.get(),
                pressure_drop_unit=self._pref_dp_var.get(),
                temperature_unit=self._pref_t_var.get(),
                temp_delta_unit=self._pref_dt_var.get(),
                length_unit=self._pref_len_var.get(),
                diameter_unit=cur.diameter_unit,
                mass_flow_unit=self._pref_flow_var.get(),
                power_unit=cur.power_unit,
            )
            self.set_display_preferences(new_prefs)
        except (UnitPresenterError, ValueError) as exc:
            self._set_status(f"Blad ustawien jednostek: {exc}")

    def _on_zone_combo_selected(self, _event: object = None) -> None:
        zid = self._zone_combo_var.get().strip()
        if zid and zid != self._session.active_zone_id:
            self.select_zone(zid)

    def _on_canvas_selection_changed(
        self,
        _selection: SessionSelectionState,
    ) -> None:
        self.refresh_all_views()

    def _on_canvas_zone_edited(self, _description: str) -> None:
        self._inspector_loaded_model = None
        self.refresh_all_views()

    def _on_canvas_error(self, message: str) -> None:
        self._set_status(message)

    def _on_nodes_tree_click(self, event: tk.Event[tk.Misc]) -> None:
        if self._updating_tables_programmatically:
            return
        row_id = self._nodes_tree.identify_row(event.y)
        if row_id:
            self._session.set_selection(node_ids=(row_id,))
            self.refresh_all_views()

    def _on_edges_tree_click(self, event: tk.Event[tk.Misc]) -> None:
        if self._updating_tables_programmatically:
            return
        row_id = self._edges_tree.identify_row(event.y)
        if row_id:
            self._session.set_selection(edge_ids=(row_id,))
            self.refresh_all_views()

    def _on_diagnostics_tree_click(self, event: tk.Event[tk.Misc]) -> None:
        row_id = self._diagnostics_tree.identify_row(event.y)
        if row_id:
            try:
                idx = int(row_id)
            except ValueError:
                return
            if 0 <= idx < len(self._diagnostic_entries):
                self.navigate_to_diagnostic_index(idx)


def launch_main_window(
    *,
    project_path: Path | str | None = None,
    template_id: ProjectTemplateId | str | None = None,
) -> None:
    """Create a root Tk window, mount CoolNetMainWindow, and start mainloop."""
    if project_path is not None and template_id is not None:
        raise MainWindowError("Specify at most one of project_path or template_id.")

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