from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable
from dataclasses import replace
from enum import StrEnum
from tkinter import ttk
from typing import Any

from coolnet.core.thermal_insulation import InsulationMaterialPresetSI, get_insulation_presets_si
from coolnet.project.element_params import (
    CompressorDischargeMode,
    CompressorParamsSI,
    CondenserParamsSI,
    EdgeEngineeringParamsSI,
    EdgeHeatGainMode,
    ElementParamsError,
    EvaporatorCapacityMode,
    EvaporatorParamsSI,
    JunctionFittingKind,
    JunctionParamsSI,
    NodeDeviceKind,
    NodeEngineeringParamsSI,
    RiserConfigurationMode,
    ValveFunctionKind,
    ValveNodeLossMode,
    ValveNodeParamsSI,
    ZoneEngineeringParamsSI,
    default_node_params_for_kind,
    validate_edge_engineering_params_si,
    validate_node_engineering_params_si,
    validate_zone_engineering_params_si,
)
from coolnet.project.models import DisplayPreferencesSI
from coolnet.ui.unit_presenter import (
    DisplayQuantityKind,
    InspectorFieldBuffer,
    UnitPresenterError,
    create_inspector_field,
    edit_inspector_field_text,
    format_number_for_input,
    parse_localized_float,
    refresh_inspector_field_units,
    resolve_inspector_field_si,
)

_FONT_LABEL = ("Segoe UI", 9)
_FONT_SUBHEADER = ("Segoe UI", 9, "bold")
_FONT_NUMERIC = ("Consolas", 9)

_DEVICE_KIND_LABELS: tuple[tuple[NodeDeviceKind, str], ...] = (
    (NodeDeviceKind.NONE, "Brak urzadzenia [none]"),
    (NodeDeviceKind.EVAPORATOR, "Parownik [evaporator]"),
    (NodeDeviceKind.COMPRESSOR, "Sprezarka [compressor]"),
    (NodeDeviceKind.CONDENSER, "Skraplacz / Gas cooler [condenser]"),
    (NodeDeviceKind.JUNCTION, "Trojnik / Redukcja [junction]"),
    (NodeDeviceKind.VALVE, "Zawor / Armatura [valve]"),
)

_EVAP_CAPACITY_LABELS: tuple[tuple[EvaporatorCapacityMode, str], ...] = (
    (EvaporatorCapacityMode.COOLING_POWER, "Moc chlodnicza [cooling_power]"),
    (EvaporatorCapacityMode.DIRECT_MASS_FLOW, "Strumien masy [direct_mass_flow]"),
    (EvaporatorCapacityMode.SECONDARY_VOLUME_FLOW, "Strumien objetosci [secondary_volume_flow]"),
)

_COMP_DISCHARGE_LABELS: tuple[tuple[CompressorDischargeMode, str], ...] = (
    (
        CompressorDischargeMode.ISENTROPIC_EFFICIENCY,
        "Sprawnosc izentropowa [isentropic_efficiency]",
    ),
    (CompressorDischargeMode.DIRECT_TEMP, "Temperatura tloczenia [direct_temp]"),
)

_JUNCTION_KIND_LABELS: tuple[tuple[JunctionFittingKind, str], ...] = (
    (JunctionFittingKind.TEE_STRAIGHT, "Trojnik prosty [tee_straight]"),
    (JunctionFittingKind.TEE_REDUCING, "Trojnik redukcyjny [tee_reducing]"),
    (JunctionFittingKind.MANIFOLD, "Kolektor [manifold]"),
    (JunctionFittingKind.INLINE_REDUCER, "Redukcja liniowa [inline_reducer]"),
)

_VALVE_FUNC_LABELS: tuple[tuple[ValveFunctionKind, str], ...] = (
    (ValveFunctionKind.SHUTOFF, "Odcinajacy [shutoff]"),
    (ValveFunctionKind.CHECK, "Zwrotny [check]"),
    (ValveFunctionKind.SOLENOID, "Elektrozawor [solenoid]"),
    (ValveFunctionKind.FILTER_DRIER, "Filtr-osuszacz [filter_drier]"),
    (ValveFunctionKind.SIGHT_GLASS, "Wziernik [sight_glass]"),
    (ValveFunctionKind.REGULATING, "Regulacyjny [regulating]"),
    (ValveFunctionKind.EXPANSION, "Rozprezny [expansion]"),
)

_VALVE_LOSS_LABELS: tuple[tuple[ValveNodeLossMode, str], ...] = (
    (ValveNodeLossMode.KV, "Wspolczynnik Kv [kv]"),
    (ValveNodeLossMode.ZETA, "Wspolczynnik oporu Zeta [zeta]"),
    (ValveNodeLossMode.LEQ_OVER_D, "Dlugosc rownowazna Leq/D [leq_over_d]"),
)

_RISER_MODE_LABELS: tuple[tuple[RiserConfigurationMode, str], ...] = (
    (RiserConfigurationMode.SINGLE, "Pion pojedynczy [single]"),
    (RiserConfigurationMode.DOUBLE_RISER, "Podwojny pion ssawny [double_riser]"),
)

_HEAT_GAIN_LABELS: tuple[tuple[EdgeHeatGainMode, str], ...] = (
    (EdgeHeatGainMode.MANUAL_WATTS, "Reczny zysk ciepla [manual_watts]"),
    (EdgeHeatGainMode.INSULATION_CALC, "Obliczenia z izolacji [insulation_calc]"),
)


class EngineeringCardsError(ValueError):
    pass


# FIX: Render degree symbol as ASCII 'deg' on Tk labels while keeping canonical buffer unit_symbol.
def _unit_to_ascii(symbol: str) -> str:
    return symbol.replace("\u00b0", "deg")


def _build_enum_maps(
    pairs: tuple[tuple[Any, str], ...],
) -> tuple[list[str], dict[Any, str], dict[str, Any]]:
    labels: list[str] = []
    enum_to_label: dict[Any, str] = {}
    lookup: dict[str, Any] = {}
    for member, label in pairs:
        labels.append(label)
        enum_to_label[member] = label
        lookup[label] = member
        lookup[label.lower()] = member
        lookup[member.value] = member
        lookup[member.value.lower()] = member
        lookup[member.name] = member
        lookup[member.name.lower()] = member
    return labels, enum_to_label, lookup


def _parse_bool_input(value: str | bool, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in ("1", "true", "tak", "yes", "on"):
            return True
        if norm in ("0", "false", "nie", "no", "off"):
            return False
    raise EngineeringCardsError(
        f"Nieprawidlowa wartosc logiczna dla pola {field_name!r}: {value!r}."
    )


class EngineeringCardsSection(ttk.Frame):
    def __init__(
        self,
        master: tk.Misc,
        *,
        on_structure_changed: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._on_structure_changed = on_structure_changed
        self._prefs: DisplayPreferencesSI = DisplayPreferencesSI()
        self._layout_key: tuple[str, str] = ("", "")

        self._buffers: dict[str, InspectorFieldBuffer] = {}
        self._optional_fields: set[str] = set()
        self._null_fields: set[str] = set()

        self._scalar_originals: dict[str, float] = {}
        self._scalar_texts: dict[str, str] = {}
        self._scalar_edited: set[str] = set()

        self._enum_specs: dict[str, tuple[type[StrEnum], dict[Any, str], dict[str, Any]]] = {}
        self._enum_values: dict[str, StrEnum] = {}
        self._enum_edited: set[str] = set()

        self._bool_values: dict[str, bool] = {}
        self._bool_edited: set[str] = set()

        self._preset_id_to_label: dict[str, str] = {}
        self._preset_lookup: dict[str, str] = {}
        self._preset_by_id: dict[str, InsulationMaterialPresetSI] = {}
        self._preset_id_current: str = "elastomeric_foam"
        self._preset_edited: bool = False

        self._string_vars: dict[str, tk.StringVar] = {}
        self._bool_vars: dict[str, tk.BooleanVar] = {}
        self._unit_labels: dict[str, ttk.Label] = {}
        self._field_widgets: dict[str, tk.Widget] = {}
        self._updating_vars: bool = False

        self._cached_node_slots: dict[NodeDeviceKind, Any] = {}

        self.columnconfigure(1, weight=1)

    @property
    def layout_key(self) -> tuple[str, str]:
        return self._layout_key

    @property
    def quantity_buffers(self) -> dict[str, InspectorFieldBuffer]:
        return dict(self._buffers)

    @property
    def field_widgets(self) -> dict[str, tk.Widget]:
        return dict(self._field_widgets)

    def _clear_widgets(self) -> None:
        self._updating_vars = True
        try:
            # FIX: Remove Tk variable write traces before destroying widgets to avoid Tcl leaks.
            for svar in self._string_vars.values():
                for mode, cb_name in svar.trace_info():
                    try:
                        svar.trace_remove(mode, cb_name)
                    except tk.TclError:
                        pass
            for bvar in self._bool_vars.values():
                for mode, cb_name in bvar.trace_info():
                    try:
                        bvar.trace_remove(mode, cb_name)
                    except tk.TclError:
                        pass
            for child in list(self.winfo_children()):
                child.destroy()
            self._buffers.clear()
            self._optional_fields.clear()
            self._null_fields.clear()
            self._scalar_originals.clear()
            self._scalar_texts.clear()
            self._scalar_edited.clear()
            self._enum_specs.clear()
            self._enum_values.clear()
            self._enum_edited.clear()
            self._bool_values.clear()
            self._bool_edited.clear()
            self._preset_id_to_label.clear()
            self._preset_lookup.clear()
            self._preset_by_id.clear()
            self._preset_edited = False
            self._string_vars.clear()
            self._bool_vars.clear()
            self._unit_labels.clear()
            self._field_widgets.clear()
        finally:
            self._updating_vars = False

    def destroy(self) -> None:
        try:
            self._clear_widgets()
        except tk.TclError:
            pass
        try:
            super().destroy()
        except tk.TclError:
            pass

    def _add_section_header(self, row: int, title: str) -> int:
        sep = ttk.Separator(self, orient="horizontal")
        sep.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(6, 4))
        lbl = ttk.Label(self, text=title, font=_FONT_SUBHEADER)
        lbl.grid(row=row + 1, column=0, columnspan=3, sticky="w", pady=(0, 4))
        return row + 2

    def _add_quantity_row(
        self,
        row: int,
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

        lbl = ttk.Label(self, text=label_text, font=_FONT_LABEL)
        lbl.grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)

        self._updating_vars = True
        try:
            var = tk.StringVar(master=self, value=buf.display_text)
        finally:
            self._updating_vars = False
        var.trace_add("write", lambda *_a, fn=field_name: self._on_string_var_written(fn))
        self._string_vars[field_name] = var

        entry = ttk.Entry(self, textvariable=var, font=_FONT_NUMERIC, justify="right")
        entry.grid(row=row, column=1, sticky="ew", pady=2)
        self._field_widgets[field_name] = entry

        unit_txt = _unit_to_ascii(buf.unit_symbol)
        unit_lbl = ttk.Label(self, text=unit_txt, font=_FONT_LABEL, width=7)
        unit_lbl.grid(row=row, column=2, sticky="w", padx=(4, 0), pady=2)
        self._unit_labels[field_name] = unit_lbl
        return row + 1

    def _add_scalar_float_row(
        self,
        row: int,
        field_name: str,
        label_text: str,
        value: float,
        unit_text: str = "-",
    ) -> int:
        exact = float(value)
        disp = format_number_for_input(exact)
        self._scalar_originals[field_name] = exact
        self._scalar_texts[field_name] = disp

        lbl = ttk.Label(self, text=label_text, font=_FONT_LABEL)
        lbl.grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)

        self._updating_vars = True
        try:
            var = tk.StringVar(master=self, value=disp)
        finally:
            self._updating_vars = False
        var.trace_add("write", lambda *_a, fn=field_name: self._on_string_var_written(fn))
        self._string_vars[field_name] = var

        entry = ttk.Entry(self, textvariable=var, font=_FONT_NUMERIC, justify="right")
        entry.grid(row=row, column=1, sticky="ew", pady=2)
        self._field_widgets[field_name] = entry

        unit_lbl = ttk.Label(self, text=unit_text, font=_FONT_LABEL, width=7)
        unit_lbl.grid(row=row, column=2, sticky="w", padx=(4, 0), pady=2)
        self._unit_labels[field_name] = unit_lbl
        return row + 1

    def _add_enum_row(
        self,
        row: int,
        field_name: str,
        label_text: str,
        enum_cls: type[StrEnum],
        pairs: tuple[tuple[Any, str], ...],
        current: StrEnum,
    ) -> int:
        labels, enum_to_label, lookup = _build_enum_maps(pairs)
        self._enum_specs[field_name] = (enum_cls, enum_to_label, lookup)
        self._enum_values[field_name] = current
        disp = enum_to_label[current]

        lbl = ttk.Label(self, text=label_text, font=_FONT_LABEL)
        lbl.grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)

        self._updating_vars = True
        try:
            var = tk.StringVar(master=self, value=disp)
        finally:
            self._updating_vars = False
        var.trace_add("write", lambda *_a, fn=field_name: self._on_string_var_written(fn))
        self._string_vars[field_name] = var

        combo = ttk.Combobox(
            self,
            textvariable=var,
            values=labels,
            state="readonly",
            font=_FONT_LABEL,
        )
        combo.grid(row=row, column=1, columnspan=2, sticky="ew", pady=2)
        self._field_widgets[field_name] = combo
        return row + 1

    def _add_bool_row(
        self,
        row: int,
        field_name: str,
        label_text: str,
        current: bool,
    ) -> int:
        val = bool(current)
        self._bool_values[field_name] = val

        lbl = ttk.Label(self, text=label_text, font=_FONT_LABEL)
        lbl.grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)

        self._updating_vars = True
        try:
            var = tk.BooleanVar(master=self, value=val)
        finally:
            self._updating_vars = False
        var.trace_add("write", lambda *_a, fn=field_name: self._on_bool_var_written(fn))
        self._bool_vars[field_name] = var

        chk = ttk.Checkbutton(self, text="Aktywne", variable=var)
        chk.grid(row=row, column=1, columnspan=2, sticky="w", pady=2)
        self._field_widgets[field_name] = chk
        return row + 1

    def _populate_preset_choices(self, current_preset_id: str) -> tuple[list[str], str]:
        presets = get_insulation_presets_si()
        self._preset_id_to_label.clear()
        self._preset_lookup.clear()
        self._preset_by_id.clear()
        combo_labels: list[str] = []
        for preset in presets:
            disp = f"{preset.name_ascii_pl} [{preset.preset_id}]"
            combo_labels.append(disp)
            self._preset_id_to_label[preset.preset_id] = disp
            self._preset_lookup[disp] = preset.preset_id
            self._preset_lookup[disp.lower()] = preset.preset_id
            self._preset_lookup[preset.preset_id] = preset.preset_id
            self._preset_lookup[preset.preset_id.lower()] = preset.preset_id
            self._preset_lookup[preset.name_ascii_pl] = preset.preset_id
            self._preset_lookup[preset.name_ascii_pl.lower()] = preset.preset_id
            self._preset_by_id[preset.preset_id] = preset
        cid = current_preset_id.strip() if current_preset_id.strip() else "elastomeric_foam"
        if cid not in self._preset_id_to_label:
            custom_disp = f"Wlasny / Domyslny [{cid}]"
            combo_labels.insert(0, custom_disp)
            self._preset_id_to_label[cid] = custom_disp
            self._preset_lookup[custom_disp] = cid
            self._preset_lookup[custom_disp.lower()] = cid
            self._preset_lookup[cid] = cid
            self._preset_lookup[cid.lower()] = cid
        return combo_labels, self._preset_id_to_label[cid]

    def _add_preset_row(self, row: int, current_preset_id: str) -> int:
        combo_labels, current_disp = self._populate_preset_choices(current_preset_id)
        self._preset_id_current = self._preset_lookup[current_disp]
        self._preset_edited = False

        lbl = ttk.Label(self, text="Material izolacji:", font=_FONT_LABEL)
        lbl.grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)

        self._updating_vars = True
        try:
            var = tk.StringVar(master=self, value=current_disp)
        finally:
            self._updating_vars = False
        var.trace_add(
            "write",
            lambda *_a: self._on_string_var_written("insulation_preset_id"),
        )
        self._string_vars["insulation_preset_id"] = var

        combo = ttk.Combobox(
            self,
            textvariable=var,
            values=combo_labels,
            state="readonly",
            font=_FONT_LABEL,
        )
        combo.grid(row=row, column=1, columnspan=2, sticky="ew", pady=2)
        self._field_widgets["insulation_preset_id"] = combo
        return row + 1

    def _on_string_var_written(self, field_name: str) -> None:
        if self._updating_vars:
            return
        var = self._string_vars.get(field_name)
        if var is None:
            return
        self._apply_value_internal(field_name, var.get(), sync_var=False)

    def _on_bool_var_written(self, field_name: str) -> None:
        if self._updating_vars:
            return
        var = self._bool_vars.get(field_name)
        if var is None:
            return
        self._apply_value_internal(field_name, bool(var.get()), sync_var=False)

    def _switch_node_device_kind(self, new_kind: NodeDeviceKind) -> None:
        slot = self._cached_node_slots.get(new_kind)
        if slot is not None:
            if new_kind == NodeDeviceKind.EVAPORATOR:
                target = NodeEngineeringParamsSI(device_kind=new_kind, evaporator=slot)
            elif new_kind == NodeDeviceKind.COMPRESSOR:
                target = NodeEngineeringParamsSI(device_kind=new_kind, compressor=slot)
            elif new_kind == NodeDeviceKind.CONDENSER:
                target = NodeEngineeringParamsSI(device_kind=new_kind, condenser=slot)
            elif new_kind == NodeDeviceKind.JUNCTION:
                target = NodeEngineeringParamsSI(device_kind=new_kind, junction=slot)
            elif new_kind == NodeDeviceKind.VALVE:
                target = NodeEngineeringParamsSI(device_kind=new_kind, valve=slot)
            else:
                target = default_node_params_for_kind(NodeDeviceKind.NONE)
        else:
            target = default_node_params_for_kind(new_kind)
        self._rebuild_node(target)
        self._enum_edited.add("device_kind")
        if self._on_structure_changed is not None:
            self._on_structure_changed()

    def _apply_value_internal(
        self,
        field_name: str,
        value: str | bool,
        *,
        sync_var: bool,
    ) -> None:
        if field_name in self._bool_values:
            parsed_bool = _parse_bool_input(value, field_name)
            self._bool_values[field_name] = parsed_bool
            self._bool_edited.add(field_name)
            if sync_var and field_name in self._bool_vars:
                self._updating_vars = True
                try:
                    self._bool_vars[field_name].set(parsed_bool)
                finally:
                    self._updating_vars = False
            return

        if isinstance(value, bool) or not isinstance(value, str):
            raise EngineeringCardsError(
                f"Pole {field_name!r} wymaga wartosci tekstowej str, otrzymano "
                f"{type(value).__name__}."
            )

        if field_name in self._buffers:
            buf = self._buffers[field_name]
            stripped = value.strip()
            if field_name in self._optional_fields and stripped in ("", "-"):
                updated = InspectorFieldBuffer(
                    field_name=buf.field_name,
                    kind=buf.kind,
                    original_si=buf.original_si,
                    display_text=value,
                    unit_symbol=buf.unit_symbol,
                    is_edited=True,
                )
                self._null_fields.add(field_name)
            else:
                updated = edit_inspector_field_text(buf, value)
                self._null_fields.discard(field_name)
            self._buffers[field_name] = updated
            if sync_var and field_name in self._string_vars:
                self._updating_vars = True
                try:
                    self._string_vars[field_name].set(value)
                finally:
                    self._updating_vars = False
            return

        if field_name in self._scalar_texts:
            self._scalar_texts[field_name] = value
            self._scalar_edited.add(field_name)
            if sync_var and field_name in self._string_vars:
                self._updating_vars = True
                try:
                    self._string_vars[field_name].set(value)
                finally:
                    self._updating_vars = False
            return

        if field_name in self._enum_specs:
            _enum_cls, enum_to_label, lookup = self._enum_specs[field_name]
            key = value.strip()
            resolved = lookup.get(key, lookup.get(key.lower()))
            if resolved is None:
                raise EngineeringCardsError(
                    f"Nieprawidlowa opcja dla pola {field_name!r}: {value!r}."
                )
            if field_name == "device_kind" and resolved != self._enum_values["device_kind"]:
                self._switch_node_device_kind(resolved)
                return
            self._enum_values[field_name] = resolved
            self._enum_edited.add(field_name)
            if sync_var and field_name in self._string_vars:
                self._updating_vars = True
                try:
                    self._string_vars[field_name].set(enum_to_label[resolved])
                finally:
                    self._updating_vars = False
            return

        if field_name == "insulation_preset_id" and "insulation_preset_id" in self._string_vars:
            raw_key = value.strip()
            if not raw_key:
                raise EngineeringCardsError("Identyfikator materialu izolacji nie moze byc pusty.")
            resolved_id = self._preset_lookup.get(
                raw_key,
                self._preset_lookup.get(raw_key.lower(), raw_key),
            )
            if resolved_id not in self._preset_id_to_label:
                combo_labels, disp = self._populate_preset_choices(resolved_id)
                combo = self._field_widgets.get("insulation_preset_id")
                if isinstance(combo, ttk.Combobox):
                    combo.configure(values=combo_labels)
            else:
                disp = self._preset_id_to_label[resolved_id]
            prev_id = self._preset_id_current
            self._preset_id_current = resolved_id
            self._preset_edited = True
            if sync_var:
                self._updating_vars = True
                try:
                    self._string_vars["insulation_preset_id"].set(disp)
                finally:
                    self._updating_vars = False
            if (
                resolved_id != prev_id
                and resolved_id in self._preset_by_id
                and "insulation_conductivity_w_m_k" not in self._scalar_edited
                and "insulation_conductivity_w_m_k" in self._scalar_texts
            ):
                lam = self._preset_by_id[resolved_id].thermal_conductivity_w_m_k
                lam_txt = format_number_for_input(lam)
                self._scalar_originals["insulation_conductivity_w_m_k"] = lam
                self._scalar_texts["insulation_conductivity_w_m_k"] = lam_txt
                self._updating_vars = True
                try:
                    self._string_vars["insulation_conductivity_w_m_k"].set(lam_txt)
                finally:
                    self._updating_vars = False
            return

        raise EngineeringCardsError(
            f"Nieznane lub nieaktywne pole karty engineering: {field_name!r}."
        )

    def set_field_value(self, field_name: str, value: str | bool) -> None:
        self._apply_value_internal(field_name, value, sync_var=True)

    def _update_quantity_in_place(
        self,
        field_name: str,
        value_si: float | None,
        kind: DisplayQuantityKind,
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
        unit_txt = _unit_to_ascii(buf.unit_symbol)
        if unit_lbl is not None and str(unit_lbl.cget("text")) != unit_txt:
            unit_lbl.configure(text=unit_txt)

    def _update_scalar_in_place(self, field_name: str, value: float) -> None:
        exact = float(value)
        disp = format_number_for_input(exact)
        self._scalar_originals[field_name] = exact
        self._scalar_texts[field_name] = disp
        self._scalar_edited.discard(field_name)
        self._updating_vars = True
        try:
            var = self._string_vars.get(field_name)
            if var is not None and var.get() != disp:
                var.set(disp)
        finally:
            self._updating_vars = False

    def _update_enum_in_place(self, field_name: str, current: StrEnum) -> None:
        _cls, enum_to_label, _lookup = self._enum_specs[field_name]
        self._enum_values[field_name] = current
        self._enum_edited.discard(field_name)
        disp = enum_to_label[current]
        self._updating_vars = True
        try:
            var = self._string_vars.get(field_name)
            if var is not None and var.get() != disp:
                var.set(disp)
        finally:
            self._updating_vars = False

    def _update_bool_in_place(self, field_name: str, current: bool) -> None:
        val = bool(current)
        self._bool_values[field_name] = val
        self._bool_edited.discard(field_name)
        self._updating_vars = True
        try:
            var = self._bool_vars.get(field_name)
            if var is not None and bool(var.get()) != val:
                var.set(val)
        finally:
            self._updating_vars = False

    def _update_preset_in_place(self, current_preset_id: str) -> None:
        combo_labels, disp = self._populate_preset_choices(current_preset_id)
        self._preset_id_current = self._preset_lookup[disp]
        self._preset_edited = False
        combo = self._field_widgets.get("insulation_preset_id")
        if isinstance(combo, ttk.Combobox) and list(combo["values"]) != combo_labels:
            combo.configure(values=combo_labels)
        self._updating_vars = True
        try:
            var = self._string_vars.get("insulation_preset_id")
            if var is not None and var.get() != disp:
                var.set(disp)
        finally:
            self._updating_vars = False

    def bind_zone(
        self,
        params: ZoneEngineeringParamsSI | None,
        prefs: DisplayPreferencesSI,
    ) -> None:
        self._prefs = prefs
        eff = params if params is not None else ZoneEngineeringParamsSI()
        target_key = ("zone", "")
        if self._layout_key == target_key:
            self._update_quantity_in_place(
                "ambient_temp_k", eff.ambient_temp_k, DisplayQuantityKind.TEMPERATURE
            )
            self._update_scalar_in_place("ambient_rh", eff.ambient_rh)
            self._update_quantity_in_place(
                "ambient_air_velocity_m_s",
                eff.ambient_air_velocity_m_s,
                DisplayQuantityKind.VELOCITY,
            )
            self._update_scalar_in_place("simultaneity_factor", eff.simultaneity_factor)
            self._update_quantity_in_place(
                "liquid_supply_t_cond_sat_k",
                eff.liquid_supply_t_cond_sat_k,
                DisplayQuantityKind.TEMPERATURE,
            )
            self._update_quantity_in_place(
                "liquid_supply_subcooling_k",
                eff.liquid_supply_subcooling_k,
                DisplayQuantityKind.TEMP_DELTA,
            )
            return

        self._clear_widgets()
        self._layout_key = target_key
        row = self._add_section_header(0, "Parametry technologiczne strefy")
        row = self._add_quantity_row(
            row,
            "ambient_temp_k",
            "Temp. otoczenia:",
            eff.ambient_temp_k,
            DisplayQuantityKind.TEMPERATURE,
        )
        row = self._add_scalar_float_row(
            row, "ambient_rh", "Wilgotnosc wzgl. RH:", eff.ambient_rh, "-"
        )
        row = self._add_quantity_row(
            row,
            "ambient_air_velocity_m_s",
            "Predkosc powietrza:",
            eff.ambient_air_velocity_m_s,
            DisplayQuantityKind.VELOCITY,
        )
        row = self._add_scalar_float_row(
            row,
            "simultaneity_factor",
            "Wsp. jednoczesnosci:",
            eff.simultaneity_factor,
            "-",
        )
        row = self._add_quantity_row(
            row,
            "liquid_supply_t_cond_sat_k",
            "Temp. skraplania zasil.:",
            eff.liquid_supply_t_cond_sat_k,
            DisplayQuantityKind.TEMPERATURE,
            optional=True,
        )
        self._add_quantity_row(
            row,
            "liquid_supply_subcooling_k",
            "Dochlodzenie cieczy:",
            eff.liquid_supply_subcooling_k,
            DisplayQuantityKind.TEMP_DELTA,
            optional=True,
        )

    def _cache_slots_from_node_params(self, eff: NodeEngineeringParamsSI) -> None:
        self._cached_node_slots.clear()
        if eff.evaporator is not None:
            self._cached_node_slots[NodeDeviceKind.EVAPORATOR] = eff.evaporator
        if eff.compressor is not None:
            self._cached_node_slots[NodeDeviceKind.COMPRESSOR] = eff.compressor
        if eff.condenser is not None:
            self._cached_node_slots[NodeDeviceKind.CONDENSER] = eff.condenser
        if eff.junction is not None:
            self._cached_node_slots[NodeDeviceKind.JUNCTION] = eff.junction
        if eff.valve is not None:
            self._cached_node_slots[NodeDeviceKind.VALVE] = eff.valve

    def _rebuild_node(self, eff: NodeEngineeringParamsSI) -> None:
        kind = eff.device_kind
        self._clear_widgets()
        self._layout_key = ("node", kind.value)
        row = self._add_section_header(0, "Karta urzadzenia wezla")
        row = self._add_enum_row(
            row,
            "device_kind",
            "Typ urzadzenia:",
            NodeDeviceKind,
            _DEVICE_KIND_LABELS,
            kind,
        )

        if kind == NodeDeviceKind.EVAPORATOR:
            ev = eff.evaporator if eff.evaporator is not None else EvaporatorParamsSI()
            row = self._add_bool_row(row, "is_enabled", "Parownik aktywny:", ev.is_enabled)
            row = self._add_enum_row(
                row,
                "capacity_mode",
                "Tryb wydajnosci:",
                EvaporatorCapacityMode,
                _EVAP_CAPACITY_LABELS,
                ev.capacity_mode,
            )
            row = self._add_quantity_row(
                row,
                "cooling_capacity_w",
                "Moc chlodnicza:",
                ev.cooling_capacity_w,
                DisplayQuantityKind.POWER,
            )
            row = self._add_quantity_row(
                row,
                "t_evap_sat_k",
                "Temp. odparowania:",
                ev.t_evap_sat_k,
                DisplayQuantityKind.TEMPERATURE,
                optional=True,
            )
            row = self._add_quantity_row(
                row,
                "useful_superheat_k",
                "Przegrzanie uzyteczne:",
                ev.useful_superheat_k,
                DisplayQuantityKind.TEMP_DELTA,
            )
            self._add_scalar_float_row(
                row, "min_load_fraction", "Min. obciazenie:", ev.min_load_fraction, "-"
            )
        elif kind == NodeDeviceKind.COMPRESSOR:
            cp = eff.compressor if eff.compressor is not None else CompressorParamsSI()
            row = self._add_enum_row(
                row,
                "discharge_mode",
                "Tryb tloczenia:",
                CompressorDischargeMode,
                _COMP_DISCHARGE_LABELS,
                cp.discharge_mode,
            )
            row = self._add_quantity_row(
                row,
                "discharge_temp_k",
                "Temp. tloczenia:",
                cp.discharge_temp_k,
                DisplayQuantityKind.TEMPERATURE,
            )
            row = self._add_scalar_float_row(
                row,
                "isentropic_efficiency",
                "Sprawnosc izentropowa:",
                cp.isentropic_efficiency,
                "-",
            )
            self._add_scalar_float_row(
                row,
                "min_capacity_fraction",
                "Min. wydajnosc:",
                cp.min_capacity_fraction,
                "-",
            )
        elif kind == NodeDeviceKind.CONDENSER:
            cd = eff.condenser if eff.condenser is not None else CondenserParamsSI()
            row = self._add_bool_row(
                row,
                "is_transcritical_gas_cooler",
                "Tryb Gas Cooler:",
                cd.is_transcritical_gas_cooler,
            )
            row = self._add_quantity_row(
                row,
                "t_cond_sat_k",
                "Temp. skraplania:",
                cd.t_cond_sat_k,
                DisplayQuantityKind.TEMPERATURE,
                optional=True,
            )
            row = self._add_quantity_row(
                row,
                "subcooling_k",
                "Dochlodzenie:",
                cd.subcooling_k,
                DisplayQuantityKind.TEMP_DELTA,
            )
            self._add_quantity_row(
                row,
                "outlet_temp_k",
                "Temp. wylotowa:",
                cd.outlet_temp_k,
                DisplayQuantityKind.TEMPERATURE,
            )
        elif kind == NodeDeviceKind.JUNCTION:
            jn = eff.junction if eff.junction is not None else JunctionParamsSI()
            row = self._add_enum_row(
                row,
                "junction_kind",
                "Typ ksztaltki:",
                JunctionFittingKind,
                _JUNCTION_KIND_LABELS,
                jn.junction_kind,
            )
            row = self._add_scalar_float_row(
                row,
                "reducer_cone_angle_deg",
                "Kat stozka redukcji:",
                jn.reducer_cone_angle_deg,
                "deg",
            )
            row = self._add_bool_row(
                row,
                "auto_area_change_loss",
                "Auto straty przekroju:",
                jn.auto_area_change_loss,
            )
            self._add_scalar_float_row(
                row, "extra_zeta", "Zeta dodatkowe:", jn.extra_zeta, "-"
            )
        elif kind == NodeDeviceKind.VALVE:
            vl = eff.valve if eff.valve is not None else ValveNodeParamsSI()
            row = self._add_enum_row(
                row,
                "valve_function",
                "Funkcja zaworu:",
                ValveFunctionKind,
                _VALVE_FUNC_LABELS,
                vl.valve_function,
            )
            row = self._add_enum_row(
                row,
                "loss_mode",
                "Tryb straty:",
                ValveNodeLossMode,
                _VALVE_LOSS_LABELS,
                vl.loss_mode,
            )
            row = self._add_scalar_float_row(
                row, "kv_m3_h", "Wspolczynnik Kv:", vl.kv_m3_h, "m3/h"
            )
            row = self._add_scalar_float_row(row, "zeta", "Wspolczynnik Zeta:", vl.zeta, "-")
            row = self._add_scalar_float_row(
                row, "leq_over_d", "Stosunek Leq/D:", vl.leq_over_d, "-"
            )
            self._add_bool_row(row, "is_open", "Zawor otwarty:", vl.is_open)

    def bind_node(
        self,
        params: NodeEngineeringParamsSI | None,
        prefs: DisplayPreferencesSI,
    ) -> None:
        self._prefs = prefs
        eff = params if params is not None else NodeEngineeringParamsSI()
        self._cache_slots_from_node_params(eff)
        kind = eff.device_kind
        target_key = ("node", kind.value)

        if self._layout_key != target_key:
            self._rebuild_node(eff)
            return

        self._update_enum_in_place("device_kind", kind)
        if kind == NodeDeviceKind.EVAPORATOR:
            ev = eff.evaporator if eff.evaporator is not None else EvaporatorParamsSI()
            self._update_bool_in_place("is_enabled", ev.is_enabled)
            self._update_enum_in_place("capacity_mode", ev.capacity_mode)
            self._update_quantity_in_place(
                "cooling_capacity_w", ev.cooling_capacity_w, DisplayQuantityKind.POWER
            )
            self._update_quantity_in_place(
                "t_evap_sat_k", ev.t_evap_sat_k, DisplayQuantityKind.TEMPERATURE
            )
            self._update_quantity_in_place(
                "useful_superheat_k", ev.useful_superheat_k, DisplayQuantityKind.TEMP_DELTA
            )
            self._update_scalar_in_place("min_load_fraction", ev.min_load_fraction)
        elif kind == NodeDeviceKind.COMPRESSOR:
            cp = eff.compressor if eff.compressor is not None else CompressorParamsSI()
            self._update_enum_in_place("discharge_mode", cp.discharge_mode)
            self._update_quantity_in_place(
                "discharge_temp_k", cp.discharge_temp_k, DisplayQuantityKind.TEMPERATURE
            )
            self._update_scalar_in_place("isentropic_efficiency", cp.isentropic_efficiency)
            self._update_scalar_in_place("min_capacity_fraction", cp.min_capacity_fraction)
        elif kind == NodeDeviceKind.CONDENSER:
            cd = eff.condenser if eff.condenser is not None else CondenserParamsSI()
            self._update_bool_in_place(
                "is_transcritical_gas_cooler", cd.is_transcritical_gas_cooler
            )
            self._update_quantity_in_place(
                "t_cond_sat_k", cd.t_cond_sat_k, DisplayQuantityKind.TEMPERATURE
            )
            self._update_quantity_in_place(
                "subcooling_k", cd.subcooling_k, DisplayQuantityKind.TEMP_DELTA
            )
            self._update_quantity_in_place(
                "outlet_temp_k", cd.outlet_temp_k, DisplayQuantityKind.TEMPERATURE
            )
        elif kind == NodeDeviceKind.JUNCTION:
            jn = eff.junction if eff.junction is not None else JunctionParamsSI()
            self._update_enum_in_place("junction_kind", jn.junction_kind)
            self._update_scalar_in_place("reducer_cone_angle_deg", jn.reducer_cone_angle_deg)
            self._update_bool_in_place("auto_area_change_loss", jn.auto_area_change_loss)
            self._update_scalar_in_place("extra_zeta", jn.extra_zeta)
        elif kind == NodeDeviceKind.VALVE:
            vl = eff.valve if eff.valve is not None else ValveNodeParamsSI()
            self._update_enum_in_place("valve_function", vl.valve_function)
            self._update_enum_in_place("loss_mode", vl.loss_mode)
            self._update_scalar_in_place("kv_m3_h", vl.kv_m3_h)
            self._update_scalar_in_place("zeta", vl.zeta)
            self._update_scalar_in_place("leq_over_d", vl.leq_over_d)
            self._update_bool_in_place("is_open", vl.is_open)

    def bind_edge(
        self,
        params: EdgeEngineeringParamsSI | None,
        prefs: DisplayPreferencesSI,
    ) -> None:
        self._prefs = prefs
        eff = params if params is not None else EdgeEngineeringParamsSI()
        target_key = ("edge", "")
        if self._layout_key == target_key:
            self._update_bool_in_place("lock_diameter", eff.lock_diameter)
            self._update_enum_in_place("riser_mode", eff.riser_mode)
            self._update_enum_in_place("heat_gain_mode", eff.heat_gain_mode)
            self._update_preset_in_place(eff.insulation_preset_id)
            self._update_quantity_in_place(
                "insulation_thickness_m",
                eff.insulation_thickness_m,
                DisplayQuantityKind.DIAMETER,
            )
            self._update_scalar_in_place(
                "insulation_conductivity_w_m_k", eff.insulation_conductivity_w_m_k
            )
            return

        self._clear_widgets()
        self._layout_key = target_key
        row = self._add_section_header(0, "Opcje technologiczne i izolacja")
        row = self._add_bool_row(row, "lock_diameter", "Klodka srednicy:", eff.lock_diameter)
        row = self._add_enum_row(
            row,
            "riser_mode",
            "Uklad pionu:",
            RiserConfigurationMode,
            _RISER_MODE_LABELS,
            eff.riser_mode,
        )
        row = self._add_enum_row(
            row,
            "heat_gain_mode",
            "Tryb wymiany ciepla:",
            EdgeHeatGainMode,
            _HEAT_GAIN_LABELS,
            eff.heat_gain_mode,
        )
        row = self._add_preset_row(row, eff.insulation_preset_id)
        row = self._add_quantity_row(
            row,
            "insulation_thickness_m",
            "Grubosc izolacji:",
            eff.insulation_thickness_m,
            DisplayQuantityKind.DIAMETER,
        )
        self._add_scalar_float_row(
            row,
            "insulation_conductivity_w_m_k",
            "Przewodnosc lambda:",
            eff.insulation_conductivity_w_m_k,
            "W/(m*K)",
        )

    def on_preferences_changed(
        self,
        old_prefs: DisplayPreferencesSI,
        new_prefs: DisplayPreferencesSI,
    ) -> None:
        self._prefs = new_prefs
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
                unit_txt = _unit_to_ascii(refreshed.unit_symbol)
                if unit_lbl is not None and str(unit_lbl.cget("text")) != unit_txt:
                    unit_lbl.configure(text=unit_txt)
        finally:
            self._updating_vars = False

    def _resolve_quantity_si(
        self,
        field_name: str,
        prefs: DisplayPreferencesSI,
    ) -> float:
        if field_name not in self._buffers:
            raise EngineeringCardsError(f"Brak aktywnego pola wielkosci: {field_name!r}.")
        try:
            val = resolve_inspector_field_si(self._buffers[field_name], prefs)
        except UnitPresenterError as exc:
            raise EngineeringCardsError(
                f"Nieprawidlowa wartosc w polu {field_name!r}: {exc}"
            ) from exc
        if not math.isfinite(val):
            raise EngineeringCardsError(f"Wartosc w polu {field_name!r} musi byc skonczona.")
        return val

    def _resolve_optional_quantity_si(
        self,
        field_name: str,
        prefs: DisplayPreferencesSI,
    ) -> float | None:
        if field_name not in self._buffers:
            raise EngineeringCardsError(f"Brak aktywnego pola wielkosci: {field_name!r}.")
        if field_name in self._null_fields:
            return None
        return self._resolve_quantity_si(field_name, prefs)

    def _resolve_scalar_float(self, field_name: str) -> float:
        if field_name not in self._scalar_texts:
            raise EngineeringCardsError(f"Brak aktywnego pola liczbowego: {field_name!r}.")
        if field_name not in self._scalar_edited:
            return self._scalar_originals[field_name]
        try:
            val = parse_localized_float(self._scalar_texts[field_name])
        except UnitPresenterError as exc:
            raise EngineeringCardsError(
                f"Nieprawidlowa liczba w polu {field_name!r}: {exc}"
            ) from exc
        if not math.isfinite(val):
            raise EngineeringCardsError(f"Liczba w polu {field_name!r} musi byc skonczona.")
        return val

    def build_zone_params(
        self,
        base: ZoneEngineeringParamsSI | None,
        prefs: DisplayPreferencesSI,
    ) -> ZoneEngineeringParamsSI:
        if self._layout_key[0] != "zone":
            raise EngineeringCardsError("Sekcja nie jest powiazana z trybem strefy ('zone').")
        seed = base if base is not None else ZoneEngineeringParamsSI()
        amb_t = self._resolve_quantity_si("ambient_temp_k", prefs)
        amb_rh = self._resolve_scalar_float("ambient_rh")
        if not (0.0 < amb_rh <= 1.0):
            raise EngineeringCardsError(
                f"Wilgotnosc wzgledna ambient_rh musi nalezec do (0, 1], podano {amb_rh}."
            )
        amb_v = self._resolve_quantity_si("ambient_air_velocity_m_s", prefs)
        sim = self._resolve_scalar_float("simultaneity_factor")
        t_cond = self._resolve_optional_quantity_si("liquid_supply_t_cond_sat_k", prefs)
        sc_k = self._resolve_optional_quantity_si("liquid_supply_subcooling_k", prefs)
        candidate = replace(
            seed,
            ambient_temp_k=amb_t,
            ambient_rh=amb_rh,
            ambient_air_velocity_m_s=amb_v,
            simultaneity_factor=sim,
            liquid_supply_t_cond_sat_k=t_cond,
            liquid_supply_subcooling_k=sc_k,
        )
        try:
            return validate_zone_engineering_params_si(candidate)
        except ElementParamsError as exc:
            raise EngineeringCardsError(
                f"Blad walidacji parametrow strefy: {exc}"
            ) from exc

    def build_node_params(
        self,
        base: NodeEngineeringParamsSI | None,
        prefs: DisplayPreferencesSI,
    ) -> NodeEngineeringParamsSI:
        if self._layout_key[0] != "node":
            raise EngineeringCardsError("Sekcja nie jest powiazana z trybem wezla ('node').")
        kind = self._enum_values["device_kind"]
        if not isinstance(kind, NodeDeviceKind):
            raise EngineeringCardsError("Nieprawidlowy typ urzadzenia wezla.")

        try:
            if kind == NodeDeviceKind.NONE:
                return validate_node_engineering_params_si(
                    default_node_params_for_kind(NodeDeviceKind.NONE)
                )

            if kind == NodeDeviceKind.EVAPORATOR:
                ev_base = (
                    base.evaporator
                    if base is not None and base.evaporator is not None
                    else default_node_params_for_kind(NodeDeviceKind.EVAPORATOR).evaporator
                )
                assert ev_base is not None
                cap_mode = self._enum_values["capacity_mode"]
                assert isinstance(cap_mode, EvaporatorCapacityMode)
                ev_new = replace(
                    ev_base,
                    is_enabled=self._bool_values["is_enabled"],
                    capacity_mode=cap_mode,
                    cooling_capacity_w=self._resolve_quantity_si("cooling_capacity_w", prefs),
                    t_evap_sat_k=self._resolve_optional_quantity_si("t_evap_sat_k", prefs),
                    useful_superheat_k=self._resolve_quantity_si("useful_superheat_k", prefs),
                    min_load_fraction=self._resolve_scalar_float("min_load_fraction"),
                )
                return validate_node_engineering_params_si(
                    NodeEngineeringParamsSI(device_kind=kind, evaporator=ev_new)
                )

            if kind == NodeDeviceKind.COMPRESSOR:
                cp_base = (
                    base.compressor
                    if base is not None and base.compressor is not None
                    else default_node_params_for_kind(NodeDeviceKind.COMPRESSOR).compressor
                )
                assert cp_base is not None
                dis_mode = self._enum_values["discharge_mode"]
                assert isinstance(dis_mode, CompressorDischargeMode)
                cp_new = replace(
                    cp_base,
                    discharge_mode=dis_mode,
                    discharge_temp_k=self._resolve_quantity_si("discharge_temp_k", prefs),
                    isentropic_efficiency=self._resolve_scalar_float("isentropic_efficiency"),
                    min_capacity_fraction=self._resolve_scalar_float("min_capacity_fraction"),
                )
                return validate_node_engineering_params_si(
                    NodeEngineeringParamsSI(device_kind=kind, compressor=cp_new)
                )

            if kind == NodeDeviceKind.CONDENSER:
                cd_base = (
                    base.condenser
                    if base is not None and base.condenser is not None
                    else default_node_params_for_kind(NodeDeviceKind.CONDENSER).condenser
                )
                assert cd_base is not None
                cd_new = replace(
                    cd_base,
                    is_transcritical_gas_cooler=self._bool_values[
                        "is_transcritical_gas_cooler"
                    ],
                    t_cond_sat_k=self._resolve_optional_quantity_si("t_cond_sat_k", prefs),
                    subcooling_k=self._resolve_quantity_si("subcooling_k", prefs),
                    outlet_temp_k=self._resolve_quantity_si("outlet_temp_k", prefs),
                )
                return validate_node_engineering_params_si(
                    NodeEngineeringParamsSI(device_kind=kind, condenser=cd_new)
                )

            if kind == NodeDeviceKind.JUNCTION:
                jn_base = (
                    base.junction
                    if base is not None and base.junction is not None
                    else default_node_params_for_kind(NodeDeviceKind.JUNCTION).junction
                )
                assert jn_base is not None
                jn_kind = self._enum_values["junction_kind"]
                assert isinstance(jn_kind, JunctionFittingKind)
                jn_new = replace(
                    jn_base,
                    junction_kind=jn_kind,
                    reducer_cone_angle_deg=self._resolve_scalar_float(
                        "reducer_cone_angle_deg"
                    ),
                    auto_area_change_loss=self._bool_values["auto_area_change_loss"],
                    extra_zeta=self._resolve_scalar_float("extra_zeta"),
                )
                return validate_node_engineering_params_si(
                    NodeEngineeringParamsSI(device_kind=kind, junction=jn_new)
                )

            vl_base = (
                base.valve
                if base is not None and base.valve is not None
                else default_node_params_for_kind(NodeDeviceKind.VALVE).valve
            )
            assert vl_base is not None
            v_func = self._enum_values["valve_function"]
            l_mode = self._enum_values["loss_mode"]
            assert isinstance(v_func, ValveFunctionKind)
            assert isinstance(l_mode, ValveNodeLossMode)
            vl_new = replace(
                vl_base,
                valve_function=v_func,
                loss_mode=l_mode,
                kv_m3_h=self._resolve_scalar_float("kv_m3_h"),
                zeta=self._resolve_scalar_float("zeta"),
                leq_over_d=self._resolve_scalar_float("leq_over_d"),
                is_open=self._bool_values["is_open"],
            )
            return validate_node_engineering_params_si(
                NodeEngineeringParamsSI(device_kind=kind, valve=vl_new)
            )
        except ElementParamsError as exc:
            raise EngineeringCardsError(f"Blad walidacji karty wezla: {exc}") from exc

    def build_edge_params(
        self,
        base: EdgeEngineeringParamsSI | None,
        prefs: DisplayPreferencesSI,
    ) -> EdgeEngineeringParamsSI:
        if self._layout_key[0] != "edge":
            raise EngineeringCardsError("Sekcja nie jest powiazana z trybem odcinka ('edge').")
        seed = base if base is not None else EdgeEngineeringParamsSI()
        r_mode = self._enum_values["riser_mode"]
        h_mode = self._enum_values["heat_gain_mode"]
        assert isinstance(r_mode, RiserConfigurationMode)
        assert isinstance(h_mode, EdgeHeatGainMode)
        preset_id = self._preset_id_current if self._preset_edited else seed.insulation_preset_id
        candidate = replace(
            seed,
            lock_diameter=self._bool_values["lock_diameter"],
            riser_mode=r_mode,
            heat_gain_mode=h_mode,
            insulation_preset_id=preset_id,
            insulation_thickness_m=self._resolve_quantity_si("insulation_thickness_m", prefs),
            insulation_conductivity_w_m_k=self._resolve_scalar_float(
                "insulation_conductivity_w_m_k"
            ),
        )
        try:
            return validate_edge_engineering_params_si(candidate)
        except ElementParamsError as exc:
            raise EngineeringCardsError(f"Blad walidacji parametrow odcinka: {exc}") from exc