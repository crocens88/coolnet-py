from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Final

from coolnet.catalog.factory_data import MAT_CU_DHP, MAT_PPR, MAT_STEEL_STAINLESS
from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import CatalogError, LossModelType, PipeSnapshotSI, PipeSpecSI
from coolnet.catalog.repository import CatalogRepository
from coolnet.cli.main import format_run_report, parse_fitting_token, run_result_to_display_dict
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
from coolnet.core.thermo import ThermoError, resolve_fluid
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
    "R448A", "R134a", "R404A", "R407C", "R410A", "R449A", "R452A",
    "R507A", "R290", "R600a", "R1234yf", "R1234ze(E)",
)
_DISABLED_PHASE2_FLUIDS: Final[frozenset[str]] = frozenset({"R744", "R717"})
_DOMAIN_ERRORS = (
    UnitConversionError, InputValidationError, ThermoError, SecondaryFluidError,
    CatalogError, HydraulicsError, PipeSolverError, ValueError,
)
_CARRIERS = {
    "water": SecondaryFluidType.WATER,
    "MEG": SecondaryFluidType.ETHYLENE_GLYCOL,
    "MPG": SecondaryFluidType.PROPYLENE_GLYCOL,
}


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


def build_demo_presets(repo: CatalogRepository | None = None) -> dict[str, GuiCalculationInput]:
    cat = CatalogRepository() if repo is None else repo
    fits = cat.list_fittings()

    def _pipe(mat: str, d_m: float, min_p: float = 0.0) -> str:
        all_p: list[PipeSpecSI] = list(cat.list_pipes(material_id=mat))
        cand = [p for p in all_p if p.max_pressure_pa >= min_p] or all_p
        return min(cand, key=lambda p: abs(p.inner_diameter_m - d_m)).pipe_id

    def _fit(hint: str) -> str:
        pref = [f for f in fits if hint in f.category.lower() and f.model_type != LossModelType.KV]
        return (pref or [f for f in fits if hint in f.category.lower()] or list(fits))[0].fitting_id

    el, vl = _fit("elbow"), _fit("valve")
    mpg_mat = MAT_STEEL_STAINLESS if cat.list_pipes(material_id=MAT_STEEL_STAINLESS) else MAT_PPR
    cu20, cu13 = _pipe(MAT_CU_DHP, 0.020), _pipe(MAT_CU_DHP, 0.013)
    return {
        "Ssanie R448A (zeotrop)": GuiCalculationInput(
            "refrigerant", "R448A", pipe_id=cu20, p_in=3.5, state_mode="superheat",
            state_value=8.0, length_m=25.0, elevation_change_m=4.0, flow_value=160.0,
            fittings=((el, 4), (vl, 1)),
        ),
        "Ciecz R134a (pion -> Flash Gas)": GuiCalculationInput(
            "refrigerant", "R134a", pipe_id=cu13, p_in=10.0, state_mode="subcooling",
            state_value=4.0, length_m=20.0, elevation_change_m=6.0, flow_value=250.0,
            fittings=((el, 2),),
        ),
        "Tłoczenie R410A (wysokie ciśn.)": GuiCalculationInput(
            "refrigerant", "R410A", pipe_id=cu13, p_in=26.0, state_mode="temp",
            state_value=75.0, length_m=15.0, elevation_change_m=3.0, flow_value=220.0,
            fittings=((el, 3),),
        ),
        "Woda lodowa (50 kW, ΔT=5 K)": GuiCalculationInput(
            "water", pipe_id=_pipe(MAT_PPR, 0.045), p_in=3.0, p_unit="bar(g)", state_mode="temp",
            state_value=7.0, length_m=45.0, elevation_change_m=6.0, flow_mode="power",
            flow_value=50.0, flow_unit="kW", fittings=((el, 4), (vl, 1)), out_p_unit="bar(g)",
        ),
        "Glikol MPG 35% obj. (-4°C, 35 kW)": GuiCalculationInput(
            "MPG", glycol_percent=35.0, glycol_conc_basis="volume",
            pipe_id=_pipe(mpg_mat, 0.040), p_in=2.5, p_unit="bar(g)", state_mode="temp",
            state_value=-4.0, length_m=40.0, elevation_change_m=3.0, flow_mode="power",
            flow_value=35.0, flow_unit="kW", fittings=((el, 4),), out_p_unit="bar(g)",
        ),
    }


def _build_boundary_si(form: GuiCalculationInput, p_pa: float) -> BoundaryStateInputSI:
    if form.medium_kind != "refrigerant" or form.state_mode == "temp":
        return BoundaryStateInputSI(p_abs_pa=p_pa, t_k=temp_to_si(form.state_value, "°C"))
    dt_k = temp_delta_to_si(form.state_value, "K")
    if form.state_mode == "superheat":
        return BoundaryStateInputSI(p_abs_pa=p_pa, superheat_k=dt_k)
    if form.state_mode == "subcooling":
        return BoundaryStateInputSI(p_abs_pa=p_pa, subcooling_k=dt_k)
    raise ValueError(f"Unknown thermal state mode: {form.state_mode!r}.")


def _resolve_fittings(
    repo: CatalogRepository, fittings: tuple[tuple[str, int], ...]
) -> tuple[InstalledFittingSI, ...]:
    return tuple(
        InstalledFittingSI(fitting=repo.snapshot_fitting(pid), count=cnt)
        for fid, count in fittings
        for pid, cnt in (parse_fitting_token(f"{fid}:{count}"),)
    )


def _prepare_run_input(
    form: GuiCalculationInput, repo: CatalogRepository
) -> tuple[PipeSegmentRunInputSI, PipeSnapshotSI, float | None, float | None, float | None]:
    if not form.pipe_id:
        raise ValueError("Select a catalog pipe before running calculation.")
    snap = repo.snapshot_pipe(form.pipe_id)
    p_pa = pressure_state_to_si(form.p_in, form.p_unit, p_atm_pa=form.p_atm_pa)
    bnd, fits = _build_boundary_si(form, p_pa), _resolve_fittings(repo, form.fittings)
    v_unit = form.flow_unit.lower() if form.flow_unit.startswith("L/") else form.flow_unit

    if form.medium_kind in _CARRIERS:
        carrier = _CARRIERS[form.medium_kind]
        if carrier is SecondaryFluidType.WATER:
            w_g = 0.0
        elif form.glycol_conc_basis == "volume":
            w_g = glycol_volume_to_mass_fraction(carrier, form.glycol_percent / 100.0)
        elif form.glycol_conc_basis == "mass":
            w_g = form.glycol_percent / 100.0
        else:
            raise ValueError(f"Unknown concentration basis: {form.glycol_conc_basis!r}.")
        assert bnd.t_k is not None
        sec = secondary_fluid_state_si(carrier, p_pa, bnd.t_k, w_g)
        if form.flow_mode == "mass":
            m_dot = to_si(form.flow_value, form.flow_unit, QuantityCategory.MASS_FLOW)
        elif form.flow_mode == "volume":
            m_dot = to_si(form.flow_value, v_unit, QuantityCategory.VOLUME_FLOW) * sec.rho_kg_m3
        elif form.flow_mode == "power":
            q_w = to_si(form.flow_value, "kW", QuantityCategory.POWER)
            m_dot = mass_flow_from_heat_power_si(q_w, sec.cp_j_kg_k, form.power_delta_t_k)
        else:
            raise ValueError(f"Unknown flow mode: {form.flow_mode!r}.")
        sec_spec, fluid_name = SecondaryFluidSpecSI(carrier=carrier, mass_fraction=w_g), None
        meta = (w_g, temp_from_si(sec.t_freeze_k, "°C"), sec.freeze_margin_k)
    elif form.medium_kind == "refrigerant":
        if resolve_fluid(form.fluid_name).canonical_name in _DISABLED_PHASE2_FLUIDS:
            raise ValueError(
                "Czynniki R744 (CO2) i R717 (NH3) sa wylaczone w Fazie 2 "
                "(tylko obiegi podkrytyczne HFC/HFO/HC)."
            )
        if form.flow_mode == "power":
            raise ValueError("Power flow mode (kW) applies only to secondary fluids.")
        if form.flow_mode == "mass":
            m_dot = to_si(form.flow_value, form.flow_unit, QuantityCategory.MASS_FLOW)
        elif form.flow_mode == "volume":
            probe = solve_pipe_segment_si(PipeSegmentRunInputSI(
                pipe=snap, length_m=0.0, mass_flow_kg_s=0.0, boundary=bnd,
                direction=CalculationDirection.FORWARD, fluid_name=form.fluid_name,
            ))
            q_vol = to_si(form.flow_value, v_unit, QuantityCategory.VOLUME_FLOW)
            m_dot = q_vol * probe.inlet.rho_kg_m3
        else:
            raise ValueError(f"Unknown flow mode: {form.flow_mode!r}.")
        sec_spec, fluid_name, meta = None, form.fluid_name, (None, None, None)
    else:
        raise ValueError(f"Unknown medium kind: {form.medium_kind!r}.")

    run_in = PipeSegmentRunInputSI(
        pipe=snap, length_m=form.length_m, mass_flow_kg_s=m_dot, boundary=bnd,
        direction=CalculationDirection(form.direction), fluid_name=fluid_name,
        secondary_fluid=sec_spec, elevation_change_m=form.elevation_change_m, fittings=fits,
    )
    return run_in, snap, meta[0], meta[1], meta[2]


def calculate_from_form(
    form: GuiCalculationInput, repo: CatalogRepository | None = None
) -> GuiCalculationOutput:
    cat = CatalogRepository() if repo is None else repo
    try:
        run_in, snap, w_g, freeze_c, margin_k = _prepare_run_input(form, cat)
        res = solve_pipe_segment_si(run_in)
    except _DOMAIN_ERRORS as exc:
        return GuiCalculationOutput(False, "error", f"Błąd [{type(exc).__name__}]", str(exc))
    payload = run_result_to_display_dict(
        res, pipe_id=snap.pipe_id, pipe_label=snap.label, inner_diameter_m=snap.inner_diameter_m,
        length_m=form.length_m, elevation_change_m=form.elevation_change_m,
        p_unit=form.out_p_unit, dp_unit=form.out_dp_unit, t_unit="°C", flow_unit="kg/h",
        p_atm_pa=form.p_atm_pa,
    )
    vol_l = snap.unit_volume_m3_per_m * form.length_m * 1000.0
    charge_kg = (vol_l / 1000.0) * 0.5 * (res.inlet.rho_kg_m3 + res.outlet.rho_kg_m3)
    notes = [f"Zład rury:     V={vol_l:.3f} L, masa medium ≈ {charge_kg:.3f} kg"]
    if w_g is not None and freeze_c is not None and margin_k is not None:
        notes.append(
            f"Nośnik wtórny: w_g={w_g * 100.0:.2f}% mas., "
            f"T_freeze={freeze_c:.2f} °C, zapas={margin_k:.2f} K"
        )
    report = format_run_report(payload) + "\n--- Parametry dodatkowe ---\n" + "\n".join(notes)
    has_warn, dp_disp = len(res.warnings) > 0, payload["delta_p_tot"]
    headline = (
        f"OSTRZEŻENIA ({len(res.warnings)}) | Δp_tot={dp_disp:+.3f} {form.out_dp_unit}"
        if has_warn
        else f"OK | Δp_tot={dp_disp:+.3f} {form.out_dp_unit} | v_max={res.v_max_m_s:.2f} m/s"
    )
    return GuiCalculationOutput(
        True, "warning" if has_warn else "ok", headline, report, res, snap, res.mass_flow_kg_s,
        w_g, freeze_c, margin_k, vol_l, charge_kg, tuple(notes),
    )


def verify_roundtrip_forward_backward(
    form: GuiCalculationInput, repo: CatalogRepository | None = None
) -> tuple[bool, str]:
    cat = CatalogRepository() if repo is None else repo
    fwd_out = calculate_from_form(replace(form, direction="forward"), cat)
    if not fwd_out.ok or fwd_out.result is None or fwd_out.pipe_snapshot is None:
        return False, f"Błąd przebiegu FORWARD: {fwd_out.headline} — {fwd_out.report_text}"
    fwd, is_ref = fwd_out.result, form.medium_kind == "refrigerant"
    try:
        bnd = (
            BoundaryStateInputSI(p_abs_pa=fwd.outlet.p_abs_pa, enthalpy_j_kg=fwd.outlet.h_j_kg)
            if is_ref
            else BoundaryStateInputSI(p_abs_pa=fwd.outlet.p_abs_pa, t_k=fwd.outlet.t_k)
        )
        sec = None if is_ref else SecondaryFluidSpecSI(
            _CARRIERS[form.medium_kind], fwd_out.resolved_glycol_mass_fraction or 0.0
        )
        fits = _resolve_fittings(cat, form.fittings)
        bwd = solve_pipe_segment_si(PipeSegmentRunInputSI(
            pipe=fwd_out.pipe_snapshot, length_m=form.length_m, mass_flow_kg_s=fwd.mass_flow_kg_s,
            boundary=bnd, direction=CalculationDirection.BACKWARD,
            fluid_name=form.fluid_name if is_ref else None, secondary_fluid=sec,
            elevation_change_m=form.elevation_change_m, fittings=fits,
        ))
    except _DOMAIN_ERRORS as exc:
        return False, f"Błąd przebiegu BACKWARD [{type(exc).__name__}]: {exc}"
    err_pa = abs(bwd.inlet.p_abs_pa - fwd.inlet.p_abs_pa)
    ok = err_pa <= SECANT_PRESSURE_TOL_PA
    return ok, (
        f"Test pętli FORWARD ↔ BACKWARD: {'ZDANY' if ok else 'NIEZDANY'}\n"
        f"p_in (zadane FORWARD):  {fwd.inlet.p_abs_pa:,.2f} Pa\n"
        f"p_in (odtworzone BWD):  {bwd.inlet.p_abs_pa:,.2f} Pa\n"
        f"Błąd domknięcia:        {err_pa:.5f} Pa (limit <= {SECANT_PRESSURE_TOL_PA:.1f} Pa)\n"
        f"Liczba segmentów N:     {bwd.num_segments}"
    )


def compare_material_pipes(
    form: GuiCalculationInput, material_id: str, repo: CatalogRepository | None = None
) -> tuple[PipeComparisonRow, ...]:
    cat = CatalogRepository() if repo is None else repo
    rows: list[PipeComparisonRow] = []
    for pipe in cat.list_pipes(material_id=material_id):
        out = calculate_from_form(replace(form, pipe_id=pipe.pipe_id), cat)
        dw = from_si(pipe.inner_diameter_m, "mm", QuantityCategory.LENGTH)
        pmax = pressure_state_from_si(pipe.max_pressure_pa, "bar(a)")
        if out.ok and out.result is not None:
            r = out.result
            st = "OK" if out.status_level == "ok" else f"WARN ({len(r.warnings)})"
            dp_d = pressure_delta_from_si(r.delta_p_tot_pa, form.out_dp_unit)
            row = PipeComparisonRow(
                pipe.pipe_id, pipe.label, dw, pmax, True, st,
                r.v_max_m_s, dp_d, r.unit_friction_drop_pa_m, r.outlet.regime.value,
            )
        else:
            row = PipeComparisonRow(
                pipe.pipe_id, pipe.label, dw, pmax, False, out.headline, None, None, None, "-"
            )
        rows.append(row)
    return tuple(rows)
