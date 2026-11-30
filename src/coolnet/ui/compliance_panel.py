from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable
from dataclasses import replace
from tkinter import ttk
from typing import Any

from coolnet.core.compliance import (
    AccessCategory,
    ComplianceError,
    LocationClass,
    PedCategory,
    SystemComplianceReport,
    evaluate_system_compliance,
)
from coolnet.project.element_params import (
    ZoneEngineeringParamsSI,
    validate_zone_engineering_params_si,
)
from coolnet.project.models import ProjectZoneSI
from coolnet.ui.module_panels import to_ascii_pl
from coolnet.ui.session_controller import ProjectSessionController


class CompliancePanelError(ValueError):
    pass


_ACCESS_LABELS: dict[str, str] = {
    AccessCategory.GENERAL_A.value: "a - Ogolny (publiczny)",
    AccessCategory.SUPERVISED_B.value: "b - Nadzorowany",
    AccessCategory.AUTHORIZED_C.value: "c - Autoryzowany (maszynownia)",
}
_LABEL_TO_ACCESS: dict[str, str] = {v: k for k, v in _ACCESS_LABELS.items()}

_LOCATION_LABELS: dict[str, str] = {
    LocationClass.CLASS_I.value: "I - W przestrzeni przebywania ludzi",
    LocationClass.CLASS_II.value: "II - Sprezarki poza przestrzenia (maszynownia/zewn.)",
    LocationClass.CLASS_III.value: "III - Caly uklad w maszynowni lub na zewnatrz",
    LocationClass.CLASS_IV.value: "IV - Obudowa wentylowana",
}
_LABEL_TO_LOCATION: dict[str, str] = {v: k for k, v in _LOCATION_LABELS.items()}

_PED_LABELS: dict[PedCategory, str] = {
    PedCategory.OUT_OF_SCOPE: "Poza zakresem PED",
    PedCategory.SEP_ART_4_3: "SEP (Art. 4 ust. 3)",
    PedCategory.CAT_I: "Kategoria I",
    PedCategory.CAT_II: "Kategoria II",
    PedCategory.CAT_III: "Kategoria III",
}


def _fmt_num(val: object, digits: int = 2, suffix: str = "") -> str:
    if val is None or isinstance(val, bool):
        return "-"
    if isinstance(val, int | float):
        fval = float(val)
        if not math.isfinite(fval):
            return "Brak limitu"
        txt = f"{fval:.{digits}f}"
        return f"{txt} {suffix}".strip() if suffix else txt
    return to_ascii_pl(str(val))


def _fmt_bool(val: object) -> str:
    if val is None:
        return "-"
    return "TAK" if bool(val) else "NIE"


def _fmt_ped(cat: object) -> str:
    if isinstance(cat, PedCategory):
        return _PED_LABELS.get(cat, cat.value)
    if cat is None:
        return "-"
    raw = getattr(cat, "value", cat)
    return to_ascii_pl(str(raw))


class ComplianceModulePanel(ttk.Frame):
    def __init__(
        self,
        master: tk.Misc | None,
        session: ProjectSessionController,
        *,
        on_project_mutated: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, padding=8)
        self._session = session
        self._on_project_mutated = on_project_mutated
        self._last_report: SystemComplianceReport | None = None
        self._loaded_zone_id: str | None = None

        self._zone_header_var = tk.StringVar(value="Strefa: (brak aktywnej strefy)")
        self._status_banner_var = tk.StringVar(value="")

        self._room_volume_var = tk.StringVar(value="100.0")
        self._access_var = tk.StringVar(value=_ACCESS_LABELS[AccessCategory.GENERAL_A.value])
        self._location_var = tk.StringVar(value=_LOCATION_LABELS[LocationClass.CLASS_II.value])
        self._extra_charge_var = tk.StringVar(value="0.0")
        self._hermetic_var = tk.BooleanVar(value=False)
        self._leak_det_var = tk.BooleanVar(value=False)
        self._extra_safety_var = tk.BooleanVar(value=False)

        self._fluid_info_var = tk.StringVar(value="-")
        self._safety_group_var = tk.StringVar(value="-")
        self._ped_group_var = tk.StringVar(value="-")
        self._gwp_var = tk.StringVar(value="-")

        self._charge_vs_max_var = tk.StringVar(value="-")
        self._utilization_var = tk.StringVar(value="-")
        self._en378_status_var = tk.StringVar(value="-")
        self._en378_note_var = tk.StringVar(value="-")

        self._co2e_var = tk.StringVar(value="-")
        self._cro_var = tk.StringVar(value="-")
        self._fixed_det_var = tk.StringVar(value="-")
        self._interval_var = tk.StringVar(value="-")
        self._fgas_note_var = tk.StringVar(value="-")

        self._issues_var = tk.StringVar(value="Brak uwag normowych.")
        self._highest_ped_var = tk.StringVar(value="Najwyzsza kategoria PED strefy: -")

        self._form_widgets: list[tk.Widget] = []
        self._build_ui()
        self.refresh_compliance()

    @property
    def last_report(self) -> SystemComplianceReport | None:
        return self._last_report

    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        hdr = ttk.Frame(self)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        hdr.columnconfigure(0, weight=1)
        ttk.Label(
            hdr,
            textvariable=self._zone_header_var,
            font=("Segoe UI", 10, "bold"),
        ).grid(row=0, column=0, sticky="w")
        self._banner_lbl = ttk.Label(
            hdr,
            textvariable=self._status_banner_var,
            foreground="#8a4b00",
        )
        self._banner_lbl.grid(row=1, column=0, sticky="w", pady=(2, 0))

        self._build_params_block()
        self._build_verdicts_block()
        self._build_ped_block()

    def _build_params_block(self) -> None:
        frm = ttk.LabelFrame(
            self,
            text="1. Parametry pomieszczenia i szczelnosci (EN 378 / F-gaz)",
            padding=8,
        )
        frm.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        for col in (1, 3):
            frm.columnconfigure(col, weight=1)

        ttk.Label(frm, text="Kubatura pomieszczenia [m3]:").grid(
            row=0, column=0, sticky="w", padx=(0, 6), pady=2
        )
        ent_vol = ttk.Entry(frm, textvariable=self._room_volume_var, width=14)
        ent_vol.grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=2)

        ttk.Label(frm, text="Dodatkowy ladunek urzadzen [kg]:").grid(
            row=0, column=2, sticky="w", padx=(0, 6), pady=2
        )
        ent_chg = ttk.Entry(frm, textvariable=self._extra_charge_var, width=14)
        ent_chg.grid(row=0, column=3, sticky="ew", pady=2)

        ttk.Label(frm, text="Kategoria dostepu:").grid(
            row=1, column=0, sticky="w", padx=(0, 6), pady=2
        )
        cmb_acc = ttk.Combobox(
            frm,
            textvariable=self._access_var,
            values=list(_ACCESS_LABELS.values()),
            state="readonly",
            width=28,
        )
        cmb_acc.grid(row=1, column=1, sticky="ew", padx=(0, 12), pady=2)

        ttk.Label(frm, text="Klasa lokalizacji:").grid(
            row=1, column=2, sticky="w", padx=(0, 6), pady=2
        )
        cmb_loc = ttk.Combobox(
            frm,
            textvariable=self._location_var,
            values=list(_LOCATION_LABELS.values()),
            state="readonly",
            width=36,
        )
        cmb_loc.grid(row=1, column=3, sticky="ew", pady=2)

        chk_row = ttk.Frame(frm)
        chk_row.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(6, 4))
        chk_herm = ttk.Checkbutton(
            chk_row,
            text="Uklad hermetycznie zamkniety",
            variable=self._hermetic_var,
        )
        chk_herm.pack(side="left", padx=(0, 14))
        chk_det = ttk.Checkbutton(
            chk_row,
            text="Staly system detekcji wyciekow",
            variable=self._leak_det_var,
        )
        chk_det.pack(side="left", padx=(0, 14))
        chk_safe = ttk.Checkbutton(
            chk_row,
            text="Dodatkowe srodki bezpieczenstwa (EN 378)",
            variable=self._extra_safety_var,
        )
        chk_safe.pack(side="left")

        btn_row = ttk.Frame(frm)
        btn_row.grid(row=3, column=0, columnspan=4, sticky="e", pady=(4, 0))
        btn_refresh = ttk.Button(
            btn_row,
            text="Odswiez ocene",
            command=self.refresh_compliance,
        )
        btn_refresh.pack(side="right", padx=(6, 0))
        btn_save = ttk.Button(
            btn_row,
            text="Zapisz do aktywnej strefy (Undo/Redo)",
            command=self.apply_room_params_to_active_zone,
        )
        btn_save.pack(side="right")

        self._form_widgets = [
            ent_vol,
            ent_chg,
            cmb_acc,
            cmb_loc,
            chk_herm,
            chk_det,
            chk_safe,
            btn_save,
        ]

    def _build_verdicts_block(self) -> None:
        wrap = ttk.Frame(self)
        wrap.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        wrap.columnconfigure(0, weight=1)
        wrap.columnconfigure(1, weight=1)

        en_frm = ttk.LabelFrame(wrap, text="2A. Werdykt EN 378-1 i czynnik", padding=8)
        en_frm.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        en_frm.columnconfigure(1, weight=1)

        self._add_kv_row(en_frm, 0, "Czynnik roboczy:", self._fluid_info_var)
        self._add_kv_row(en_frm, 1, "Klasa bezpieczenstwa:", self._safety_group_var)
        self._add_kv_row(en_frm, 2, "Grupa plynu PED:", self._ped_group_var)
        self._add_kv_row(en_frm, 3, "Wskaznik GWP_100:", self._gwp_var)
        self._add_kv_row(en_frm, 4, "Ladunek (rurociagi + urz.) / Limit:", self._charge_vs_max_var)
        self._add_kv_row(en_frm, 5, "Wykorzystanie limitu [%]:", self._utilization_var)
        self._en378_status_lbl = self._add_kv_row(
            en_frm, 6, "Status zgodnosci EN 378:", self._en378_status_var, bold=True
        )
        self._add_kv_row(en_frm, 7, "Uwaga EN 378:", self._en378_note_var, wrap=320)

        fg_frm = ttk.LabelFrame(wrap, text="2B. Werdykt F-gaz (UE 2024/573)", padding=8)
        fg_frm.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        fg_frm.columnconfigure(1, weight=1)

        self._add_kv_row(fg_frm, 0, "Ekwiwalent CO2e [t]:", self._co2e_var, bold=True)
        self._add_kv_row(fg_frm, 1, "Obowiazek rejestru CRO:", self._cro_var)
        self._add_kv_row(fg_frm, 2, "Obowiazek stalej detekcji:", self._fixed_det_var)
        self._add_kv_row(fg_frm, 3, "Interwal kontroli szczelnosci:", self._interval_var)
        self._add_kv_row(fg_frm, 4, "Uwaga F-gaz:", self._fgas_note_var, wrap=320)
        self._add_kv_row(fg_frm, 5, "Komunikaty / issues:", self._issues_var, wrap=320)

    def _add_kv_row(
        self,
        parent: ttk.Widget,
        row: int,
        label_text: str,
        var: tk.StringVar,
        *,
        bold: bool = False,
        wrap: int = 0,
    ) -> ttk.Label:
        ttk.Label(parent, text=label_text).grid(
            row=row, column=0, sticky="nw", padx=(0, 8), pady=1
        )
        fnt = ("Segoe UI", 9, "bold") if bold else ("Segoe UI", 9)
        lbl = ttk.Label(parent, textvariable=var, font=fnt, wraplength=wrap)
        lbl.grid(row=row, column=1, sticky="ew", pady=1)
        return lbl

    def _build_ped_block(self) -> None:
        ped_frm = ttk.LabelFrame(
            self,
            text="3. Kategoryzacja cisnieniowa rurociagow PED (2014/68/UE)",
            padding=8,
        )
        ped_frm.grid(row=3, column=0, sticky="nsew")
        ped_frm.columnconfigure(0, weight=1)
        ped_frm.rowconfigure(1, weight=1)

        self._highest_ped_lbl = ttk.Label(
            ped_frm,
            textvariable=self._highest_ped_var,
            font=("Segoe UI", 9, "bold"),
        )
        self._highest_ped_lbl.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))

        cols = ("edge_id", "label", "dn_mm", "ps_bar", "ps_dn", "ped_cat")
        self._ped_tree = ttk.Treeview(
            ped_frm,
            columns=cols,
            show="headings",
            height=7,
            selectmode="browse",
        )
        headings = {
            "edge_id": ("ID krawedzi", 95, "w"),
            "label": ("Etykieta rury", 180, "w"),
            "dn_mm": ("DN [mm]", 80, "e"),
            "ps_bar": ("PS [bar]", 85, "e"),
            "ps_dn": ("PS * DN", 95, "e"),
            "ped_cat": ("Kategoria PED", 155, "w"),
        }
        for cid, (title, width, anchor) in headings.items():
            self._ped_tree.heading(cid, text=title, anchor=anchor)
            self._ped_tree.column(
                cid,
                width=width,
                anchor=anchor,
                stretch=(cid in ("label", "ped_cat")),
            )

        vsb = ttk.Scrollbar(ped_frm, orient="vertical", command=self._ped_tree.yview)
        self._ped_tree.configure(yscrollcommand=vsb.set)
        self._ped_tree.grid(row=1, column=0, sticky="nsew")
        vsb.grid(row=1, column=1, sticky="ns")

    def _get_active_zone(self) -> ProjectZoneSI | None:
        proj = getattr(self._session, "project", None)
        zone_id = getattr(self._session, "active_zone_id", None)
        if proj is None or not zone_id:
            return None
        zones = getattr(proj, "zones", None)
        if isinstance(zones, dict):
            return zones.get(zone_id)
        if isinstance(zones, list | tuple):
            for z in zones:
                if getattr(z, "zone_id", None) == zone_id:
                    return z
        get_zone = getattr(proj, "get_zone", None)
        if callable(get_zone):
            try:
                return get_zone(zone_id)
            except (KeyError, ValueError):
                return None
        return None

    def _resolve_fluid_name(self, zone: ProjectZoneSI) -> str | None:
        if zone.fluid_name:
            return str(zone.fluid_name)
        if zone.secondary_fluid is not None:
            carrier = getattr(zone.secondary_fluid, "carrier", None)
            if carrier is not None:
                val = getattr(carrier, "value", carrier)
                return str(val)
        return None

    def _sync_vars_from_zone(self, zone: ProjectZoneSI) -> None:
        eng = getattr(zone, "engineering", None)
        if eng is None:
            eng = ZoneEngineeringParamsSI()
        self._room_volume_var.set(f"{float(eng.room_volume_m3):.2f}")
        acc_key = str(getattr(eng.access_category, "value", eng.access_category))
        self._access_var.set(
            _ACCESS_LABELS.get(acc_key, _ACCESS_LABELS[AccessCategory.GENERAL_A.value])
        )
        loc_key = str(getattr(eng.location_class, "value", eng.location_class))
        self._location_var.set(
            _LOCATION_LABELS.get(loc_key, _LOCATION_LABELS[LocationClass.CLASS_II.value])
        )
        self._extra_charge_var.set(f"{float(eng.equipment_extra_charge_kg):.3f}")
        self._hermetic_var.set(bool(eng.is_hermetic))
        self._leak_det_var.set(bool(eng.has_leak_detection))
        self._extra_safety_var.set(bool(eng.has_additional_safety_measures))
        self._loaded_zone_id = zone.zone_id

    def _parse_form_params_si(self) -> ZoneEngineeringParamsSI:
        raw_vol = self._room_volume_var.get().strip().replace(",", ".")
        raw_chg = self._extra_charge_var.get().strip().replace(",", ".")
        try:
            room_vol = float(raw_vol)
        except ValueError as exc:
            raise CompliancePanelError(
                "Niepoprawna kubatura pomieszczenia [m3] - podaj liczbe dodatnia."
            ) from exc
        try:
            extra_chg = float(raw_chg)
        except ValueError as exc:
            raise CompliancePanelError(
                "Niepoprawny dodatkowy ladunek urzadzen [kg] - podaj liczbe >= 0."
            ) from exc

        acc_label = self._access_var.get()
        acc_code = _LABEL_TO_ACCESS.get(acc_label, AccessCategory.GENERAL_A.value)
        loc_label = self._location_var.get()
        loc_code = _LABEL_TO_LOCATION.get(loc_label, LocationClass.CLASS_II.value)

        candidate = ZoneEngineeringParamsSI(
            room_volume_m3=room_vol,
            access_category=acc_code,
            location_class=loc_code,
            equipment_extra_charge_kg=extra_chg,
            is_hermetic=bool(self._hermetic_var.get()),
            has_leak_detection=bool(self._leak_det_var.get()),
            has_additional_safety_measures=bool(self._extra_safety_var.get()),
        )
        try:
            return validate_zone_engineering_params_si(candidate)
        except (ValueError, TypeError) as exc:
            raise CompliancePanelError(to_ascii_pl(str(exc))) from exc

    def _extract_calc_piping_data(
        self, zone: ProjectZoneSI
    ) -> tuple[float, list[tuple[str, Any, float | None]], bool]:
        raw_edges = getattr(zone, "edges", None)
        zone_edges: list[Any] = []
        if isinstance(raw_edges, dict):
            zone_edges = list(raw_edges.values())
        elif isinstance(raw_edges, list | tuple):
            zone_edges = list(raw_edges)

        pipes_seq: list[tuple[str, Any, float | None]] = []
        for ed_obj in zone_edges:
            eid = getattr(ed_obj, "edge_id", None)
            p_snap = getattr(ed_obj, "pipe", None)
            if not eid or p_snap is None:
                continue
            ps_pa: float | None = None
            eng = getattr(ed_obj, "engineering", None)
            for ps_attr in ("design_pressure_pa", "max_allowable_pressure_pa", "ps_pa"):
                raw_ps = getattr(eng, ps_attr, None) if eng is not None else None
                if raw_ps is None:
                    raw_ps = getattr(ed_obj, ps_attr, None)
                if isinstance(raw_ps, int | float) and math.isfinite(float(raw_ps)):
                    ps_pa = float(raw_ps)
                    break
            pipes_seq.append((str(eid), p_snap, ps_pa))

        snap_fn = getattr(self._session, "calc_snapshot", None)
        snap = snap_fn() if callable(snap_fn) else None
        if snap is None:
            return 0.0, pipes_seq, False

        zone_report = None
        proj_report = getattr(snap, "report", None)
        zone_reports = (
            getattr(proj_report, "zone_reports", None)
            if proj_report is not None
            else None
        )
        if isinstance(zone_reports, list | tuple):
            for zr in zone_reports:
                if getattr(zr, "zone_id", None) == zone.zone_id:
                    zone_report = zr
                    break
        if zone_report is None:
            return 0.0, pipes_seq, False

        status_obj = getattr(zone_report, "status", None)
        status_val = str(getattr(status_obj, "value", status_obj)).lower()
        diag = getattr(zone_report, "diagnostics", None)
        is_solved = status_val == "solved" and diag is not None

        if not is_solved:
            return 0.0, pipes_seq, False

        raw_charge = getattr(diag, "total_fluid_charge_kg", 0.0)
        piping_charge_kg = (
            max(0.0, float(raw_charge))
            if isinstance(raw_charge, int | float) and math.isfinite(float(raw_charge))
            else 0.0
        )

        if not pipes_seq:
            val_net = getattr(zone_report, "validated_network", None)
            val_edges = getattr(val_net, "edges", ()) if val_net is not None else ()
            for ved in val_edges:
                eid = getattr(ved, "edge_id", None)
                p_snap = getattr(ved, "pipe", None)
                if eid and p_snap is not None:
                    pipes_seq.append((str(eid), p_snap, None))

        return piping_charge_kg, pipes_seq, True

    def _set_form_enabled(self, enabled: bool) -> None:
        state_entry = "normal" if enabled else "disabled"
        state_combo = "readonly" if enabled else "disabled"
        for w in self._form_widgets:
            if isinstance(w, ttk.Combobox):
                w.configure(state=state_combo)
            else:
                w.configure(state=state_entry)

    def _clear_verdict_displays(self, banner_msg: str, *, is_error: bool = False) -> None:
        self._last_report = None
        self._status_banner_var.set(to_ascii_pl(banner_msg))
        self._banner_lbl.configure(foreground="#b00020" if is_error else "#8a4b00")

        for var in (
            self._fluid_info_var,
            self._safety_group_var,
            self._ped_group_var,
            self._gwp_var,
            self._charge_vs_max_var,
            self._utilization_var,
            self._en378_status_var,
            self._en378_note_var,
            self._co2e_var,
            self._cro_var,
            self._fixed_det_var,
            self._interval_var,
            self._fgas_note_var,
        ):
            var.set("-")
        self._en378_status_lbl.configure(foreground="#333333")
        self._issues_var.set("Brak raportu oceny normowej.")
        self._highest_ped_var.set("Najwyzsza kategoria PED strefy: -")
        for item in self._ped_tree.get_children():
            self._ped_tree.delete(item)

    def _populate_report(
        self,
        report: SystemComplianceReport,
        *,
        piping_charge_kg: float,
        extra_charge_kg: float,
        is_solved: bool,
    ) -> None:
        self._last_report = report
        if is_solved:
            self._status_banner_var.set(
                f"Ocena aktualna. Ladunek rurociagow z solvera: {piping_charge_kg:.3f} kg."
            )
            self._banner_lbl.configure(foreground="#1b5e20")
        else:
            self._status_banner_var.set(
                "Strefa nieprzeliczona przez solver - przyjeto ladunek rurociagow 0.000 kg."
            )
            self._banner_lbl.configure(foreground="#8a4b00")

        fspec = report.fluid_spec
        fname = (
            getattr(fspec, "display_name", None)
            or getattr(fspec, "fluid_name", None)
            or getattr(fspec, "canonical_token", "-")
        )
        s_grp = getattr(fspec, "safety_group", "-")
        s_grp_txt = str(getattr(s_grp, "value", s_grp))
        ped_grp = getattr(fspec, "ped_fluid_group", "-")
        ped_grp_txt = str(getattr(ped_grp, "value", ped_grp)).removeprefix("group_")
        gwp_val = getattr(fspec, "gwp_100", None)

        self._fluid_info_var.set(to_ascii_pl(str(fname)))
        self._safety_group_var.set(to_ascii_pl(s_grp_txt))
        self._ped_group_var.set(f"Grupa {to_ascii_pl(ped_grp_txt)}")
        self._gwp_var.set(_fmt_num(gwp_val, digits=0))

        en = report.en378
        total_chg = getattr(en, "total_charge_kg", piping_charge_kg + extra_charge_kg)
        max_chg = getattr(en, "max_allowed_charge_kg", None)
        util_pct = getattr(en, "charge_utilization_pct", None)
        if util_pct is None:
            ratio = getattr(en, "utilization_ratio", None)
            if isinstance(ratio, int | float) and math.isfinite(float(ratio)):
                util_pct = float(ratio) * 100.0

        max_txt = _fmt_num(max_chg, digits=3, suffix="kg")
        self._charge_vs_max_var.set(
            f"{float(total_chg):.3f} kg "
            f"({piping_charge_kg:.3f} + {extra_charge_kg:.3f}) / {max_txt}"
        )
        self._utilization_var.set(_fmt_num(util_pct, digits=1, suffix="%"))

        compliant = getattr(en, "is_compliant", None)
        if compliant is None:
            st_raw = getattr(en, "status", "-")
            self._en378_status_var.set(to_ascii_pl(str(getattr(st_raw, "value", st_raw))))
            self._en378_status_lbl.configure(foreground="#333333")
        elif bool(compliant):
            self._en378_status_var.set("ZGODNY z EN 378-1")
            self._en378_status_lbl.configure(foreground="#1b5e20")
        else:
            self._en378_status_var.set("PRZEKROCZENIE LIMITU EN 378-1")
            self._en378_status_lbl.configure(foreground="#b00020")

        en_note = getattr(en, "note_ascii_pl", "") or "-"
        self._en378_note_var.set(to_ascii_pl(str(en_note)))

        fg = report.fgas
        co2e = getattr(fg, "co2e_tonnes", None)
        cro_req = getattr(fg, "requires_cro_registry", None)
        det_req = getattr(fg, "leak_detection_mandatory", None)
        interval_m = getattr(fg, "leak_check_interval_months", None)
        fg_note = getattr(fg, "note_ascii_pl", "") or "-"

        self._co2e_var.set(_fmt_num(co2e, digits=3, suffix="t CO2e"))
        self._cro_var.set(_fmt_bool(cro_req))
        self._fixed_det_var.set(_fmt_bool(det_req))
        if interval_m is None or interval_m == 0:
            self._interval_var.set("Brak obowiazku okresowego")
        else:
            self._interval_var.set(f"co {int(interval_m)} mies.")
        self._fgas_note_var.set(to_ascii_pl(str(fg_note)))

        issues_list = list(getattr(report, "issues", ()) or ())
        if issues_list:
            formatted_issues: list[str] = []
            for iss in issues_list:
                msg = getattr(iss, "message_ascii_pl", None) or getattr(iss, "message", None)
                if msg:
                    code = getattr(iss, "code", "")
                    prefix = f"[{code}] " if code else "- "
                    formatted_issues.append(to_ascii_pl(f"{prefix}{msg}"))
                else:
                    formatted_issues.append(to_ascii_pl(f"- {iss}"))
            self._issues_var.set("\n".join(formatted_issues))
        else:
            self._issues_var.set("Brak ostrzezen i niezgodnosci.")

        self._highest_ped_var.set(
            f"Najwyzsza kategoria PED strefy: {_fmt_ped(report.highest_ped_category)}"
        )

        existing = self._ped_tree.get_children()
        if existing:
            self._ped_tree.delete(*existing)

        zone = self._get_active_zone()
        edge_labels: dict[str, str] = {}
        if zone is not None:
            raw_edges = getattr(zone, "edges", None)
            if isinstance(raw_edges, dict):
                for eid, eobj in raw_edges.items():
                    lbl = getattr(eobj, "label", None) or getattr(eobj, "name", None) or str(eid)
                    edge_labels[str(eid)] = to_ascii_pl(str(lbl))

        for idx, item in enumerate(report.ped_items):
            eid = str(getattr(item, "item_id", getattr(item, "edge_id", f"edge_{idx}")))
            lbl = (
                getattr(item, "pipe_label", None)
                or getattr(item, "label", None)
                or edge_labels.get(eid, eid)
            )
            dn_mm = getattr(item, "dn_mm", None)
            ps_bar = getattr(item, "ps_bar", None)
            ps_dn = getattr(item, "ps_times_dn", None)
            if ps_dn is None and isinstance(dn_mm, int | float) and isinstance(ps_bar, int | float):
                ps_dn = float(ps_bar) * float(dn_mm)
            ped_cat = getattr(item, "category", None)

            self._ped_tree.insert(
                "",
                "end",
                iid=f"ped_{idx}_{eid}",
                values=(
                    to_ascii_pl(eid),
                    to_ascii_pl(str(lbl)),
                    _fmt_num(dn_mm, digits=1),
                    _fmt_num(ps_bar, digits=2),
                    _fmt_num(ps_dn, digits=1),
                    _fmt_ped(ped_cat),
                ),
            )

    def on_session_updated(self) -> SystemComplianceReport | None:
        zone = self._get_active_zone()
        if zone is not None:
            self._sync_vars_from_zone(zone)
        else:
            self._loaded_zone_id = None
        return self.refresh_compliance()

    def refresh_compliance(self) -> SystemComplianceReport | None:
        zone = self._get_active_zone()
        if zone is None:
            self._zone_header_var.set("Strefa: (brak aktywnej strefy)")
            self._set_form_enabled(False)
            self._clear_verdict_displays(
                "Wybierz lub utworz strefe projektu, aby przeprowadzic ocene normowa."
            )
            return None

        self._set_form_enabled(True)
        if self._loaded_zone_id != zone.zone_id:
            self._sync_vars_from_zone(zone)

        z_name = to_ascii_pl(str(getattr(zone, "name", zone.zone_id)))
        fluid_name = self._resolve_fluid_name(zone)
        self._zone_header_var.set(
            f"Strefa: {z_name} [{zone.zone_id}]  |  Czynnik: {to_ascii_pl(fluid_name or 'BRAK')}"
        )

        if not fluid_name:
            self._clear_verdict_displays(
                "Brak przypisanego czynnika roboczego lub nosnika wtornego w aktywnej strefie."
            )
            return None

        try:
            params_si = self._parse_form_params_si()
        except CompliancePanelError as exc:
            self._clear_verdict_displays(f"Blad parametrow formularza: {exc}", is_error=True)
            return None

        piping_chg, pipes_seq, is_solved = self._extract_calc_piping_data(zone)

        try:
            acc_enum = AccessCategory(params_si.access_category)
            loc_enum = LocationClass(params_si.location_class)
            report = evaluate_system_compliance(
                fluid_name=fluid_name,
                piping_charge_kg=piping_chg,
                equipment_extra_charge_kg=params_si.equipment_extra_charge_kg,
                room_volume_m3=params_si.room_volume_m3,
                access_category=acc_enum,
                location_class=loc_enum,
                is_hermetic=params_si.is_hermetic,
                has_leak_detection=params_si.has_leak_detection,
                has_additional_safety_measures=params_si.has_additional_safety_measures,
                pipes=pipes_seq,
            )
        except (ComplianceError, ValueError) as exc:
            self._clear_verdict_displays(
                f"Blad oceny normowej: {to_ascii_pl(str(exc))}",
                is_error=True,
            )
            return None

        self._populate_report(
            report,
            piping_charge_kg=piping_chg,
            extra_charge_kg=params_si.equipment_extra_charge_kg,
            is_solved=is_solved,
        )
        return report

    def apply_room_params_to_active_zone(self) -> bool:
        zone = self._get_active_zone()
        if zone is None:
            self._clear_verdict_displays(
                "Brak aktywnej strefy - nie mozna zapisac parametrow pomieszczenia.",
                is_error=True,
            )
            return False

        try:
            validated = self._parse_form_params_si()
        except CompliancePanelError as exc:
            self._status_banner_var.set(f"Blad zapisu: {exc}")
            self._banner_lbl.configure(foreground="#b00020")
            return False

        def _mutate_zone(z: ProjectZoneSI) -> ProjectZoneSI:
            return replace(z, engineering=validated)

        try:
            self._session.apply_zone_edit(
                zone.zone_id,
                _mutate_zone,
                "Aktualizacja parametrow normowych pomieszczenia (EN 378 / F-gaz)",
                immediate_calc=False,
            )
        except Exception as exc:  # noqa: BLE001
            self._status_banner_var.set(f"Blad sesji przy zapisie: {to_ascii_pl(str(exc))}")
            self._banner_lbl.configure(foreground="#b00020")
            return False

        updated_zone = self._get_active_zone()
        if updated_zone is not None:
            self._sync_vars_from_zone(updated_zone)
        self.refresh_compliance()

        if self._on_project_mutated is not None:
            self._on_project_mutated()
        return True