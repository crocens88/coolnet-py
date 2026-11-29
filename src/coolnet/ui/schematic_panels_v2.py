"""Right-hand no-empty-state Inspector with PoC Quick-Fix and bottom read-only tables (v2)."""
# Patch 1: Wrapped two lines exceeding 100 chars (E501) in set_field_text and focus_field,
# and generalized _find_zone_report via dataclass field introspection so ZoneCalculationReportSI
# is reliably extracted from ProjectCalculationReportSI regardless of collection field name.

from __future__ import annotations

import math
import re
import tkinter as tk
from collections.abc import Callable
from dataclasses import fields, is_dataclass, replace
from tkinter import ttk

from coolnet.catalog.models import PipeSpecSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.network_topology import NodeRole
from coolnet.core.validation import ValidationSeverity
from coolnet.project.models import (
    DisplayPreferencesSI,
    ProjectEdgeSI,
    ProjectNodeSI,
    ProjectZoneSI,
    upsert_zone_edge,
    upsert_zone_node,
)
from coolnet.ui.calc_coordinator import (
    DiagnosticCenterEntry,
    DiagnosticTargetKind,
)
from coolnet.ui.engineering_cards import (
    EngineeringCardsError,
    EngineeringCardsSection,
)
from coolnet.ui.session_controller import (
    DiagnosticNavigationTarget,
    ProjectSessionController,
    SessionSelectionState,
)
from coolnet.ui.unit_presenter import (
    DisplayQuantityKind,
    EdgeTableRowView,
    InspectorFieldBuffer,
    VisualDiagnosticLevel,
    create_inspector_field,
    edit_inspector_field_text,
    format_quantity_display,
    parse_localized_float,
    refresh_inspector_field_units,
    resolve_inspector_field_si,
)
from coolnet.ui.workbench_helpers import (
    QuickFixSuggestion,
    apply_pipe_to_edge,
    compute_edge_cumulative_dp_pa,
    role_to_ascii_pl,
    suggest_quick_fix_pipe,
    visual_level_to_ascii_pl,
    zone_type_to_ascii_pl,
)

_FONT_LABEL = ("Segoe UI", 9)
_FONT_HEADER = ("Segoe UI", 10, "bold")
_FONT_SUBHEADER = ("Segoe UI", 9, "bold")
_FONT_NUMERIC = ("Consolas", 9)

_NATURAL_SPLIT_RE = re.compile(r"(\d+)")
_ROLE_BY_ASCII_PL: dict[str, NodeRole] = {role_to_ascii_pl(r): r for r in NodeRole}

_LEVEL_TAG_MAP: dict[VisualDiagnosticLevel, tuple[str, str, str]] = {
    VisualDiagnosticLevel.INACTIVE_OR_DRAFT: ("level_draft", "#5F6B7A", "#F4F6F8"),
    VisualDiagnosticLevel.OK: ("level_ok", "#1B4332", "#FFFFFF"),
    VisualDiagnosticLevel.CRITICAL_PATH: ("level_crit_path", "#0B4F6C", "#EBF5FB"),
    VisualDiagnosticLevel.WARNING: ("level_warning", "#7D4E00", "#FEF5E7"),
    VisualDiagnosticLevel.CRITICAL_ALARM: ("level_alarm", "#78281F", "#FDEDEC"),
}


class SchematicPanelsV2Error(ValueError):
    """Raised when schematic panels v2 receive invalid field, index, or widget arguments."""


def _find_active_zone(session: ProjectSessionController) -> ProjectZoneSI | None:
    project = session.project
    zone_id = session.active_zone_id
    if zone_id is not None:
        for zone in project.zones:
            if zone.zone_id == zone_id:
                return zone
    return project.zones[0] if project.zones else None


def _find_zone_report(report: object | None, zone_id: str) -> object | None:
    if report is None:
        return None
    for getter_name in ("get_zone_report", "get_zone"):
        getter = getattr(report, getter_name, None)
        if callable(getter):
            try:
                return getter(zone_id)
            except (KeyError, ValueError):
                return None
    if is_dataclass(report):
        for fld in fields(report):
            val = getattr(report, fld.name)
            if isinstance(val, dict) and zone_id in val:
                return val[zone_id]
            if isinstance(val, (tuple, list)):
                for item in val:
                    is_rep = "Report" in type(item).__name__
                    if is_rep and getattr(item, "zone_id", None) == zone_id:
                        return item
    return None


def _role_str_to_ascii_pl(raw_role: str | NodeRole) -> str:
    if isinstance(raw_role, NodeRole):
        return role_to_ascii_pl(raw_role)
    if raw_role in _ROLE_BY_ASCII_PL:
        return raw_role
    try:
        return role_to_ascii_pl(NodeRole(raw_role.strip().lower()))
    except ValueError:
        return raw_role


def _severity_to_ascii_pl(severity: ValidationSeverity) -> str:
    if severity == ValidationSeverity.ERROR:
        return "ALARM"
    return "OSTRZ"


def _target_to_ascii_pl(kind: DiagnosticTargetKind, target_id: str | None) -> str:
    if kind == DiagnosticTargetKind.NODE:
        return f"Wezel: {target_id or '-'}"
    if kind == DiagnosticTargetKind.EDGE:
        return f"Rura: {target_id or '-'}"
    return "Strefa"


def _build_critical_path_summary(
    zone: ProjectZoneSI,
    zone_report: object | None,
    prefs: DisplayPreferencesSI,
) -> str:
    if zone_report is None:
        return "Brak wynikow obliczen (szkic)"
    best_edge_id: str | None = None
    best_sink_id: str | None = None
    best_dp_pa: float | None = None
    for edge in zone.edges:
        cum_dp = compute_edge_cumulative_dp_pa(edge.edge_id, zone_report)
        if cum_dp is not None and (best_dp_pa is None or cum_dp > best_dp_pa):
            best_dp_pa = cum_dp
            best_edge_id = edge.edge_id
            best_sink_id = edge.target_node_id
    if best_dp_pa is None:
        return "Brak aktywnej sciezki krytycznej"
    dp_str = format_quantity_display(best_dp_pa, DisplayQuantityKind.PRESSURE_DROP, prefs)
    return f"Cel: {best_sink_id} ({best_edge_id}), dp max: {dp_str}"


def _cell_sort_key(raw_value: str) -> tuple[int, float, tuple[int | str, ...]]:
    text = raw_value.strip()
    if not text or text == "-":
        return (2, 0.0, ())
    first_token = text.split()[0]
    try:
        num = parse_localized_float(first_token)
        if math.isfinite(num):
            return (0, num, (text.lower(),))
    except ValueError:
        pass
    parts: list[int | str] = []
    for chunk in _NATURAL_SPLIT_RE.split(text.lower()):
        if not chunk:
            continue
        if chunk.isdigit():
            parts.append(int(chunk))
        else:
            parts.append(chunk)
    return (1, 0.0, tuple(parts))


class SchematicInspectorPanel(ttk.Frame):
    """Right-side context-sensitive Inspector panel without an empty state."""

    def __init__(
        self,
        master: tk.Misc,
        session: ProjectSessionController,
        catalog_repo: CatalogRepository,
        *,
        on_project_mutated: Callable[[], None] | None = None,
        on_status_message: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(master, padding=8)
        self._session = session
        self._catalog_repo = catalog_repo
        self._on_project_mutated = on_project_mutated
        self._on_status_message = on_status_message

        proj_prefs = getattr(session.project, "display_preferences", None)
        self._prefs: DisplayPreferencesSI = (
            proj_prefs if isinstance(proj_prefs, DisplayPreferencesSI) else DisplayPreferencesSI()
        )
        self._last_project_prefs: DisplayPreferencesSI = self._prefs

        self._mode: str = "zone"
        self._buffers: dict[str, InspectorFieldBuffer] = {}
        self._optional_fields: set[str] = set()
        self._null_fields: set[str] = set()
        self._scalar_texts: dict[str, str] = {}
        self._scalar_edited: set[str] = set()
        self._string_vars: dict[str, tk.StringVar] = {}
        self._unit_labels: dict[str, ttk.Label] = {}
        self._field_widgets: dict[str, tk.Widget] = {}
        self._pipe_choice_map: dict[str, str] = {}
        self._current_quick_fix: QuickFixSuggestion | None = None
        self._updating_vars: bool = False
        self._layout_key: tuple[str, str | None, str | None, bool] | None = None
        self._readonly_labels: dict[str, ttk.Label] = {}
        self._header_label: ttk.Label | None = None
        self._qf_reason_label: tk.Label | None = None
        self._qf_button: ttk.Button | None = None
        self._pipe_combo_material_id: str | None = None

        self.columnconfigure(0, weight=1)
        self._body = ttk.Frame(self)
        self._body.grid(row=0, column=0, sticky="nsew")
        self._body.columnconfigure(1, weight=1)

        # FIX: Keep EngineeringCardsSection outside _body so in-place state survives rebuilds.
        self._engineering_cards = EngineeringCardsSection(self)
        self._engineering_cards.grid(row=1, column=0, sticky="nsew", pady=(8, 0))

        self.refresh()

    @property
    def engineering_cards(self) -> EngineeringCardsSection:
        return self._engineering_cards

    @property
    def inspector_mode(self) -> str:
        return self._mode

    @property
    def inspector_buffers(self) -> dict[str, InspectorFieldBuffer]:
        return dict(self._buffers)

    @property
    def current_quick_fix(self) -> QuickFixSuggestion | None:
        return self._current_quick_fix

    def _emit_status(self, message: str) -> None:
        if self._on_status_message is not None:
            self._on_status_message(message)

    def _sync_prefs_from_project(self) -> None:
        proj_prefs = getattr(
            self._session.project,
            "preferences",
            getattr(self._session.project, "display_preferences", None),
        )
        if isinstance(proj_prefs, DisplayPreferencesSI) and proj_prefs != self._last_project_prefs:
            self._prefs = proj_prefs
            self._last_project_prefs = proj_prefs

    def _clear_body(self) -> None:
        self._updating_vars = True
        try:
            # FIX: Break StringVar trace reference cycles before Tcl teardown.
            for var in self._string_vars.values():
                for mode, cb_name in var.trace_info():
                    try:
                        var.trace_remove(mode, cb_name)
                    except tk.TclError:
                        pass
            for child in list(self._body.winfo_children()):
                child.destroy()
            self._buffers.clear()
            self._optional_fields.clear()
            self._null_fields.clear()
            self._scalar_texts.clear()
            self._scalar_edited.clear()
            self._string_vars.clear()
            self._unit_labels.clear()
            self._field_widgets.clear()
            self._pipe_choice_map.clear()
            self._current_quick_fix = None
            self._layout_key = None
            self._readonly_labels.clear()
            self._header_label = None
            self._qf_reason_label = None
            self._qf_button = None
            self._pipe_combo_material_id = None
        finally:
            self._updating_vars = False

    def destroy(self) -> None:
        try:
            self._engineering_cards.destroy()
        except tk.TclError:
            pass
        try:
            self._clear_body()
        except tk.TclError:
            pass
        try:
            super().destroy()
        except tk.TclError:
            pass

    def _resolve_mode(self, zone: ProjectZoneSI | None) -> str:
        if zone is None:
            return "zone"
        sel = self._session.selection
        n_nodes = len(sel.selected_node_ids)
        n_edges = len(sel.selected_edge_ids)
        if n_nodes == 0 and n_edges == 0:
            return "zone"
        if n_nodes == 1 and n_edges == 0:
            try:
                zone.get_node(sel.selected_node_ids[0])
                return "node"
            except (KeyError, ValueError):
                return "zone"
        if n_nodes == 0 and n_edges == 1:
            try:
                zone.get_edge(sel.selected_edge_ids[0])
                return "edge"
            except (KeyError, ValueError):
                return "zone"
        return "multi"

    def _add_readonly_row(
        self,
        row_idx: int,
        label_text: str,
        value_text: str,
        *,
        numeric: bool = False,
        key: str | None = None,
    ) -> int:
        lbl = ttk.Label(self._body, text=label_text, font=_FONT_LABEL)
        lbl.grid(row=row_idx, column=0, sticky="w", padx=(0, 8), pady=2)
        val_lbl = ttk.Label(
            self._body,
            text=value_text,
            font=_FONT_NUMERIC if numeric else _FONT_LABEL,
            anchor="e" if numeric else "w",
        )
        val_lbl.grid(row=row_idx, column=1, columnspan=2, sticky="ew", pady=2)
        if key is not None:
            self._readonly_labels[key] = val_lbl
        return row_idx + 1

    def _add_buffer_row(
        self,
        row_idx: int,
        field_name: str,
        label_text: str,
        value_si: float | None,
        kind: DisplayQuantityKind,
        *,
        optional: bool = False,
    ) -> int:
        if optional:
            self._optional_fields.add(field_name)
        if value_si is None:
            seed = create_inspector_field(field_name, 0.0, kind, self._prefs)
            buf = InspectorFieldBuffer(
                field_name=field_name,
                kind=kind,
                original_si=0.0,
                display_text="",
                unit_symbol=seed.unit_symbol,
                is_edited=False,
            )
            self._null_fields.add(field_name)
        else:
            buf = create_inspector_field(field_name, value_si, kind, self._prefs)
        self._buffers[field_name] = buf

        lbl = ttk.Label(self._body, text=label_text, font=_FONT_LABEL)
        lbl.grid(row=row_idx, column=0, sticky="w", padx=(0, 8), pady=2)

        self._updating_vars = True
        try:
            var = tk.StringVar(master=self._body, value=buf.display_text)
        finally:
            self._updating_vars = False
        var.trace_add("write", lambda *_args, fn=field_name: self._on_var_written(fn))
        self._string_vars[field_name] = var

        entry = ttk.Entry(self._body, textvariable=var, font=_FONT_NUMERIC, justify="right")
        entry.grid(row=row_idx, column=1, sticky="ew", pady=2)
        self._field_widgets[field_name] = entry

        unit_lbl = ttk.Label(self._body, text=buf.unit_symbol, font=_FONT_LABEL, width=7)
        unit_lbl.grid(row=row_idx, column=2, sticky="w", padx=(4, 0), pady=2)
        self._unit_labels[field_name] = unit_lbl
        return row_idx + 1

    def _add_text_entry_row(
        self,
        row_idx: int,
        field_name: str,
        label_text: str,
        initial_text: str,
        *,
        numeric: bool = False,
    ) -> int:
        self._scalar_texts[field_name] = initial_text
        lbl = ttk.Label(self._body, text=label_text, font=_FONT_LABEL)
        lbl.grid(row=row_idx, column=0, sticky="w", padx=(0, 8), pady=2)

        self._updating_vars = True
        try:
            var = tk.StringVar(master=self._body, value=initial_text)
        finally:
            self._updating_vars = False
        var.trace_add("write", lambda *_args, fn=field_name: self._on_var_written(fn))
        self._string_vars[field_name] = var

        entry = ttk.Entry(
            self._body,
            textvariable=var,
            font=_FONT_NUMERIC if numeric else _FONT_LABEL,
            justify="right" if numeric else "left",
        )
        entry.grid(row=row_idx, column=1, columnspan=2, sticky="ew", pady=2)
        self._field_widgets[field_name] = entry
        return row_idx + 1

    def _add_combobox_row(
        self,
        row_idx: int,
        field_name: str,
        label_text: str,
        values: list[str],
        initial_value: str,
    ) -> int:
        self._scalar_texts[field_name] = initial_value
        lbl = ttk.Label(self._body, text=label_text, font=_FONT_LABEL)
        lbl.grid(row=row_idx, column=0, sticky="w", padx=(0, 8), pady=2)

        self._updating_vars = True
        try:
            var = tk.StringVar(master=self._body, value=initial_value)
        finally:
            self._updating_vars = False
        var.trace_add("write", lambda *_args, fn=field_name: self._on_var_written(fn))
        self._string_vars[field_name] = var

        combo = ttk.Combobox(
            self._body,
            textvariable=var,
            values=values,
            state="readonly",
            font=_FONT_LABEL,
        )
        combo.grid(row=row_idx, column=1, columnspan=2, sticky="ew", pady=2)
        self._field_widgets[field_name] = combo
        return row_idx + 1

    def _on_var_written(self, field_name: str) -> None:
        if self._updating_vars:
            return
        var = self._string_vars.get(field_name)
        if var is None:
            return
        self._apply_text_to_state(field_name, var.get(), sync_var=False)

    def _apply_text_to_state(self, field_name: str, new_text: str, *, sync_var: bool) -> None:
        if field_name in self._buffers:
            buf = self._buffers[field_name]
            stripped = new_text.strip()
            if field_name in self._optional_fields and stripped in ("", "-"):
                updated = InspectorFieldBuffer(
                    field_name=buf.field_name,
                    kind=buf.kind,
                    original_si=buf.original_si,
                    display_text=new_text,
                    unit_symbol=buf.unit_symbol,
                    is_edited=True,
                )
                self._null_fields.add(field_name)
            else:
                updated = edit_inspector_field_text(buf, new_text)
                self._null_fields.discard(field_name)
            self._buffers[field_name] = updated
        elif field_name in self._scalar_texts:
            self._scalar_texts[field_name] = new_text
            self._scalar_edited.add(field_name)
        else:
            raise SchematicPanelsV2Error(f"Unknown or inactive inspector field: {field_name!r}")

        if sync_var and field_name in self._string_vars:
            self._updating_vars = True
            try:
                self._string_vars[field_name].set(new_text)
            finally:
                self._updating_vars = False

    def _set_readonly_text(self, key: str, value_text: str) -> None:
        lbl = self._readonly_labels.get(key)
        if lbl is not None and str(lbl.cget("text")) != value_text:
            lbl.configure(text=value_text)

    def _update_buffer_in_place(
        self, field_name: str, value_si: float | None, kind: DisplayQuantityKind
    ) -> None:
        if value_si is None:
            seed = create_inspector_field(field_name, 0.0, kind, self._prefs)
            buf = InspectorFieldBuffer(
                field_name=field_name,
                kind=kind,
                original_si=0.0,
                display_text="",
                unit_symbol=seed.unit_symbol,
                is_edited=False,
            )
            self._null_fields.add(field_name)
        else:
            buf = create_inspector_field(field_name, value_si, kind, self._prefs)
            self._null_fields.discard(field_name)
        self._buffers[field_name] = buf
        self._updating_vars = True
        try:
            var = self._string_vars.get(field_name)
            if var is not None and var.get() != buf.display_text:
                var.set(buf.display_text)
        finally:
            self._updating_vars = False
        unit_lbl = self._unit_labels.get(field_name)
        if unit_lbl is not None and str(unit_lbl.cget("text")) != buf.unit_symbol:
            unit_lbl.configure(text=buf.unit_symbol)

    def _update_scalar_in_place(self, field_name: str, new_text: str) -> None:
        self._scalar_texts[field_name] = new_text
        self._updating_vars = True
        try:
            var = self._string_vars.get(field_name)
            if var is not None and var.get() != new_text:
                var.set(new_text)
        finally:
            self._updating_vars = False

    def _populate_pipe_choices(self, edge: ProjectEdgeSI) -> tuple[list[str], str]:
        pipe_specs: tuple[PipeSpecSI, ...] = self._catalog_repo.list_pipes(
            material_id=edge.pipe.material_id
        )
        if not pipe_specs:
            pipe_specs = self._catalog_repo.list_pipes()
        combo_labels: list[str] = []
        current_display = f"{edge.pipe.label} [{edge.pipe.pipe_id}]"
        self._pipe_choice_map.clear()
        self._pipe_choice_map[current_display] = edge.pipe.pipe_id
        self._pipe_choice_map[edge.pipe.pipe_id] = edge.pipe.pipe_id
        self._pipe_choice_map[edge.pipe.label] = edge.pipe.pipe_id
        for spec in pipe_specs:
            disp = f"{spec.label} [{spec.pipe_id}]"
            combo_labels.append(disp)
            self._pipe_choice_map[disp] = spec.pipe_id
            self._pipe_choice_map[spec.pipe_id] = spec.pipe_id
            self._pipe_choice_map[spec.label] = spec.pipe_id
        if current_display not in combo_labels:
            combo_labels.insert(0, current_display)
        self._pipe_combo_material_id = edge.pipe.material_id
        return combo_labels, current_display

    def _edge_results_texts(
        self,
        zone: ProjectZoneSI,
        edge: ProjectEdgeSI,
        zone_report: object | None,
        diagnostics: tuple[DiagnosticCenterEntry, ...],
    ) -> tuple[str, str, str, str, str]:
        edge_row = self._find_edge_row_view(zone.zone_id, edge.edge_id)
        vel_str = edge_row.velocity_display if edge_row is not None else "-"
        dp_seg_str = edge_row.delta_p_tot_display if edge_row is not None else "-"
        dtsat_str = edge_row.delta_t_sat_display if edge_row is not None else "-"
        cum_dp_pa = compute_edge_cumulative_dp_pa(edge.edge_id, zone_report)
        dp_cum_str = format_quantity_display(
            cum_dp_pa, DisplayQuantityKind.PRESSURE_DROP, self._prefs
        )
        edge_diags = [
            d
            for d in diagnostics
            if d.zone_id == zone.zone_id
            and d.target_kind == DiagnosticTargetKind.EDGE
            and d.target_id == edge.edge_id
        ]
        alarm_text = (
            "Brak alarmow"
            if not edge_diags
            else "\n".join(
                f"[{_severity_to_ascii_pl(d.severity)}] {d.code}: {d.message}" for d in edge_diags
            )
        )
        return vel_str, dp_seg_str, dp_cum_str, dtsat_str, alarm_text

    def refresh(self) -> None:
        self._sync_prefs_from_project()
        zone = _find_active_zone(self._session)
        mode = self._resolve_mode(zone)
        snap = self._session.calc_snapshot()
        zone_report = _find_zone_report(snap.report, zone.zone_id) if zone is not None else None

        if zone is None:
            self._clear_body()
            self._mode = "zone"
            ttk.Label(self._body, text="Brak aktywnej strefy", font=_FONT_HEADER).grid(
                row=0, column=0, columnspan=3, sticky="w"
            )
            return

        target_id: str | None = None
        quick_fix: QuickFixSuggestion | None = None
        if mode == "node":
            target_id = self._session.selection.selected_node_ids[0]
        elif mode == "edge":
            target_id = self._session.selection.selected_edge_ids[0]
            quick_fix = suggest_quick_fix_pipe(
                zone, target_id, zone_report, self._catalog_repo
            )

        # FIX: Update ttk widgets in-place when mode and selected target stay unchanged.
        new_layout_key = (mode, zone.zone_id, target_id, quick_fix is not None)
        if new_layout_key == self._layout_key:
            self._mode = mode
            self._scalar_edited.clear()
            if mode == "zone":
                self._update_zone_in_place(zone, zone_report)
            elif mode == "node" and target_id is not None:
                self._update_node_in_place(zone.get_node(target_id))
            elif mode == "edge" and target_id is not None:
                self._update_edge_in_place(
                    zone, zone.get_edge(target_id), zone_report, snap.diagnostic_entries, quick_fix
                )
            else:
                self._update_multi_in_place()
        else:
            self._clear_body()
            self._mode = mode
            self._layout_key = new_layout_key
            if mode == "zone":
                self._build_zone_mode(zone, zone_report)
            elif mode == "node" and target_id is not None:
                self._build_node_mode(zone.get_node(target_id))
            elif mode == "edge" and target_id is not None:
                self._build_edge_mode(
                    zone, zone.get_edge(target_id), zone_report, snap.diagnostic_entries, quick_fix
                )
            else:
                self._build_multi_mode()

        if mode == "zone":
            self._engineering_cards.bind_zone(zone.engineering, self._prefs)
        elif mode == "node" and target_id is not None:
            self._engineering_cards.bind_node(zone.get_node(target_id).engineering, self._prefs)
        elif mode == "edge" and target_id is not None:
            self._engineering_cards.bind_edge(zone.get_edge(target_id).engineering, self._prefs)

        focused = self._session.selection.focused_field
        if focused:
            self.focus_field(focused)

    def _build_zone_mode(self, zone: ProjectZoneSI, zone_report: object | None) -> None:
        row = 0
        self._header_label = ttk.Label(
            self._body, text="Parametry aktywnej strefy", font=_FONT_HEADER
        )
        self._header_label.grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 6))
        row += 1
        row = self._add_readonly_row(
            row, "Strefa:", f"{zone.name} ({zone.zone_id})", key="zone_name"
        )
        row = self._add_readonly_row(
            row, "Typ strefy:", zone_type_to_ascii_pl(zone.zone_type), key="zone_type"
        )
        fluid_display = zone.fluid_name if zone.fluid_name else "Czynnik wtorny / brak"
        row = self._add_text_entry_row(row, "fluid_name", "Czynnik:", fluid_display)
        row = self._add_buffer_row(
            row,
            "root_pressure_pa",
            "Cisnienie bazowe:",
            zone.calculation.root_pressure_pa,
            DisplayQuantityKind.PRESSURE_STATE,
            optional=True,
        )
        row = self._add_buffer_row(
            row,
            "zone_max_delta_t_sat_k",
            "Maks. dTsat strefy:",
            zone.calculation.zone_max_delta_t_sat_k,
            DisplayQuantityKind.TEMP_DELTA,
            optional=True,
        )
        crit_summary = _build_critical_path_summary(zone, zone_report, self._prefs)
        row = self._add_readonly_row(row, "Sciezka kryt.:", crit_summary, key="crit_summary")

        btn = ttk.Button(self._body, text="Zastosuj", command=self.apply_changes)
        btn.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(8, 0))

    def _update_zone_in_place(self, zone: ProjectZoneSI, zone_report: object | None) -> None:
        self._set_readonly_text("zone_name", f"{zone.name} ({zone.zone_id})")
        self._set_readonly_text("zone_type", zone_type_to_ascii_pl(zone.zone_type))
        fluid_display = zone.fluid_name if zone.fluid_name else "Czynnik wtorny / brak"
        self._update_scalar_in_place("fluid_name", fluid_display)
        self._update_buffer_in_place(
            "root_pressure_pa",
            zone.calculation.root_pressure_pa,
            DisplayQuantityKind.PRESSURE_STATE,
        )
        self._update_buffer_in_place(
            "zone_max_delta_t_sat_k",
            zone.calculation.zone_max_delta_t_sat_k,
            DisplayQuantityKind.TEMP_DELTA,
        )
        self._set_readonly_text(
            "crit_summary", _build_critical_path_summary(zone, zone_report, self._prefs)
        )

    def _build_node_mode(self, node: ProjectNodeSI) -> None:
        row = 0
        self._header_label = ttk.Label(
            self._body, text=f"Wezel: {node.node_id}", font=_FONT_HEADER
        )
        self._header_label.grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 6))
        row += 1
        row = self._add_text_entry_row(row, "label", "Etykieta:", node.label)
        role_labels = [role_to_ascii_pl(r) for r in NodeRole]
        row = self._add_combobox_row(
            row, "role", "Rola:", role_labels, role_to_ascii_pl(node.role)
        )
        row = self._add_buffer_row(
            row,
            "elevation_m",
            "Rzedna:",
            node.elevation_m,
            DisplayQuantityKind.LENGTH,
            optional=True,
        )

        btn = ttk.Button(self._body, text="Zastosuj", command=self.apply_changes)
        btn.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(8, 0))

    def _update_node_in_place(self, node: ProjectNodeSI) -> None:
        self._update_scalar_in_place("label", node.label)
        self._update_scalar_in_place("role", role_to_ascii_pl(node.role))
        self._update_buffer_in_place("elevation_m", node.elevation_m, DisplayQuantityKind.LENGTH)

    def _build_edge_mode(
        self,
        zone: ProjectZoneSI,
        edge: ProjectEdgeSI,
        zone_report: object | None,
        diagnostics: tuple[DiagnosticCenterEntry, ...],
        quick_fix: QuickFixSuggestion | None,
    ) -> None:
        row = 0
        self._header_label = ttk.Label(
            self._body,
            text=f"Rura: {edge.edge_id} ({edge.source_node_id} -> {edge.target_node_id})",
            font=_FONT_HEADER,
        )
        self._header_label.grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 6))
        row += 1

        self._current_quick_fix = quick_fix
        if self._current_quick_fix is not None:
            banner = tk.Frame(self._body, bg="#FDEDEC", bd=1, relief="solid", padx=6, pady=4)
            banner.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(0, 6))
            banner.columnconfigure(0, weight=1)
            self._qf_reason_label = tk.Label(
                banner,
                text=self._current_quick_fix.reason_ascii_pl,
                bg="#FDEDEC",
                fg="#78281F",
                font=_FONT_LABEL,
                anchor="w",
                justify="left",
            )
            self._qf_reason_label.grid(row=0, column=0, sticky="ew")
            self._qf_button = ttk.Button(
                banner,
                text=self._current_quick_fix.button_text_ascii_pl,
                command=self.apply_quick_fix,
            )
            self._qf_button.grid(row=1, column=0, sticky="ew", pady=(4, 0))
            row += 1

        combo_labels, current_display = self._populate_pipe_choices(edge)
        row = self._add_combobox_row(row, "pipe", "Rura katalogowa:", combo_labels, current_display)
        row = self._add_buffer_row(
            row, "length_m", "Dlugosc:", edge.length_m, DisplayQuantityKind.LENGTH
        )
        row = self._add_buffer_row(
            row,
            "elevation_change_m",
            "Zmiana rzednej:",
            edge.elevation_change_m,
            DisplayQuantityKind.LENGTH,
            optional=True,
        )
        row = self._add_text_entry_row(
            row, "zeta_extra", "Zeta dodatkowe:", f"{edge.zeta_extra:.6g}", numeric=True
        )
        row = self._add_buffer_row(
            row,
            "ambient_heat_w",
            "Cieplo otoczenia:",
            edge.ambient_heat_w,
            DisplayQuantityKind.POWER,
        )

        btn = ttk.Button(self._body, text="Zastosuj", command=self.apply_changes)
        btn.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(6, 8))
        row += 1

        ttk.Separator(self._body, orient="horizontal").grid(
            row=row, column=0, columnspan=3, sticky="ew", pady=4
        )
        row += 1
        ttk.Label(self._body, text="Wyniki odcinka", font=_FONT_SUBHEADER).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(2, 4)
        )
        row += 1

        vel_str, dp_seg_str, dp_cum_str, dtsat_str, alarm_text = self._edge_results_texts(
            zone, edge, zone_report, diagnostics
        )
        row = self._add_readonly_row(row, "Predkosc v:", vel_str, numeric=True, key="vel")
        row = self._add_readonly_row(row, "dp odcinka:", dp_seg_str, numeric=True, key="dp_seg")
        row = self._add_readonly_row(row, "dp calkowite:", dp_cum_str, numeric=True, key="dp_cum")
        row = self._add_readonly_row(row, "dTsat:", dtsat_str, numeric=True, key="dtsat")
        row = self._add_readonly_row(row, "Alarmy:", alarm_text, key="alarms")

    def _update_edge_in_place(
        self,
        zone: ProjectZoneSI,
        edge: ProjectEdgeSI,
        zone_report: object | None,
        diagnostics: tuple[DiagnosticCenterEntry, ...],
        quick_fix: QuickFixSuggestion | None,
    ) -> None:
        header_txt = f"Rura: {edge.edge_id} ({edge.source_node_id} -> {edge.target_node_id})"
        if self._header_label is not None and str(self._header_label.cget("text")) != header_txt:
            self._header_label.configure(text=header_txt)

        self._current_quick_fix = quick_fix
        if quick_fix is not None:
            if (
                self._qf_reason_label is not None
                and str(self._qf_reason_label.cget("text")) != quick_fix.reason_ascii_pl
            ):
                self._qf_reason_label.configure(text=quick_fix.reason_ascii_pl)
            if (
                self._qf_button is not None
                and str(self._qf_button.cget("text")) != quick_fix.button_text_ascii_pl
            ):
                self._qf_button.configure(text=quick_fix.button_text_ascii_pl)

        current_display = f"{edge.pipe.label} [{edge.pipe.pipe_id}]"
        if (
            self._pipe_combo_material_id != edge.pipe.material_id
            or current_display not in self._pipe_choice_map
        ):
            combo_labels, current_display = self._populate_pipe_choices(edge)
            combo = self._field_widgets.get("pipe")
            if isinstance(combo, ttk.Combobox):
                combo.configure(values=combo_labels)
        self._update_scalar_in_place("pipe", current_display)
        self._update_buffer_in_place("length_m", edge.length_m, DisplayQuantityKind.LENGTH)
        self._update_buffer_in_place(
            "elevation_change_m", edge.elevation_change_m, DisplayQuantityKind.LENGTH
        )
        self._update_scalar_in_place("zeta_extra", f"{edge.zeta_extra:.6g}")
        self._update_buffer_in_place(
            "ambient_heat_w", edge.ambient_heat_w, DisplayQuantityKind.POWER
        )

        vel_str, dp_seg_str, dp_cum_str, dtsat_str, alarm_text = self._edge_results_texts(
            zone, edge, zone_report, diagnostics
        )
        self._set_readonly_text("vel", vel_str)
        self._set_readonly_text("dp_seg", dp_seg_str)
        self._set_readonly_text("dp_cum", dp_cum_str)
        self._set_readonly_text("dtsat", dtsat_str)
        self._set_readonly_text("alarms", alarm_text)

    def _find_edge_row_view(self, zone_id: str, edge_id: str) -> EdgeTableRowView | None:
        view = self._session.build_zone_presentation_view(zone_id)
        for item in view.edge_rows:
            if item.edge_id == edge_id:
                return item
        return None

    def _build_multi_mode(self) -> None:
        sel = self._session.selection
        n_nodes = len(sel.selected_node_ids)
        n_edges = len(sel.selected_edge_ids)
        row = 0
        self._header_label = ttk.Label(
            self._body, text="Zaznaczenie wielokrotne", font=_FONT_HEADER
        )
        self._header_label.grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 6))
        row += 1
        row = self._add_readonly_row(
            row, "Zaznaczone wezly:", str(n_nodes), numeric=True, key="n_nodes"
        )
        row = self._add_readonly_row(
            row, "Zaznaczone rury:", str(n_edges), numeric=True, key="n_edges"
        )
        self._add_readonly_row(
            row, "Lacznie elementow:", str(n_nodes + n_edges), numeric=True, key="n_total"
        )

    def _update_multi_in_place(self) -> None:
        sel = self._session.selection
        n_nodes = len(sel.selected_node_ids)
        n_edges = len(sel.selected_edge_ids)
        self._set_readonly_text("n_nodes", str(n_nodes))
        self._set_readonly_text("n_edges", str(n_edges))
        self._set_readonly_text("n_total", str(n_nodes + n_edges))

    def on_preferences_changed(
        self, old_prefs: DisplayPreferencesSI, new_prefs: DisplayPreferencesSI
    ) -> None:
        self._prefs = new_prefs
        self._engineering_cards.on_preferences_changed(old_prefs, new_prefs)
        self._updating_vars = True
        try:
            for fname, buf in list(self._buffers.items()):
                if fname in self._null_fields:
                    seed = create_inspector_field(fname, 0.0, buf.kind, new_prefs)
                    refreshed = InspectorFieldBuffer(
                        field_name=buf.field_name,
                        kind=buf.kind,
                        original_si=buf.original_si,
                        display_text=buf.display_text,
                        unit_symbol=seed.unit_symbol,
                        is_edited=buf.is_edited,
                    )
                else:
                    refreshed = refresh_inspector_field_units(buf, old_prefs, new_prefs)
                self._buffers[fname] = refreshed
                var = self._string_vars.get(fname)
                if var is not None and var.get() != refreshed.display_text:
                    var.set(refreshed.display_text)
                unit_lbl = self._unit_labels.get(fname)
                if unit_lbl is not None and str(unit_lbl.cget("text")) != refreshed.unit_symbol:
                    unit_lbl.configure(text=refreshed.unit_symbol)
        finally:
            self._updating_vars = False
        self._last_project_prefs = new_prefs
        zone = _find_active_zone(self._session)
        if zone is None:
            return
        snap = self._session.calc_snapshot()
        zone_report = _find_zone_report(snap.report, zone.zone_id)
        if self._mode == "zone":
            self._set_readonly_text(
                "crit_summary", _build_critical_path_summary(zone, zone_report, new_prefs)
            )
        elif self._mode == "edge" and len(self._session.selection.selected_edge_ids) == 1:
            edge_id = self._session.selection.selected_edge_ids[0]
            try:
                edge = zone.get_edge(edge_id)
            except (KeyError, ValueError):
                return
            vel_s, dp_s, dp_c, dt_s, al_s = self._edge_results_texts(
                zone, edge, zone_report, snap.diagnostic_entries
            )
            self._set_readonly_text("vel", vel_s)
            self._set_readonly_text("dp_seg", dp_s)
            self._set_readonly_text("dp_cum", dp_c)
            self._set_readonly_text("dtsat", dt_s)
            self._set_readonly_text("alarms", al_s)

    def set_field_text(self, field_name: str, new_text: str) -> None:
        if field_name in self._engineering_cards.field_widgets:
            self._engineering_cards.set_field_value(field_name, new_text)
            return
        resolved = (
            "pipe" if field_name == "pipe_id" and "pipe" in self._scalar_texts else field_name
        )
        self._apply_text_to_state(resolved, new_text, sync_var=True)

    def _resolve_optional_buffer_si(self, field_name: str) -> float | None:
        buf = self._buffers[field_name]
        if field_name in self._null_fields:
            return None
        return resolve_inspector_field_si(buf, self._prefs)

    def apply_changes(self) -> bool:
        zone = _find_active_zone(self._session)
        if zone is None or self._mode == "multi":
            return False

        try:
            if self._mode == "zone":
                root_p = self._resolve_optional_buffer_si("root_pressure_pa")
                if root_p is not None and (not math.isfinite(root_p) or root_p <= 0.0):
                    raise ValueError("Cisnienie bazowe musi byc dodatnie.")
                max_dt = self._resolve_optional_buffer_si("zone_max_delta_t_sat_k")
                if max_dt is not None and (not math.isfinite(max_dt) or max_dt <= 0.0):
                    raise ValueError("Maks. dTsat musi byc dodatnie.")
                new_fluid = zone.fluid_name
                if "fluid_name" in self._scalar_edited:
                    raw_fluid = self._scalar_texts["fluid_name"].strip()
                    new_fluid = raw_fluid if raw_fluid else None
                new_calc = replace(
                    zone.calculation,
                    root_pressure_pa=root_p,
                    zone_max_delta_t_sat_k=max_dt,
                )
                new_zone_eng = self._engineering_cards.build_zone_params(
                    zone.engineering, self._prefs
                )
                self._session.apply_zone_edit(
                    zone.zone_id,
                    lambda z: replace(
                        z,
                        fluid_name=new_fluid,
                        calculation=new_calc,
                        engineering=new_zone_eng,
                    ),
                    f"Edycja parametrow strefy {zone.zone_id}",
                    immediate_calc=True,
                )
            elif self._mode == "node":
                node = zone.get_node(self._session.selection.selected_node_ids[0])
                elev = self._resolve_optional_buffer_si("elevation_m")
                if elev is not None and not math.isfinite(elev):
                    raise ValueError("Nieprawidlowa rzedna wezla.")
                new_label = (
                    self._scalar_texts["label"].strip()
                    if "label" in self._scalar_edited
                    else node.label
                )
                new_role = node.role
                if "role" in self._scalar_edited:
                    raw_role = self._scalar_texts["role"].strip()
                    if raw_role in _ROLE_BY_ASCII_PL:
                        new_role = _ROLE_BY_ASCII_PL[raw_role]
                    else:
                        new_role = NodeRole(raw_role.lower())
                new_node_eng = self._engineering_cards.build_node_params(
                    node.engineering, self._prefs
                )
                updated_node = replace(
                    node,
                    label=new_label,
                    role=new_role,
                    elevation_m=elev,
                    engineering=new_node_eng,
                )
                self._session.apply_zone_edit(
                    zone.zone_id,
                    lambda z: upsert_zone_node(z, updated_node),
                    f"Edycja wezla {node.node_id}",
                    immediate_calc=True,
                )
            elif self._mode == "edge":
                edge = zone.get_edge(self._session.selection.selected_edge_ids[0])
                length_si = resolve_inspector_field_si(self._buffers["length_m"], self._prefs)
                if not math.isfinite(length_si) or length_si <= 0.0:
                    raise ValueError("Dlugosc rury musi byc dodatnia.")
                elev_ch = self._resolve_optional_buffer_si("elevation_change_m")
                if elev_ch is not None and not math.isfinite(elev_ch):
                    raise ValueError("Nieprawidlowa zmiana rzednej.")
                heat_si = resolve_inspector_field_si(self._buffers["ambient_heat_w"], self._prefs)
                if not math.isfinite(heat_si):
                    raise ValueError("Nieprawidlowe cieplo otoczenia.")
                if "zeta_extra" in self._scalar_edited:
                    zeta_val = parse_localized_float(self._scalar_texts["zeta_extra"])
                    if not math.isfinite(zeta_val) or zeta_val < 0.0:
                        raise ValueError("Zeta dodatkowe musi byc nieujemne.")
                else:
                    zeta_val = edge.zeta_extra

                new_pipe = edge.pipe
                if "pipe" in self._scalar_edited:
                    raw_pipe = self._scalar_texts["pipe"].strip()
                    target_pipe_id = self._pipe_choice_map.get(raw_pipe, raw_pipe)
                    if target_pipe_id != edge.pipe.pipe_id:
                        new_pipe = self._catalog_repo.snapshot_pipe(target_pipe_id)

                new_edge_eng = self._engineering_cards.build_edge_params(
                    edge.engineering, self._prefs
                )
                updated_edge = replace(
                    edge,
                    pipe=new_pipe,
                    length_m=length_si,
                    elevation_change_m=elev_ch,
                    zeta_extra=zeta_val,
                    ambient_heat_w=heat_si,
                    engineering=new_edge_eng,
                )
                self._session.apply_zone_edit(
                    zone.zone_id,
                    lambda z: upsert_zone_edge(z, updated_edge),
                    f"Edycja rury {edge.edge_id}",
                    immediate_calc=True,
                )
            else:
                return False
        except EngineeringCardsError as exc:
            self._emit_status(f"Blad kart inzynierskich: {exc}")
            return False
        except (KeyError, ValueError) as exc:
            self._emit_status(f"Blad walidacji: {exc}")
            return False

        self.refresh()
        if self._on_project_mutated is not None:
            self._on_project_mutated()
        self._emit_status("Zapisano zmiany w inspektorze.")
        return True

    def apply_quick_fix(self) -> QuickFixSuggestion | None:
        zone = _find_active_zone(self._session)
        suggestion = self._current_quick_fix
        if zone is None or suggestion is None:
            return None
        self._session.apply_zone_edit(
            zone.zone_id,
            lambda z: apply_pipe_to_edge(z, suggestion.edge_id, suggestion.suggested_pipe),
            f"Quick-Fix rury {suggestion.edge_id} -> {suggestion.suggested_pipe.pipe_id}",
            immediate_calc=True,
        )
        self.refresh()
        if self._on_project_mutated is not None:
            self._on_project_mutated()
        self._emit_status(f"Zastosowano Quick-Fix dla rury {suggestion.edge_id}.")
        return suggestion

    def focus_field(self, field_name: str) -> bool:
        if field_name in self._engineering_cards.field_widgets:
            widget = self._engineering_cards.field_widgets[field_name]
            widget.focus_set()
            if isinstance(widget, ttk.Entry):
                widget.selection_range(0, tk.END)
            return True
        resolved = (
            "pipe" if field_name == "pipe_id" and "pipe" in self._field_widgets else field_name
        )
        widget = self._field_widgets.get(resolved)
        if widget is None:
            return False
        widget.focus_set()
        if isinstance(widget, ttk.Entry):
            widget.selection_range(0, tk.END)
        return True


class SchematicBottomTablesPanel(ttk.Frame):
    """Bottom 3-tab read-only sortable Treeview panel synchronized with session selection."""

    def __init__(
        self,
        master: tk.Misc,
        session: ProjectSessionController,
        *,
        on_selection_changed: Callable[[SessionSelectionState], None] | None = None,
        on_center_target: Callable[[str, str | None], None] | None = None,
        on_diagnostic_navigated: Callable[[DiagnosticNavigationTarget], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._session = session
        self._on_selection_changed = on_selection_changed
        self._on_center_target = on_center_target
        self._on_diagnostic_navigated = on_diagnostic_navigated

        self._diagnostic_entries: tuple[DiagnosticCenterEntry, ...] = ()
        self._sort_state: dict[tuple[int, str], bool] = {}
        self._synced_selection: dict[int, tuple[str, ...]] = {}

        self._configure_styles()
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        self._notebook = ttk.Notebook(self)
        self._notebook.grid(row=0, column=0, sticky="nsew")

        self._nodes_tree = self._create_tab_tree(
            "Tabela wezlow",
            (
                ("node_id", "ID", "w", 75),
                ("label", "Nazwa", "w", 120),
                ("role", "Rola", "w", 95),
                ("elevation", "Rzedna", "e", 90),
                ("pressure", "Cisnienie", "e", 105),
                ("temperature", "Temperatura", "e", 105),
                ("mass_flow", "Przeplyw", "e", 110),
                ("status", "Stan", "center", 95),
            ),
        )
        self._edges_tree = self._create_tab_tree(
            "Tabela rur",
            (
                ("edge_id", "ID", "w", 75),
                ("source_node_id", "Od", "w", 70),
                ("target_node_id", "Do", "w", 70),
                ("pipe_label", "Rura", "w", 130),
                ("inner_diameter", "d wew", "e", 85),
                ("length", "Dlugosc", "e", 85),
                ("mass_flow", "Przeplyw", "e", 105),
                ("velocity", "Predkosc v", "e", 95),
                ("delta_p_tot", "dp odcinka", "e", 100),
                ("delta_t_sat", "dTsat", "e", 85),
                ("status", "Stan", "center", 95),
            ),
        )
        self._diagnostics_tree = self._create_tab_tree(
            "Centrum Diagnostyki",
            (
                ("status", "Stan", "center", 85),
                ("zone_name", "Strefa", "w", 115),
                ("target", "Obiekt", "w", 110),
                ("field_name", "Pole", "w", 110),
                ("code", "Kod", "w", 130),
                ("message", "Komunikat", "w", 320),
            ),
        )

        self._bind_tree_events()
        self.refresh()

    @property
    def notebook(self) -> ttk.Notebook:
        return self._notebook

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
    def diagnostic_entries(self) -> tuple[DiagnosticCenterEntry, ...]:
        return self._diagnostic_entries

    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        style.configure("CoolNetV2.Treeview", font=_FONT_NUMERIC, rowheight=22)
        style.configure("CoolNetV2.Treeview.Heading", font=_FONT_SUBHEADER)

    def _create_tab_tree(
        self,
        tab_title: str,
        columns_spec: tuple[tuple[str, str, str, int], ...],
    ) -> ttk.Treeview:
        tab_frame = ttk.Frame(self._notebook)
        tab_frame.columnconfigure(0, weight=1)
        tab_frame.rowconfigure(0, weight=1)
        self._notebook.add(tab_frame, text=tab_title)

        col_ids = [c[0] for c in columns_spec]
        tree = ttk.Treeview(
            tab_frame,
            columns=col_ids,
            show="headings",
            selectmode="browse",
            style="CoolNetV2.Treeview",
        )
        vsb = ttk.Scrollbar(tab_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")

        for col_id, heading, anchor, width in columns_spec:
            tree.heading(
                col_id,
                text=heading,
                command=lambda c=col_id, t=tree: self.sort_tree_by_column(t, c),
            )
            tree.column(
                col_id,
                anchor=anchor,  # type: ignore[arg-type]
                width=width,
                stretch=(col_id in ("label", "pipe_label", "message")),
            )

        for tag_name, fg_hex, bg_hex in _LEVEL_TAG_MAP.values():
            tree.tag_configure(tag_name, foreground=fg_hex, background=bg_hex)

        self._synced_selection[id(tree)] = ()
        return tree

    def _bind_tree_events(self) -> None:
        self._nodes_tree.bind("<<TreeviewSelect>>", self._on_node_tree_select)
        self._nodes_tree.bind("<Double-1>", self._on_node_tree_double_click)
        self._edges_tree.bind("<<TreeviewSelect>>", self._on_edge_tree_select)
        self._edges_tree.bind("<Double-1>", self._on_edge_tree_double_click)
        self._diagnostics_tree.bind("<<TreeviewSelect>>", self._on_diag_tree_select)
        self._diagnostics_tree.bind("<Double-1>", self._on_diag_tree_double_click)

    def _set_tree_selection_silently(self, tree: ttk.Treeview, iids: tuple[str, ...]) -> None:
        valid = tuple(iid for iid in iids if tree.exists(iid))
        self._synced_selection[id(tree)] = valid
        if tuple(tree.selection()) != valid:
            tree.selection_set(valid)

    @staticmethod
    def _sync_tree_rows(
        tree: ttk.Treeview, rows_spec: list[tuple[str, tuple[str, ...], str]]
    ) -> None:
        expected_iids = tuple(iid for iid, _, _ in rows_spec)
        if tuple(tree.get_children("")) == expected_iids:
            for iid, vals, tag_name in rows_spec:
                tree.item(iid, values=vals, tags=(tag_name,))
        else:
            tree.delete(*tree.get_children(""))
            for iid, vals, tag_name in rows_spec:
                tree.insert("", "end", iid=iid, values=vals, tags=(tag_name,))

    def refresh(self) -> None:
        zone = _find_active_zone(self._session)
        snap = self._session.calc_snapshot()
        self._diagnostic_entries = snap.diagnostic_entries

        node_rows_spec: list[tuple[str, tuple[str, ...], str]] = []
        edge_rows_spec: list[tuple[str, tuple[str, ...], str]] = []
        if zone is not None:
            view = self._session.build_zone_presentation_view(zone.zone_id)
            for nrow in view.node_rows:
                node_rows_spec.append((
                    nrow.node_id,
                    (
                        nrow.node_id,
                        nrow.label,
                        _role_str_to_ascii_pl(nrow.role),
                        nrow.elevation_display,
                        nrow.pressure_display,
                        nrow.temperature_display,
                        nrow.mass_flow_display,
                        visual_level_to_ascii_pl(nrow.visual_level),
                    ),
                    _LEVEL_TAG_MAP[nrow.visual_level][0],
                ))
            for erow in view.edge_rows:
                edge_rows_spec.append((
                    erow.edge_id,
                    (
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
                        visual_level_to_ascii_pl(erow.visual_level),
                    ),
                    _LEVEL_TAG_MAP[erow.visual_level][0],
                ))

        diag_rows_spec: list[tuple[str, tuple[str, ...], str]] = []
        for idx, entry in enumerate(self._diagnostic_entries):
            lvl = (
                VisualDiagnosticLevel.CRITICAL_ALARM
                if entry.severity == ValidationSeverity.ERROR
                else VisualDiagnosticLevel.WARNING
            )
            diag_rows_spec.append((
                f"diag_{idx}",
                (
                    _severity_to_ascii_pl(entry.severity),
                    entry.zone_name,
                    _target_to_ascii_pl(entry.target_kind, entry.target_id),
                    entry.field_name or "-",
                    entry.code,
                    entry.message,
                ),
                _LEVEL_TAG_MAP[lvl][0],
            ))

        self._sync_tree_rows(self._nodes_tree, node_rows_spec)
        self._sync_tree_rows(self._edges_tree, edge_rows_spec)
        self._sync_tree_rows(self._diagnostics_tree, diag_rows_spec)

        sel = self._session.selection
        node_sel = (sel.selected_node_ids[0],) if len(sel.selected_node_ids) == 1 else ()
        edge_sel = (sel.selected_edge_ids[0],) if len(sel.selected_edge_ids) == 1 else ()
        self._set_tree_selection_silently(self._nodes_tree, node_sel)
        self._set_tree_selection_silently(self._edges_tree, edge_sel)
        self._set_tree_selection_silently(self._diagnostics_tree, ())

    def sort_tree_by_column(
        self,
        tree: ttk.Treeview,
        column: str,
        *,
        descending: bool | None = None,
    ) -> bool:
        if tree not in (self._nodes_tree, self._edges_tree, self._diagnostics_tree):
            raise SchematicPanelsV2Error("Treeview does not belong to SchematicBottomTablesPanel.")
        columns = tuple(tree["columns"])
        if column not in columns:
            return False

        key_id = (id(tree), column)
        actual_desc = (not self._sort_state.get(key_id, True)) if descending is None else descending
        self._sort_state[key_id] = actual_desc

        items = list(tree.get_children(""))
        items.sort(key=lambda iid: _cell_sort_key(str(tree.set(iid, column))), reverse=actual_desc)
        for pos, iid in enumerate(items):
            tree.move(iid, "", pos)
        return True

    def navigate_to_diagnostic_index(self, index: int) -> DiagnosticNavigationTarget:
        if isinstance(index, bool) or not isinstance(index, int):
            raise SchematicPanelsV2Error("Diagnostic index must be an integer.")
        if index < 0 or index >= len(self._diagnostic_entries):
            raise SchematicPanelsV2Error(f"Diagnostic index out of range: {index}")

        entry = self._diagnostic_entries[index]
        prev_zone_id = self._session.active_zone_id
        nav_target = self._session.navigate_to_diagnostic(entry)
        if self._session.active_zone_id != prev_zone_id:
            self.refresh()

        sel = nav_target.selection
        node_sel = (sel.selected_node_ids[0],) if len(sel.selected_node_ids) == 1 else ()
        edge_sel = (sel.selected_edge_ids[0],) if len(sel.selected_edge_ids) == 1 else ()
        self._set_tree_selection_silently(self._nodes_tree, node_sel)
        self._set_tree_selection_silently(self._edges_tree, edge_sel)
        self._set_tree_selection_silently(self._diagnostics_tree, (f"diag_{index}",))

        if self._on_selection_changed is not None:
            self._on_selection_changed(nav_target.selection)
        if self._on_center_target is not None:
            self._on_center_target(nav_target.target_kind.value, nav_target.target_id)
        if self._on_diagnostic_navigated is not None:
            self._on_diagnostic_navigated(nav_target)
        return nav_target

    def _on_node_tree_select(self, _event: tk.Event[ttk.Treeview]) -> None:
        current = tuple(self._nodes_tree.selection())
        if not current or current == self._synced_selection.get(id(self._nodes_tree)):
            return
        self._synced_selection[id(self._nodes_tree)] = current
        self._set_tree_selection_silently(self._edges_tree, ())
        new_sel = self._session.set_selection(node_ids=(current[0],), edge_ids=())
        if self._on_selection_changed is not None:
            self._on_selection_changed(new_sel)

    def _on_node_tree_double_click(self, event: tk.Event[ttk.Treeview]) -> None:
        row_iid = self._nodes_tree.identify_row(event.y)
        if not row_iid:
            sel = self._nodes_tree.selection()
            row_iid = sel[0] if sel else ""
        if not row_iid:
            return
        self._synced_selection[id(self._nodes_tree)] = (row_iid,)
        new_sel = self._session.set_selection(node_ids=(row_iid,), edge_ids=())
        if self._on_selection_changed is not None:
            self._on_selection_changed(new_sel)
        if self._on_center_target is not None:
            self._on_center_target("node", row_iid)

    def _on_edge_tree_select(self, _event: tk.Event[ttk.Treeview]) -> None:
        current = tuple(self._edges_tree.selection())
        if not current or current == self._synced_selection.get(id(self._edges_tree)):
            return
        self._synced_selection[id(self._edges_tree)] = current
        self._set_tree_selection_silently(self._nodes_tree, ())
        new_sel = self._session.set_selection(node_ids=(), edge_ids=(current[0],))
        if self._on_selection_changed is not None:
            self._on_selection_changed(new_sel)

    def _on_edge_tree_double_click(self, event: tk.Event[ttk.Treeview]) -> None:
        row_iid = self._edges_tree.identify_row(event.y)
        if not row_iid:
            sel = self._edges_tree.selection()
            row_iid = sel[0] if sel else ""
        if not row_iid:
            return
        self._synced_selection[id(self._edges_tree)] = (row_iid,)
        new_sel = self._session.set_selection(node_ids=(), edge_ids=(row_iid,))
        if self._on_selection_changed is not None:
            self._on_selection_changed(new_sel)
        if self._on_center_target is not None:
            self._on_center_target("edge", row_iid)

    def _on_diag_tree_select(self, _event: tk.Event[ttk.Treeview]) -> None:
        current = tuple(self._diagnostics_tree.selection())
        if not current or current == self._synced_selection.get(id(self._diagnostics_tree)):
            return
        iid = current[0]
        if iid.startswith("diag_"):
            self.navigate_to_diagnostic_index(int(iid.removeprefix("diag_")))

    def _on_diag_tree_double_click(self, event: tk.Event[ttk.Treeview]) -> None:
        row_iid = self._diagnostics_tree.identify_row(event.y)
        if not row_iid:
            sel = self._diagnostics_tree.selection()
            row_iid = sel[0] if sel else ""
        if row_iid.startswith("diag_"):
            self.navigate_to_diagnostic_index(int(row_iid.removeprefix("diag_")))