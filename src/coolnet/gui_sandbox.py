from __future__ import annotations

import math
import tkinter as tk
from dataclasses import dataclass, replace
from tkinter import messagebox, ttk
from typing import Final

from coolnet.catalog.factory_data import (
    MAT_CU_DHP,
    MAT_CUFE2P_K65,
    MAT_PPR,
    MAT_STEEL_STAINLESS,
)
from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import (
    CatalogError,
    LossModelType,
    PipeSnapshotSI,
    PipeSpecSI,
)
from coolnet.catalog.repository import CatalogRepository
from coolnet.cli.main import (
    format_run_report,
    parse_fitting_token,
    run_result_to_display_dict,
)
from coolnet.core.hydraulics import HydraulicsError
from coolnet.core.pipe_solver import (
    SECANT_PRESSURE_TOL_PA,
    BoundaryStateInputSI,
    CalculationDirection,
    PipeSegmentRunInputSI,
    PipeSegmentRunResultSI,
    PipeSolverError,
    SecondaryFluidSpecSI,
    solve_pipe_segment_si,
)
from coolnet.core.secondary_fluids import (
    SecondaryFluidError,
    SecondaryFluidType,
    glycol_volume_to_mass_fraction,
    mass_flow_from_heat_power_si,
    secondary_fluid_state_si,
)
from coolnet.core.thermo import (
    PhaseRegion,
    ThermoError,
    resolve_fluid,
    saturation_from_pressure_si,
)
from coolnet.core.units import (
    STANDARD_ATMOSPHERE_PA,
    QuantityCategory,
    UnitConversionError,
    from_si,
    pressure_delta_from_si,
    pressure_state_from_si,
    pressure_state_to_si,
    temp_delta_to_si,
    temp_from_si,
    temp_to_si,
    to_si,
)
from coolnet.core.validation import InputValidationError

POPULAR_REFRIGERANTS: Final[tuple[str, ...]] = (
    "R448A",
    "R134a",
    "R404A",
    "R407C",
    "R410A",
    "R449A",
    "R452A",
    "R507A",
    "R290",
    "R600a",
    "R717",
    "R744",
    "R1234yf",
    "R1234ze(E)",
)

_DOMAIN_ERRORS = (
    UnitConversionError,
    InputValidationError,
    ThermoError,
    SecondaryFluidError,
    CatalogError,
    HydraulicsError,
    PipeSolverError,
    ValueError,
)


@dataclass(frozen=True, slots=True)
class GuiCalculationInput:
    medium_kind: str
    fluid_name: str = "R448A"
    glycol_percent: float = 0.0
    glycol_conc_basis: str = "mass"
    pipe_id: str = ""
    p_in: float = 3.5
    p_unit: str = "bar(a)"
    p_atm_pa: float = STANDARD_ATMOSPHERE_PA
    state_mode: str = "superheat"
    state_value: float = 8.0
    length_m: float = 25.0
    elevation_change_m: float = 0.0
    flow_mode: str = "mass"
    flow_value: float = 160.0
    flow_unit: str = "kg/h"
    power_delta_t_k: float = 5.0
    direction: str = "forward"
    fittings: tuple[tuple[str, int], ...] = ()
    out_p_unit: str = "bar(a)"
    out_dp_unit: str = "kPa"


@dataclass(frozen=True, slots=True)
class GuiCalculationOutput:
    ok: bool
    status_level: str
    headline: str
    report_text: str
    result: PipeSegmentRunResultSI | None = None
    pipe_snapshot: PipeSnapshotSI | None = None
    resolved_mass_flow_kg_s: float | None = None
    resolved_glycol_mass_fraction: float | None = None
    freeze_temp_c: float | None = None
    freeze_margin_k: float | None = None
    pipe_volume_l: float | None = None
    fluid_charge_kg: float | None = None
    extra_notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PipeComparisonRow:
    pipe_id: str
    label: str
    inner_diameter_mm: float
    max_pressure_bar: float
    ok: bool
    status_text: str
    v_max_m_s: float | None
    delta_p_tot_display: float | None
    unit_dp_pa_m: float | None
    regime: str


def _pick_pipe_by_diameter(
    repo: CatalogRepository,
    material_id: str,
    target_d_m: float,
    min_p_max_pa: float = 0.0,
) -> str:
    pipes: list[PipeSpecSI] = [
        p for p in repo.list_pipes(material_id=material_id) if p.max_pressure_pa >= min_p_max_pa
    ]
    if not pipes:
        pipes = list(repo.list_pipes(material_id=material_id))
    best = min(pipes, key=lambda p: abs(p.inner_diameter_m - target_d_m))
    return best.pipe_id


def _pick_fitting_id(repo: CatalogRepository, category_hint: str) -> str:
    fittings = repo.list_fittings()
    preferred = [
        f
        for f in fittings
        if category_hint in f.category.lower() and f.model_type is not LossModelType.KV
    ]
    if preferred:
        return preferred[0].fitting_id
    by_cat = [f for f in fittings if category_hint in f.category.lower()]
    return by_cat[0].fitting_id if by_cat else fittings[0].fitting_id


def build_demo_presets(repo: CatalogRepository | None = None) -> dict[str, GuiCalculationInput]:
    cat = CatalogRepository() if repo is None else repo
    elbow_id = _pick_fitting_id(cat, "elbow")
    valve_id = _pick_fitting_id(cat, "valve")
    mpg_mat = MAT_STEEL_STAINLESS if cat.list_pipes(material_id=MAT_STEEL_STAINLESS) else MAT_PPR

    return {
        "Ssanie R448A (zeotrop)": GuiCalculationInput(
            medium_kind="refrigerant",
            fluid_name="R448A",
            pipe_id=_pick_pipe_by_diameter(cat, MAT_CU_DHP, 0.020),
            p_in=3.5,
            p_unit="bar(a)",
            state_mode="superheat",
            state_value=8.0,
            length_m=25.0,
            elevation_change_m=4.0,
            flow_mode="mass",
            flow_value=160.0,
            flow_unit="kg/h",
            fittings=((elbow_id, 4), (valve_id, 1)),
        ),
        "Ciecz R134a (pion -> Flash Gas)": GuiCalculationInput(
            medium_kind="refrigerant",
            fluid_name="R134a",
            pipe_id=_pick_pipe_by_diameter(cat, MAT_CU_DHP, 0.013),
            p_in=10.0,
            p_unit="bar(a)",
            state_mode="subcooling",
            state_value=4.0,
            length_m=20.0,
            elevation_change_m=6.0,
            flow_mode="mass",
            flow_value=250.0,
            flow_unit="kg/h",
            fittings=((elbow_id, 2),),
        ),
        "CO2 Transkrytyczne (K65)": GuiCalculationInput(
            medium_kind="refrigerant",
            fluid_name="R744",
            pipe_id=_pick_pipe_by_diameter(cat, MAT_CUFE2P_K65, 0.014, min_p_max_pa=12_000_000.0),
            p_in=90.0,
            p_unit="bar(a)",
            state_mode="temp",
            state_value=38.0,
            length_m=15.0,
            elevation_change_m=0.0,
            flow_mode="mass",
            flow_value=400.0,
            flow_unit="kg/h",
            fittings=((elbow_id, 3),),
        ),
        "Woda lodowa (50 kW, ΔT=5 K)": GuiCalculationInput(
            medium_kind="water",
            pipe_id=_pick_pipe_by_diameter(cat, MAT_PPR, 0.045),
            p_in=3.0,
            p_unit="bar(g)",
            state_mode="temp",
            state_value=7.0,
            length_m=45.0,
            elevation_change_m=6.0,
            flow_mode="power",
            flow_value=50.0,
            flow_unit="kW",
            power_delta_t_k=5.0,
            fittings=((elbow_id, 4), (valve_id, 1)),
            out_p_unit="bar(g)",
        ),
        "Glikol MPG 35% obj. (-4°C, 35 kW)": GuiCalculationInput(
            medium_kind="MPG",
            glycol_percent=35.0,
            glycol_conc_basis="volume",
            pipe_id=_pick_pipe_by_diameter(cat, mpg_mat, 0.040),
            p_in=2.5,
            p_unit="bar(g)",
            state_mode="temp",
            state_value=-4.0,
            length_m=40.0,
            elevation_change_m=3.0,
            flow_mode="power",
            flow_value=35.0,
            flow_unit="kW",
            power_delta_t_k=5.0,
            fittings=((elbow_id, 4),),
            out_p_unit="bar(g)",
        ),
        "Alarm bezpieczeństwa: Cu + R717": GuiCalculationInput(
            medium_kind="refrigerant",
            fluid_name="R717",
            pipe_id=_pick_pipe_by_diameter(cat, MAT_CU_DHP, 0.020),
            p_in=5.0,
            p_unit="bar(a)",
            state_mode="superheat",
            state_value=8.0,
            length_m=10.0,
            elevation_change_m=0.0,
            flow_mode="mass",
            flow_value=180.0,
            flow_unit="kg/h",
        ),
    }


def _volume_flow_to_si(value: float, unit: str) -> float:
    try:
        return to_si(value, unit, QuantityCategory.VOLUME_FLOW)
    except UnitConversionError:
        if unit.startswith("L/"):
            return to_si(value, unit.lower(), QuantityCategory.VOLUME_FLOW)
        raise


def _resolve_carrier(medium_kind: str) -> SecondaryFluidType:
    if medium_kind == "water":
        return SecondaryFluidType.WATER
    if medium_kind == "MEG":
        return SecondaryFluidType.ETHYLENE_GLYCOL
    if medium_kind == "MPG":
        return SecondaryFluidType.PROPYLENE_GLYCOL
    raise ValueError(f"Nieznany nośnik wtórny: {medium_kind!r}.")


def _build_boundary_si(form: GuiCalculationInput, p_abs_pa: float) -> BoundaryStateInputSI:
    if form.medium_kind != "refrigerant" or form.state_mode == "temp":
        return BoundaryStateInputSI(p_abs_pa=p_abs_pa, t_k=temp_to_si(form.state_value, "°C"))
    if form.state_mode == "superheat":
        return BoundaryStateInputSI(
            p_abs_pa=p_abs_pa, superheat_k=temp_delta_to_si(form.state_value, "K")
        )
    if form.state_mode == "subcooling":
        return BoundaryStateInputSI(
            p_abs_pa=p_abs_pa, subcooling_k=temp_delta_to_si(form.state_value, "K")
        )
    raise ValueError(f"Nieznany tryb stanu termicznego: {form.state_mode!r}.")


def _resolve_fittings(
    repo: CatalogRepository, fittings: tuple[tuple[str, int], ...]
) -> tuple[InstalledFittingSI, ...]:
    items: list[InstalledFittingSI] = []
    for fid, count in fittings:
        parsed_id, parsed_cnt = parse_fitting_token(f"{fid}:{count}")
        items.append(InstalledFittingSI(fitting=repo.snapshot_fitting(parsed_id), count=parsed_cnt))
    return tuple(items)


def _prepare_run_input(
    form: GuiCalculationInput, repo: CatalogRepository
) -> tuple[
    PipeSegmentRunInputSI,
    PipeSnapshotSI,
    float | None,
    float | None,
    float | None,
]:
    if not form.pipe_id:
        raise ValueError("Wybierz rurę z katalogu przed wykonaniem obliczeń.")
    pipe_snap = repo.snapshot_pipe(form.pipe_id)
    p_abs_pa = pressure_state_to_si(form.p_in, form.p_unit, p_atm_pa=form.p_atm_pa)
    boundary = _build_boundary_si(form, p_abs_pa)
    installed = _resolve_fittings(repo, form.fittings)
    direction = CalculationDirection(form.direction)

    glycol_mass_frac: float | None = None
    freeze_temp_c: float | None = None
    freeze_margin_k: float | None = None

    if form.medium_kind in ("water", "MEG", "MPG"):
        carrier = _resolve_carrier(form.medium_kind)
        if carrier is SecondaryFluidType.WATER:
            mass_frac = 0.0
        else:
            conc_raw = form.glycol_percent / 100.0
            if form.glycol_conc_basis == "volume":
                mass_frac = glycol_volume_to_mass_fraction(carrier, conc_raw)
            elif form.glycol_conc_basis == "mass":
                mass_frac = conc_raw
            else:
                raise ValueError(f"Nieznana baza stężenia: {form.glycol_conc_basis!r}.")
        assert boundary.t_k is not None
        sec_state = secondary_fluid_state_si(carrier, p_abs_pa, boundary.t_k, mass_frac)
        glycol_mass_frac = mass_frac
        freeze_temp_c = temp_from_si(sec_state.t_freeze_k, "°C")
        freeze_margin_k = sec_state.freeze_margin_k

        if form.flow_mode == "mass":
            m_dot = to_si(form.flow_value, form.flow_unit, QuantityCategory.MASS_FLOW)
        elif form.flow_mode == "volume":
            m_dot = _volume_flow_to_si(form.flow_value, form.flow_unit) * sec_state.rho_kg_m3
        elif form.flow_mode == "power":
            power_w = to_si(form.flow_value, "kW", QuantityCategory.POWER)
            m_dot = mass_flow_from_heat_power_si(
                power_w, sec_state.cp_j_kg_k, form.power_delta_t_k
            )
        else:
            raise ValueError(f"Nieznany tryb przepływu: {form.flow_mode!r}.")

        run_in = PipeSegmentRunInputSI(
            pipe=pipe_snap,
            length_m=form.length_m,
            mass_flow_kg_s=m_dot,
            boundary=boundary,
            direction=direction,
            secondary_fluid=SecondaryFluidSpecSI(carrier=carrier, mass_fraction=mass_frac),
            elevation_change_m=form.elevation_change_m,
            fittings=installed,
        )
        return run_in, pipe_snap, glycol_mass_frac, freeze_temp_c, freeze_margin_k

    if form.medium_kind != "refrigerant":
        raise ValueError(f"Nieznany rodzaj medium: {form.medium_kind!r}.")

    if form.flow_mode == "power":
        raise ValueError(
            "Tryb mocy cieplnej (kW) dotyczy w Etapie M1 wody i glikoli — bilans mocy parownika "
            "dla czynników chłodniczych zostanie dodany w Etapie M2."
        )
    if form.flow_mode == "mass":
        m_dot = to_si(form.flow_value, form.flow_unit, QuantityCategory.MASS_FLOW)
    elif form.flow_mode == "volume":
        probe = solve_pipe_segment_si(
            PipeSegmentRunInputSI(
                pipe=pipe_snap,
                length_m=0.0,
                mass_flow_kg_s=0.0,
                boundary=boundary,
                direction=CalculationDirection.FORWARD,
                fluid_name=form.fluid_name,
            )
        )
        m_dot = _volume_flow_to_si(form.flow_value, form.flow_unit) * probe.inlet.rho_kg_m3
    else:
        raise ValueError(f"Nieznany tryb przepływu: {form.flow_mode!r}.")

    run_in = PipeSegmentRunInputSI(
        pipe=pipe_snap,
        length_m=form.length_m,
        mass_flow_kg_s=m_dot,
        boundary=boundary,
        direction=direction,
        fluid_name=form.fluid_name,
        elevation_change_m=form.elevation_change_m,
        fittings=installed,
    )
    return run_in, pipe_snap, glycol_mass_frac, freeze_temp_c, freeze_margin_k


def calculate_from_form(
    form: GuiCalculationInput, repo: CatalogRepository | None = None
) -> GuiCalculationOutput:
    cat = CatalogRepository() if repo is None else repo
    try:
        run_in, pipe_snap, glycol_frac, freeze_c, freeze_margin = _prepare_run_input(form, cat)
        res = solve_pipe_segment_si(run_in)
    except _DOMAIN_ERRORS as exc:
        return GuiCalculationOutput(
            ok=False,
            status_level="error",
            headline=f"Błąd [{type(exc).__name__}]",
            report_text=str(exc),
        )

    payload = run_result_to_display_dict(
        res,
        pipe_id=pipe_snap.pipe_id,
        pipe_label=pipe_snap.label,
        inner_diameter_m=pipe_snap.inner_diameter_m,
        length_m=form.length_m,
        elevation_change_m=form.elevation_change_m,
        p_unit=form.out_p_unit,
        dp_unit=form.out_dp_unit,
        t_unit="°C",
        flow_unit="kg/h",
        p_atm_pa=form.p_atm_pa,
    )
    pipe_vol_l = pipe_snap.unit_volume_m3_per_m * form.length_m * 1000.0
    rho_mean = 0.5 * (res.inlet.rho_kg_m3 + res.outlet.rho_kg_m3)
    charge_kg = (pipe_vol_l / 1000.0) * rho_mean

    notes: list[str] = [
        f"Zład rury:     V={pipe_vol_l:.3f} L, masa medium ≈ {charge_kg:.3f} kg",
    ]
    if glycol_frac is not None and freeze_c is not None and freeze_margin is not None:
        notes.append(
            f"Nośnik wtórny: w_g={glycol_frac * 100.0:.2f}% mas., "
            f"T_freeze={freeze_c:.2f} °C, zapas={freeze_margin:.2f} K"
        )
    report = format_run_report(payload) + "\n--- Parametry dodatkowe ---\n" + "\n".join(notes)

    has_warn = len(res.warnings) > 0
    dp_disp = payload["delta_p_tot"]
    headline = (
        f"OSTRZEŻENIA ({len(res.warnings)}) | Δp_tot={dp_disp:+.3f} {form.out_dp_unit}"
        if has_warn
        else f"OK | Δp_tot={dp_disp:+.3f} {form.out_dp_unit} | v_max={res.v_max_m_s:.2f} m/s"
    )
    return GuiCalculationOutput(
        ok=True,
        status_level="warning" if has_warn else "ok",
        headline=headline,
        report_text=report,
        result=res,
        pipe_snapshot=pipe_snap,
        resolved_mass_flow_kg_s=res.mass_flow_kg_s,
        resolved_glycol_mass_fraction=glycol_frac,
        freeze_temp_c=freeze_c,
        freeze_margin_k=freeze_margin,
        pipe_volume_l=pipe_vol_l,
        fluid_charge_kg=charge_kg,
        extra_notes=tuple(notes),
    )


def verify_roundtrip_forward_backward(
    form: GuiCalculationInput, repo: CatalogRepository | None = None
) -> tuple[bool, str]:
    cat = CatalogRepository() if repo is None else repo
    fwd_form = replace(form, direction="forward")
    fwd_out = calculate_from_form(fwd_form, cat)
    if not fwd_out.ok or fwd_out.result is None or fwd_out.pipe_snapshot is None:
        return False, f"Błąd przebiegu FORWARD: {fwd_out.headline} — {fwd_out.report_text}"

    fwd = fwd_out.result
    try:
        installed = _resolve_fittings(cat, form.fittings)
        if form.medium_kind == "refrigerant":
            bwd_input = PipeSegmentRunInputSI(
                pipe=fwd_out.pipe_snapshot,
                length_m=form.length_m,
                mass_flow_kg_s=fwd.mass_flow_kg_s,
                boundary=BoundaryStateInputSI(
                    p_abs_pa=fwd.outlet.p_abs_pa, enthalpy_j_kg=fwd.outlet.h_j_kg
                ),
                direction=CalculationDirection.BACKWARD,
                fluid_name=form.fluid_name,
                elevation_change_m=form.elevation_change_m,
                fittings=installed,
            )
        else:
            carrier = _resolve_carrier(form.medium_kind)
            mass_frac = fwd_out.resolved_glycol_mass_fraction or 0.0
            bwd_input = PipeSegmentRunInputSI(
                pipe=fwd_out.pipe_snapshot,
                length_m=form.length_m,
                mass_flow_kg_s=fwd.mass_flow_kg_s,
                boundary=BoundaryStateInputSI(
                    p_abs_pa=fwd.outlet.p_abs_pa, t_k=fwd.outlet.t_k
                ),
                direction=CalculationDirection.BACKWARD,
                secondary_fluid=SecondaryFluidSpecSI(carrier=carrier, mass_fraction=mass_frac),
                elevation_change_m=form.elevation_change_m,
                fittings=installed,
            )
        bwd = solve_pipe_segment_si(bwd_input)
    except _DOMAIN_ERRORS as exc:
        return False, f"Błąd przebiegu BACKWARD [{type(exc).__name__}]: {exc}"

    err_pa = abs(bwd.inlet.p_abs_pa - fwd.inlet.p_abs_pa)
    ok = err_pa <= SECANT_PRESSURE_TOL_PA
    msg = (
        f"Test pętli FORWARD ↔ BACKWARD: {'ZDANY' if ok else 'NIEZDANY'}\n"
        f"p_in (zadane FORWARD):  {fwd.inlet.p_abs_pa:,.2f} Pa\n"
        f"p_in (odtworzone BWD):  {bwd.inlet.p_abs_pa:,.2f} Pa\n"
        f"Błąd domknięcia:        {err_pa:.5f} Pa (limit <= {SECANT_PRESSURE_TOL_PA:.1f} Pa)\n"
        f"Liczba segmentów N:     {bwd.num_segments}"
    )
    return ok, msg


def compare_material_pipes(
    form: GuiCalculationInput, material_id: str, repo: CatalogRepository | None = None
) -> tuple[PipeComparisonRow, ...]:
    cat = CatalogRepository() if repo is None else repo
    rows: list[PipeComparisonRow] = []
    for pipe in cat.list_pipes(material_id=material_id):
        out = calculate_from_form(replace(form, pipe_id=pipe.pipe_id), cat)
        dw_mm = from_si(pipe.inner_diameter_m, "mm", QuantityCategory.LENGTH)
        p_max_bar = pressure_state_from_si(pipe.max_pressure_pa, "bar(a)")
        if out.ok and out.result is not None:
            res = out.result
            dp_disp = pressure_delta_from_si(res.delta_p_tot_pa, form.out_dp_unit)
            st = "OK" if out.status_level == "ok" else f"WARN ({len(res.warnings)})"
            rows.append(
                PipeComparisonRow(
                    pipe_id=pipe.pipe_id,
                    label=pipe.label,
                    inner_diameter_mm=dw_mm,
                    max_pressure_bar=p_max_bar,
                    ok=True,
                    status_text=st,
                    v_max_m_s=res.v_max_m_s,
                    delta_p_tot_display=dp_disp,
                    unit_dp_pa_m=res.unit_friction_drop_pa_m,
                    regime=res.outlet.regime.value,
                )
            )
        else:
            rows.append(
                PipeComparisonRow(
                    pipe_id=pipe.pipe_id,
                    label=pipe.label,
                    inner_diameter_mm=dw_mm,
                    max_pressure_bar=p_max_bar,
                    ok=False,
                    status_text=out.headline,
                    v_max_m_s=None,
                    delta_p_tot_display=None,
                    unit_dp_pa_m=None,
                    regime="-",
                )
            )
    return tuple(rows)


class CoolnetWorkbenchApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("CoolNet-Py — Warsztat Hydrauliczny Etapu M1")
        self.root.geometry("1360x860")
        self.root.minsize(1100, 720)

        self.repo = CatalogRepository()
        self.presets = build_demo_presets(self.repo)
        self.fittings_cart: list[tuple[str, int]] = []
        self._materials = self.repo.list_materials()
        self._fittings_catalog = self.repo.list_fittings()
        self._last_output: GuiCalculationOutput | None = None
        self._last_form: GuiCalculationInput | None = None
        self._live_job: str | None = None
        self._suspend_live = False

        self._init_vars()
        self._build_layout()
        first_name = next(iter(self.presets))
        self._apply_preset(first_name)

    def _init_vars(self) -> None:
        self.live_var = tk.BooleanVar(value=True)
        self.medium_var = tk.StringVar(value="refrigerant")
        self.fluid_var = tk.StringVar(value="R448A")
        self.glycol_pct_var = tk.DoubleVar(value=35.0)
        self.glycol_basis_var = tk.StringVar(value="mass")
        self.p_in_var = tk.StringVar(value="3.5")
        self.p_unit_var = tk.StringVar(value="bar(a)")
        self.p_atm_var = tk.StringVar(value=f"{STANDARD_ATMOSPHERE_PA:.0f}")
        self.state_mode_var = tk.StringVar(value="superheat")
        self.state_val_var = tk.StringVar(value="8.0")
        self.mat_var = tk.StringVar(value=MAT_CU_DHP)
        self.pipe_var = tk.StringVar(value="")
        self.length_var = tk.DoubleVar(value=25.0)
        self.dz_var = tk.DoubleVar(value=0.0)
        self.flow_mode_var = tk.StringVar(value="mass")
        self.flow_val_var = tk.StringVar(value="160.0")
        self.flow_unit_var = tk.StringVar(value="kg/h")
        self.power_dt_var = tk.StringVar(value="5.0")
        self.dir_var = tk.StringVar(value="forward")
        self.out_p_unit_var = tk.StringVar(value="bar(a)")
        self.out_dp_unit_var = tk.StringVar(value="kPa")
        self.fit_select_var = tk.StringVar(value=self._fittings_catalog[0].fitting_id)
        self.fit_count_var = tk.IntVar(value=1)

        self.sat_info_var = tk.StringVar(value="")
        self.freeze_info_var = tk.StringVar(value="")
        self.pipe_badge_var = tk.StringVar(value="")
        self.kpi_vars: list[tk.StringVar] = [tk.StringVar(value="—") for _ in range(6)]

    def _build_layout(self) -> None:
        top = ttk.Frame(self.root, padding=6)
        top.pack(fill="x")
        preset_box = ttk.LabelFrame(top, text="Scenariusze demo (Etap M1)", padding=4)
        preset_box.pack(side="left", fill="x", expand=True)
        for idx, name in enumerate(self.presets):
            btn = ttk.Button(preset_box, text=name, command=lambda n=name: self._apply_preset(n))
            btn.grid(row=idx // 3, column=idx % 3, padx=3, pady=2, sticky="ew")
        for c in range(3):
            preset_box.columnconfigure(c, weight=1)

        act_box = ttk.LabelFrame(top, text="Akcje", padding=4)
        act_box.pack(side="right", padx=(6, 0), fill="y")
        ttk.Checkbutton(act_box, text="Przeliczaj na żywo", variable=self.live_var).pack(
            anchor="w", pady=1
        )
        ttk.Button(act_box, text="Oblicz odcinek", command=self._run_calculation).pack(
            fill="x", pady=2
        )
        ttk.Button(act_box, text="Test pętli F↔B", command=self._run_roundtrip).pack(
            fill="x", pady=1
        )

        paned = ttk.PanedWindow(self.root, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        left_wrap = ttk.Frame(paned, width=440)
        right_wrap = ttk.Frame(paned)
        paned.add(left_wrap, weight=0)
        paned.add(right_wrap, weight=1)

        self._build_left_panel(left_wrap)
        self._build_right_panel(right_wrap)
        self._bind_live_traces()

    def _build_left_panel(self, parent: ttk.Frame) -> None:
        canvas = tk.Canvas(parent, highlightthickness=0, width=435)
        scroll = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas, padding=4)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        s1 = ttk.LabelFrame(inner, text="1. Medium i parametry termiczne", padding=6)
        s1.pack(fill="x", pady=(0, 6))
        r_row = ttk.Frame(s1)
        r_row.pack(fill="x", pady=2)
        for label, val in (
            ("Czynnik", "refrigerant"),
            ("Woda", "water"),
            ("Glikol MEG", "MEG"),
            ("Glikol MPG", "MPG"),
        ):
            ttk.Radiobutton(
                r_row, text=label, value=val, variable=self.medium_var,
                command=self._on_medium_changed,
            ).pack(side="left", padx=3)

        self.ref_frame = ttk.Frame(s1)
        self.ref_frame.pack(fill="x", pady=2)
        ttk.Label(self.ref_frame, text="Czynnik:").grid(row=0, column=0, sticky="w")
        ttk.Combobox(
            self.ref_frame, textvariable=self.fluid_var, values=POPULAR_REFRIGERANTS, width=16
        ).grid(row=0, column=1, padx=4, sticky="w")
        ttk.Label(self.ref_frame, textvariable=self.sat_info_var, foreground="#2c5282").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(2, 0)
        )

        self.gly_frame = ttk.Frame(s1)
        ttk.Label(self.gly_frame, text="Stężenie [%]:").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.gly_frame, textvariable=self.glycol_pct_var, width=7).grid(
            row=0, column=1, padx=3
        )
        ttk.Scale(
            self.gly_frame, from_=0.0, to=60.0, variable=self.glycol_pct_var, orient="horizontal",
            length=120,
        ).grid(row=0, column=2, padx=3)
        ttk.Radiobutton(
            self.gly_frame, text="% mas.", value="mass", variable=self.glycol_basis_var
        ).grid(row=1, column=0, sticky="w")
        ttk.Radiobutton(
            self.gly_frame, text="% obj. (20°C)", value="volume", variable=self.glycol_basis_var
        ).grid(row=1, column=1, columnspan=2, sticky="w")
        ttk.Label(self.gly_frame, textvariable=self.freeze_info_var, foreground="#2b6cb0").grid(
            row=2, column=0, columnspan=3, sticky="w"
        )

        p_grid = ttk.Frame(s1)
        p_grid.pack(fill="x", pady=(4, 0))
        ttk.Label(p_grid, text="Ciśnienie p:").grid(row=0, column=0, sticky="w")
        ttk.Entry(p_grid, textvariable=self.p_in_var, width=9).grid(row=0, column=1, padx=3)
        ttk.Combobox(
            p_grid, textvariable=self.p_unit_var, values=("bar(a)", "bar(g)"), width=8,
            state="readonly",
        ).grid(row=0, column=2, padx=3)
        ttk.Label(p_grid, text="p_atm [Pa]:").grid(row=0, column=3, sticky="w")
        ttk.Entry(p_grid, textvariable=self.p_atm_var, width=9).grid(row=0, column=4, padx=3)

        ttk.Label(p_grid, text="Stan term.:").grid(row=1, column=0, sticky="w", pady=3)
        self.state_mode_cb = ttk.Combobox(
            p_grid, textvariable=self.state_mode_var,
            values=("temp", "superheat", "subcooling"), width=11, state="readonly",
        )
        self.state_mode_cb.grid(row=1, column=1, columnspan=2, padx=3, sticky="w")
        ttk.Entry(p_grid, textvariable=self.state_val_var, width=9).grid(row=1, column=3, padx=3)
        ttk.Label(p_grid, text="[°C / K]").grid(row=1, column=4, sticky="w")

        s2 = ttk.LabelFrame(inner, text="2. Rura, geometria i przepływ", padding=6)
        s2.pack(fill="x", pady=(0, 6))
        ttk.Label(s2, text="Materiał:").grid(row=0, column=0, sticky="w")
        mat_cb = ttk.Combobox(
            s2, textvariable=self.mat_var,
            values=[m.material_id for m in self._materials], width=28, state="readonly",
        )
        mat_cb.grid(row=0, column=1, columnspan=3, sticky="ew", padx=3, pady=2)
        mat_cb.bind("<<ComboboxSelected>>", lambda _e: self._refresh_pipes_for_material())

        ttk.Label(s2, text="Rura:").grid(row=1, column=0, sticky="w")
        self.pipe_cb = ttk.Combobox(s2, textvariable=self.pipe_var, width=28, state="readonly")
        self.pipe_cb.grid(row=1, column=1, columnspan=3, sticky="ew", padx=3, pady=2)
        self.pipe_cb.bind("<<ComboboxSelected>>", lambda _e: self._update_pipe_badge())
        ttk.Label(s2, textvariable=self.pipe_badge_var, foreground="#2f855a").grid(
            row=2, column=0, columnspan=4, sticky="w", pady=(0, 4)
        )

        ttk.Label(s2, text="Długość rury L [m]:").grid(row=3, column=0, sticky="w")
        ttk.Entry(s2, textvariable=self.length_var, width=8).grid(row=3, column=1, padx=3)
        ttk.Scale(
            s2, from_=1.0, to=200.0, variable=self.length_var, orient="horizontal", length=160
        ).grid(row=3, column=2, columnspan=2, sticky="ew", padx=3)

        ttk.Label(s2, text="Wysokość Δz [m]:").grid(row=4, column=0, sticky="w", pady=2)
        ttk.Entry(s2, textvariable=self.dz_var, width=8).grid(row=4, column=1, padx=3)
        ttk.Scale(
            s2, from_=-30.0, to=30.0, variable=self.dz_var, orient="horizontal", length=160
        ).grid(row=4, column=2, columnspan=2, sticky="ew", padx=3)

        ttk.Label(s2, text="Przepływ:").grid(row=5, column=0, sticky="w", pady=2)
        fmode_cb = ttk.Combobox(
            s2, textvariable=self.flow_mode_var, values=("mass", "volume", "power"),
            width=9, state="readonly",
        )
        fmode_cb.grid(row=5, column=1, padx=3)
        fmode_cb.bind("<<ComboboxSelected>>", lambda _e: self._on_flow_mode_changed())
        ttk.Entry(s2, textvariable=self.flow_val_var, width=9).grid(row=5, column=2, padx=3)
        self.flow_unit_cb = ttk.Combobox(
            s2, textvariable=self.flow_unit_var, values=("kg/h", "kg/s", "g/s"),
            width=8, state="readonly",
        )
        self.flow_unit_cb.grid(row=5, column=3, padx=3)

        ttk.Label(s2, text="ΔT dla mocy [K]:").grid(row=6, column=0, sticky="w", pady=2)
        self.power_dt_entry = ttk.Entry(s2, textvariable=self.power_dt_var, width=8)
        self.power_dt_entry.grid(row=6, column=1, padx=3)
        ttk.Label(s2, text="Kierunek:").grid(row=6, column=2, sticky="e")
        ttk.Combobox(
            s2, textvariable=self.dir_var, values=("forward", "backward"),
            width=10, state="readonly",
        ).grid(row=6, column=3, padx=3)

        ttk.Label(s2, text="Wyjście p / Δp:").grid(row=7, column=0, sticky="w", pady=2)
        ttk.Combobox(
            s2, textvariable=self.out_p_unit_var, values=("bar(a)", "bar(g)"),
            width=9, state="readonly",
        ).grid(row=7, column=1, padx=3)
        ttk.Combobox(
            s2, textvariable=self.out_dp_unit_var, values=("kPa", "bar", "mbar", "Pa"),
            width=9, state="readonly",
        ).grid(row=7, column=2, padx=3)

        s3 = ttk.LabelFrame(inner, text="3. Koszyk armatury miejscowej", padding=6)
        s3.pack(fill="x")
        row_f = ttk.Frame(s3)
        row_f.pack(fill="x", pady=2)
        ttk.Combobox(
            row_f, textvariable=self.fit_select_var,
            values=[f.fitting_id for f in self._fittings_catalog], width=24, state="readonly",
        ).pack(side="left", padx=2)
        ttk.Spinbox(row_f, from_=1, to=50, textvariable=self.fit_count_var, width=4).pack(
            side="left", padx=2
        )
        ttk.Button(row_f, text="+ Dodaj", width=8, command=self._add_fitting).pack(
            side="left", padx=2
        )
        self.cart_list = tk.Listbox(s3, height=4)
        self.cart_list.pack(fill="x", pady=3)
        btn_f = ttk.Frame(s3)
        btn_f.pack(fill="x")
        ttk.Button(btn_f, text="- Usuń zazn.", command=self._remove_fitting).pack(
            side="left", padx=2
        )
        ttk.Button(btn_f, text="Wyczyść", command=self._clear_fittings).pack(side="left", padx=2)

    def _build_right_panel(self, parent: ttk.Frame) -> None:
        self.banner = tk.Label(
            parent, text="Gotowy do obliczeń", font=("Segoe UI", 11, "bold"),
            anchor="w", padx=10, pady=6, bg="#e2e8f0", fg="#1a202c",
        )
        self.banner.pack(fill="x", pady=(0, 6))

        kpi_grid = ttk.Frame(parent)
        kpi_grid.pack(fill="x", pady=(0, 6))
        titles = (
            "Δp całkowite",
            "Δp jednostkowy",
            "v_max / Mach",
            "Re / Reżim",
            "Zład [L] / Masa [kg]",
            "Faza / Zapas krzepnięcia",
        )
        for i, title in enumerate(titles):
            card = ttk.LabelFrame(kpi_grid, text=title, padding=4)
            card.grid(row=i // 3, column=i % 3, sticky="nsew", padx=3, pady=2)
            ttk.Label(card, textvariable=self.kpi_vars[i], font=("Segoe UI", 10, "bold")).pack(
                anchor="w"
            )
        for c in range(3):
            kpi_grid.columnconfigure(c, weight=1)

        nb = ttk.Notebook(parent)
        nb.pack(fill="both", expand=True)

        tab_vis = ttk.Frame(nb, padding=4)
        nb.add(tab_vis, text="Wizualizacja 2D")
        self.profile_canvas = tk.Canvas(tab_vis, height=225, bg="#ffffff", relief="sunken", bd=1)
        self.profile_canvas.pack(fill="both", expand=True, pady=(0, 6))
        self.bars_canvas = tk.Canvas(tab_vis, height=225, bg="#ffffff", relief="sunken", bd=1)
        self.bars_canvas.pack(fill="both", expand=True)
        self.profile_canvas.bind("<Configure>", lambda _e: self._redraw_canvases())
        self.bars_canvas.bind("<Configure>", lambda _e: self._redraw_canvases())

        tab_rep = ttk.Frame(nb, padding=4)
        nb.add(tab_rep, text="Raport tekstowy")
        ttk.Button(tab_rep, text="Kopiuj raport do schowka", command=self._copy_report).pack(
            anchor="e", pady=(0, 4)
        )
        self.report_text = tk.Text(tab_rep, font=("Consolas", 10), wrap="none")
        self.report_text.pack(fill="both", expand=True)

        tab_cmp = ttk.Frame(nb, padding=4)
        nb.add(tab_cmp, text="Porównaj typoszereg")
        cmp_bar = ttk.Frame(tab_cmp)
        cmp_bar.pack(fill="x", pady=(0, 4))
        ttk.Button(cmp_bar, text="Odśwież porównanie", command=self._refresh_comparison).pack(
            side="left"
        )
        ttk.Label(cmp_bar, text="  (Dwuklik na wierszu wybiera rurę w formularzu)").pack(
            side="left"
        )
        cols = ("pipe_id", "label", "dw", "pmax", "status", "vmax", "dptot", "dpunit", "regime")
        self.cmp_tree = ttk.Treeview(tab_cmp, columns=cols, show="headings")
        headers = (
            ("pipe_id", "ID rury", 120),
            ("label", "Oznaczenie", 110),
            ("dw", "d_w [mm]", 72),
            ("pmax", "p_max [bar]", 75),
            ("status", "Status", 145),
            ("vmax", "v_max [m/s]", 80),
            ("dptot", "Δp_tot", 85),
            ("dpunit", "R [Pa/m]", 80),
            ("regime", "Reżim", 85),
        )
        for cid, txt, w in headers:
            self.cmp_tree.heading(cid, text=txt)
            self.cmp_tree.column(cid, width=w, anchor="center")
        self.cmp_tree.pack(fill="both", expand=True)
        self.cmp_tree.bind("<Double-1>", self._on_compare_double_click)

    def _bind_live_traces(self) -> None:
        traced = (
            self.fluid_var, self.glycol_pct_var, self.glycol_basis_var, self.p_in_var,
            self.p_unit_var, self.p_atm_var, self.state_mode_var, self.state_val_var,
            self.pipe_var, self.length_var, self.dz_var, self.flow_val_var,
            self.flow_unit_var, self.power_dt_var, self.dir_var,
            self.out_p_unit_var, self.out_dp_unit_var,
        )
        for var in traced:
            var.trace_add("write", lambda *_a: self._schedule_live())

    def _schedule_live(self) -> None:
        if self._suspend_live or not self.live_var.get():
            return
        if self._live_job is not None:
            self.root.after_cancel(self._live_job)
        self._live_job = self.root.after(180, self._run_calculation)

    def _on_medium_changed(self) -> None:
        kind = self.medium_var.get()
        if kind == "refrigerant":
            self.gly_frame.pack_forget()
            self.ref_frame.pack(fill="x", pady=2)
            self.state_mode_cb.configure(state="readonly")
        else:
            self.ref_frame.pack_forget()
            if kind in ("MEG", "MPG"):
                self.gly_frame.pack(fill="x", pady=2)
            else:
                self.gly_frame.pack_forget()
            self.state_mode_var.set("temp")
            self.state_mode_cb.configure(state="disabled")
        self._schedule_live()

    def _on_flow_mode_changed(self) -> None:
        mode = self.flow_mode_var.get()
        if mode == "mass":
            self.flow_unit_cb.configure(values=("kg/h", "kg/s", "g/s"))
            if self.flow_unit_var.get() not in ("kg/h", "kg/s", "g/s"):
                self.flow_unit_var.set("kg/h")
            self.power_dt_entry.configure(state="disabled")
        elif mode == "volume":
            self.flow_unit_cb.configure(values=("m3/h", "L/min", "L/s"))
            if self.flow_unit_var.get() not in ("m3/h", "L/min", "L/s"):
                self.flow_unit_var.set("m3/h")
            self.power_dt_entry.configure(state="disabled")
        else:
            self.flow_unit_cb.configure(values=("kW",))
            self.flow_unit_var.set("kW")
            self.power_dt_entry.configure(state="normal")
        self._schedule_live()

    def _refresh_pipes_for_material(self, select_pipe_id: str | None = None) -> None:
        pipes = self.repo.list_pipes(material_id=self.mat_var.get())
        ids = [p.pipe_id for p in pipes]
        self.pipe_cb.configure(values=ids)
        if select_pipe_id and select_pipe_id in ids:
            self.pipe_var.set(select_pipe_id)
        elif ids:
            self.pipe_var.set(ids[0])
        self._update_pipe_badge()

    def _update_pipe_badge(self) -> None:
        pid = self.pipe_var.get()
        if not pid:
            return
        try:
            snap = self.repo.snapshot_pipe(pid)
        except CatalogError:
            self.pipe_badge_var.set("")
            return
        dw = from_si(snap.inner_diameter_m, "mm", QuantityCategory.LENGTH)
        pmax = pressure_state_from_si(snap.max_pressure_pa, "bar(a)")
        self.pipe_badge_var.set(
            f"{snap.label} | d_w={dw:.2f} mm | p_max={pmax:.1f} bar(a) | "
            f"k={snap.roughness_m * 1e3:.4f} mm"
        )

    def _add_fitting(self) -> None:
        fid = self.fit_select_var.get()
        cnt = max(1, int(self.fit_count_var.get()))
        self.fittings_cart.append((fid, cnt))
        self._refresh_cart_box()
        self._schedule_live()

    def _remove_fitting(self) -> None:
        sel = self.cart_list.curselection()
        if sel:
            self.fittings_cart.pop(int(sel[0]))
            self._refresh_cart_box()
            self._schedule_live()

    def _clear_fittings(self) -> None:
        self.fittings_cart.clear()
        self._refresh_cart_box()
        self._schedule_live()

    def _refresh_cart_box(self) -> None:
        self.cart_list.delete(0, tk.END)
        for fid, cnt in self.fittings_cart:
            self.cart_list.insert(tk.END, f"{fid} × {cnt}")

    def _apply_preset(self, name: str) -> None:
        preset = self.presets[name]
        self._suspend_live = True
        try:
            self.medium_var.set(preset.medium_kind)
            self.fluid_var.set(preset.fluid_name)
            self.glycol_pct_var.set(preset.glycol_percent)
            self.glycol_basis_var.set(preset.glycol_conc_basis)
            self.p_in_var.set(str(preset.p_in))
            self.p_unit_var.set(preset.p_unit)
            self.p_atm_var.set(f"{preset.p_atm_pa:.0f}")
            self.state_mode_var.set(preset.state_mode)
            self.state_val_var.set(str(preset.state_value))
            pipe_obj = self.repo.get_pipe(preset.pipe_id)
            self.mat_var.set(pipe_obj.material_id)
            self._refresh_pipes_for_material(select_pipe_id=preset.pipe_id)
            self.length_var.set(preset.length_m)
            self.dz_var.set(preset.elevation_change_m)
            self.flow_mode_var.set(preset.flow_mode)
            self.flow_val_var.set(str(preset.flow_value))
            self.flow_unit_var.set(preset.flow_unit)
            self.power_dt_var.set(str(preset.power_delta_t_k))
            self.dir_var.set(preset.direction)
            self.out_p_unit_var.set(preset.out_p_unit)
            self.out_dp_unit_var.set(preset.out_dp_unit)
            self.fittings_cart = list(preset.fittings)
            self._refresh_cart_box()
            self._on_medium_changed()
            self._on_flow_mode_changed()
        finally:
            self._suspend_live = False
        self._run_calculation()

    def _read_form(self) -> GuiCalculationInput:
        return GuiCalculationInput(
            medium_kind=self.medium_var.get(),
            fluid_name=self.fluid_var.get().strip(),
            glycol_percent=float(self.glycol_pct_var.get()),
            glycol_conc_basis=self.glycol_basis_var.get(),
            pipe_id=self.pipe_var.get(),
            p_in=float(self.p_in_var.get().replace(",", ".")),
            p_unit=self.p_unit_var.get(),
            p_atm_pa=float(self.p_atm_var.get().replace(",", ".")),
            state_mode=self.state_mode_var.get(),
            state_value=float(self.state_val_var.get().replace(",", ".")),
            length_m=float(self.length_var.get()),
            elevation_change_m=float(self.dz_var.get()),
            flow_mode=self.flow_mode_var.get(),
            flow_value=float(self.flow_val_var.get().replace(",", ".")),
            flow_unit=self.flow_unit_var.get(),
            power_delta_t_k=float(self.power_dt_var.get().replace(",", ".")),
            direction=self.dir_var.get(),
            fittings=tuple(self.fittings_cart),
            out_p_unit=self.out_p_unit_var.get(),
            out_dp_unit=self.out_dp_unit_var.get(),
        )

    def _update_medium_hints(self, form: GuiCalculationInput, out: GuiCalculationOutput) -> None:
        if form.medium_kind == "refrigerant":
            try:
                p_pa = pressure_state_to_si(form.p_in, form.p_unit, p_atm_pa=form.p_atm_pa)
                meta = resolve_fluid(form.fluid_name)
                if p_pa >= meta.p_crit_pa:
                    self.sat_info_var.set(
                        f"Stan nadkrytyczny (p_crit={meta.p_crit_pa / 1e5:.1f} bar)"
                    )
                else:
                    sat = saturation_from_pressure_si(meta.canonical_name, p_pa)
                    tb = temp_from_si(sat.t_bubble_k, "°C")
                    td = temp_from_si(sat.t_dew_k, "°C")
                    self.sat_info_var.set(
                        f"T_bub={tb:.2f}°C | T_dew={td:.2f}°C | glide={sat.glide_k:.2f} K"
                    )
            except _DOMAIN_ERRORS:
                self.sat_info_var.set("Brak danych nasycenia dla zadanych parametrów")
        elif out.freeze_temp_c is not None and out.resolved_glycol_mass_fraction is not None:
            self.freeze_info_var.set(
                f"w_g={out.resolved_glycol_mass_fraction * 100:.1f}% mas. | "
                f"T_freeze={out.freeze_temp_c:.2f}°C"
            )

    def _run_calculation(self) -> None:
        self._live_job = None
        try:
            form = self._read_form()
        except ValueError as exc:
            out = GuiCalculationOutput(
                ok=False, status_level="error", headline="Błąd [InputFormat]", report_text=str(exc)
            )
            self._render_output(None, out)
            return

        out = calculate_from_form(form, self.repo)
        self._update_medium_hints(form, out)
        self._render_output(form, out)

    def _render_output(
        self, form: GuiCalculationInput | None, out: GuiCalculationOutput
    ) -> None:
        self._last_form = form
        self._last_output = out
        colors = {
            "ok": ("#dff5e3", "#1b5e20"),
            "warning": ("#fff2cc", "#7f5200"),
            "error": ("#fde2e1", "#9b1c1c"),
        }
        bg, fg = colors.get(out.status_level, ("#e2e8f0", "#1a202c"))
        self.banner.configure(text=out.headline, bg=bg, fg=fg)

        self.report_text.delete("1.0", tk.END)
        self.report_text.insert("1.0", out.report_text)

        if out.ok and out.result is not None and form is not None:
            res = out.result
            dp_tot = pressure_delta_from_si(res.delta_p_tot_pa, form.out_dp_unit)
            mach_s = "-" if res.mach_max is None else f"Ma {res.mach_max:.3f}"
            phase_s = (
                f"Zapas {out.freeze_margin_k:.1f} K"
                if out.freeze_margin_k is not None
                else (res.outlet.phase.value if res.outlet.phase else "ciecz")
            )
            vals = (
                f"{dp_tot:+.3f} {form.out_dp_unit} (N={res.num_segments})",
                f"{res.unit_friction_drop_pa_m:.1f} Pa/m",
                f"{res.v_max_m_s:.2f} m/s | {mach_s}",
                f"Re {res.outlet.reynolds:,.0f} | {res.outlet.regime.value}",
                f"{out.pipe_volume_l or 0.0:.2f} L | {out.fluid_charge_kg or 0.0:.2f} kg",
                phase_s,
            )
            for var, txt in zip(self.kpi_vars, vals, strict=True):
                var.set(txt)
        else:
            for var in self.kpi_vars:
                var.set("—")
        self._redraw_canvases()

    def _redraw_canvases(self) -> None:
        self._draw_profile_canvas()
        self._draw_bars_canvas()

    def _draw_profile_canvas(self) -> None:
        c = self.profile_canvas
        c.delete("all")
        w = max(320, c.winfo_width())
        h = max(180, c.winfo_height())
        c.create_text(10, 12, text="Profil rurociągu (L, Δz, armatura)", anchor="w",
                      font=("Segoe UI", 9, "bold"), fill="#2d3748")
        if self._last_output is None or self._last_form is None:
            return
        form, out = self._last_form, self._last_output
        x1, x2 = 95.0, w - 95.0
        mid_y = h * 0.55
        max_dy = h * 0.25
        denom = abs(form.elevation_change_m) if abs(form.elevation_change_m) > 15.0 else 15.0
        ratio = max(-1.0, min(1.0, form.elevation_change_m / max(1.0, denom)))
        y1 = mid_y + max_dy * ratio * 0.5
        y2 = mid_y - max_dy * ratio * 0.5

        color = "#c53030"
        if out.ok and out.result is not None:
            ph = out.result.outlet.phase
            if ph is PhaseRegion.SUPERCRITICAL:
                color = "#6b46c1"
            elif ph in (PhaseRegion.SATURATED_VAPOR, PhaseRegion.SUPERHEATED_VAPOR):
                color = "#dd6b20"
            elif ph in (PhaseRegion.SUBCOOLED_LIQUID, PhaseRegion.SATURATED_LIQUID):
                color = "#2b6cb0"
            else:
                color = "#0987a0"

        c.create_line(x1, y1, x2, y2, width=10, fill=color, capstyle="round")
        mx, my = 0.5 * (x1 + x2), 0.5 * (y1 + y2)
        c.create_line(x1, y1, mx, my, width=2, fill="#ffffff", arrow="last")
        total_fit = sum(cnt for _, cnt in form.fittings)
        for idx in range(min(total_fit, 8)):
            t = (idx + 1) / (min(total_fit, 8) + 1)
            fx, fy = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
            c.create_oval(fx - 4, fy - 4, fx + 4, fy + 4, fill="#ecc94b", outline="#744210")

        summary_txt = (
            f"L={form.length_m:.1f} m | Δz={form.elevation_change_m:+.1f} m "
            f"| armatura: {total_fit} szt."
        )
        c.create_text(mx, h - 14, text=summary_txt, fill="#4a5568", font=("Segoe UI", 9))
        if out.ok and out.result is not None:
            res = out.result
            p_in = pressure_state_from_si(res.inlet.p_abs_pa, form.out_p_unit, form.p_atm_pa)
            p_out = pressure_state_from_si(res.outlet.p_abs_pa, form.out_p_unit, form.p_atm_pa)
            t_in = temp_from_si(res.inlet.t_k, "°C")
            t_out = temp_from_si(res.outlet.t_k, "°C")
            c.create_text(12, y1, anchor="w", font=("Consolas", 8),
                          text=f"WLOT\n{p_in:.2f} {form.out_p_unit}\n{t_in:.1f}°C\n"
                          f"{res.inlet.velocity_m_s:.2f} m/s")
            c.create_text(w - 12, y2, anchor="e", font=("Consolas", 8),
                          text=f"WYLOT\n{p_out:.2f} {form.out_p_unit}\n{t_out:.1f}°C\n"
                          f"{res.outlet.velocity_m_s:.2f} m/s")
        else:
            c.create_text(mx, 36, text=out.headline, fill="#c53030", font=("Segoe UI", 9, "bold"))

    def _draw_bars_canvas(self) -> None:
        c = self.bars_canvas
        c.delete("all")
        w = max(320, c.winfo_width())
        h = max(180, c.winfo_height())
        if self._last_output is None or self._last_form is None:
            return
        form, out = self._last_form, self._last_output
        c.create_text(10, 12, text=f"Bilans spadków ciśnienia [{form.out_dp_unit}]", anchor="w",
                      font=("Segoe UI", 9, "bold"), fill="#2d3748")
        if not out.ok or out.result is None:
            c.create_text(w * 0.5, h * 0.5, text="Brak bilansu (błąd obliczeń)", fill="#9b1c1c")
            return
        res = out.result
        items = (
            ("Liniowy Δp_lin", pressure_delta_from_si(res.delta_p_lin_pa, form.out_dp_unit),
             "#3182ce"),
            ("Miejscowy Δp_loc", pressure_delta_from_si(res.delta_p_loc_pa, form.out_dp_unit),
             "#d69e2e"),
            ("Hydrostat. Δp_stat", pressure_delta_from_si(res.delta_p_stat_pa, form.out_dp_unit),
             "#38a169"),
            ("Przyspiesz. Δp_acc", pressure_delta_from_si(res.delta_p_acc_pa, form.out_dp_unit),
             "#805ad5"),
        )
        max_abs = max([abs(v) for _, v, _ in items] + [1e-9])
        has_neg = any(v < 0.0 for _, v, _ in items)
        x_left, x_right = 145.0, w - 95.0
        zero_x = (x_left + x_right) * 0.5 if has_neg else x_left
        scale = ((x_right - x_left) * (0.46 if has_neg else 0.92)) / max_abs
        c.create_line(zero_x, 28, zero_x, h - 18, fill="#a0aec0", dash=(3, 2))

        step = (h - 48) / len(items)
        for idx, (label, val, col) in enumerate(items):
            y = 36 + idx * step
            c.create_text(10, y + 10, text=label, anchor="w", font=("Segoe UI", 9), fill="#2d3748")
            x_end = zero_x + val * scale
            if not math.isfinite(x_end):
                x_end = zero_x
            c.create_rectangle(
                min(zero_x, x_end), y + 2, max(zero_x, x_end), y + 20, fill=col, outline=""
            )
            txt_x = max(zero_x, x_end) + 6 if val >= 0 else min(zero_x, x_end) - 6
            anch = "w" if val >= 0 else "e"
            c.create_text(txt_x, y + 11, text=f"{val:+.3f}", anchor=anch, font=("Consolas", 8))

    def _run_roundtrip(self) -> None:
        try:
            form = self._read_form()
        except ValueError as exc:
            messagebox.showerror("Błąd danych", str(exc))
            return
        ok, msg = verify_roundtrip_forward_backward(form, self.repo)
        if ok:
            messagebox.showinfo("Weryfikacja F ↔ B", msg)
        else:
            messagebox.showwarning("Weryfikacja F ↔ B", msg)

    def _copy_report(self) -> None:
        txt = self.report_text.get("1.0", tk.END).strip()
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)

    def _refresh_comparison(self) -> None:
        for item in self.cmp_tree.get_children():
            self.cmp_tree.delete(item)
        try:
            form = self._read_form()
        except ValueError as exc:
            messagebox.showerror("Błąd danych", str(exc))
            return
        rows = compare_material_pipes(form, self.mat_var.get(), self.repo)
        for row in rows:
            self.cmp_tree.insert(
                "",
                tk.END,
                values=(
                    row.pipe_id,
                    row.label,
                    f"{row.inner_diameter_mm:.2f}",
                    f"{row.max_pressure_bar:.1f}",
                    row.status_text,
                    "—" if row.v_max_m_s is None else f"{row.v_max_m_s:.2f}",
                    "—"
                    if row.delta_p_tot_display is None
                    else f"{row.delta_p_tot_display:+.3f} {form.out_dp_unit}",
                    "—" if row.unit_dp_pa_m is None else f"{row.unit_dp_pa_m:.1f}",
                    row.regime,
                ),
            )

    def _on_compare_double_click(self, _event: tk.Event[ttk.Treeview]) -> None:
        sel = self.cmp_tree.selection()
        if not sel:
            return
        values = self.cmp_tree.item(sel[0], "values")
        if values:
            self.pipe_var.set(str(values[0]))
            self._update_pipe_badge()
            self._run_calculation()


def launch_gui() -> None:
    root = tk.Tk()
    CoolnetWorkbenchApp(root)
    root.mainloop()


if __name__ == "__main__":
    launch_gui()