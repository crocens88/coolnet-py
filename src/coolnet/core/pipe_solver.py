from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING, Any, Final

from coolnet.catalog.losses import InstalledFittingSI, evaluate_local_losses_si
from coolnet.catalog.models import (
    PipeSnapshotSI,
    check_material_compatibility,
    check_pipe_pressure_limit,
)
from coolnet.core.hydraulics import (
    AreaChangeSpecSI,
    FlowRegime,
    HydraulicsError,
    PressureChokingError,
    compute_kinematics_si,
    evaluate_elementary_segment_si,
)
from coolnet.core.secondary_fluids import (
    SecondaryFluidError,
    SecondaryFluidType,
    resolve_secondary_fluid_type,
    secondary_fluid_state_si,
)
from coolnet.core.thermo import (
    FluidMetadata,
    FluidStateSI,
    PhaseRegion,
    ThermoError,
    _get_state,
    resolve_fluid,
    saturation_from_pressure_si,
    state_from_p_subcooling_si,
    state_from_p_superheat_si,
    state_from_ph_si,
    state_from_pt_si,
)
from coolnet.core.validation import (
    P_ABS_MAX_PA,
    PIPE_LENGTH_WARN_LIMIT_M,
    REL_ROUGHNESS_WARN_LIMIT,
    ValidationIssue,
    ValidationSeverity,
    normalize_mass_flow_si,
    validate_thermo_bounds_si,
)

# [FIX] Eager import of CoolProp.CoolProp in pipe_solver loaded CoolProp into sys.modules
# whenever coolnet.project.models imported SecondaryFluidSpecSI. A module-local lazy proxy
# defers importing CoolProp.CoolProp until first runtime use without adding cross-module
# coolnet imports. Static typing in TYPE_CHECKING and public contracts remain intact.
if TYPE_CHECKING:
    import CoolProp.CoolProp as CP
else:

    class _LazyCoolPropProxy:
        """Leniwe proxy opoznionej inicjalizacji CoolProp.CoolProp do pierwszego uzycia."""

        __slots__ = ("_module",)

        def __init__(self) -> None:
            self._module: ModuleType | None = None

        def __getattr__(self, name: str) -> Any:
            if self._module is None:
                self._module = import_module("CoolProp.CoolProp")
            return getattr(self._module, name)

    CP = _LazyCoolPropProxy()

DISCRETIZATION_REL_DP_THRESHOLD: Final[float] = 0.02
DISCRETIZATION_STEP_REL_DP: Final[float] = 0.01
MIN_GAS_SEGMENTS: Final[int] = 5
MAX_GAS_SEGMENTS: Final[int] = 100
MACH_CHOKING_LIMIT: Final[float] = 0.8
SECANT_PRESSURE_TOL_PA: Final[float] = 0.1
SECANT_MAX_ITER: Final[int] = 40
FLASH_GAS_ENTHALPY_TOL_J_KG: Final[float] = 1e-2

_COMPRESSIBLE_PHASES: Final[frozenset[PhaseRegion]] = frozenset(
    {PhaseRegion.SATURATED_VAPOR, PhaseRegion.SUPERHEATED_VAPOR, PhaseRegion.SUPERCRITICAL}
)
_BOILING_ERROR_TOKENS: Final[tuple[str, ...]] = ("boil", "wrzen", "vapor", "parow")


class PipeSolverError(HydraulicsError):
    """Bazowy wyjątek błędów solvera pojedynczego odcinka rurociągu."""


class FlashGasError(PipeSolverError):
    """Wyjątek wtórnego odparowania cieczy (flash gas) lub wrzenia nośnika."""


class AcousticChokingError(PipeSolverError):
    """Wyjątek zdławienia akustycznego (Ma > 0.8) lub braku zbieżności dla gazu."""


class CalculationDirection(StrEnum):
    FORWARD = "forward"
    BACKWARD = "backward"


def _require_finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PipeSolverError(f"{name} must be a real number, got {type(value).__name__}.")
    result = float(value)
    if not math.isfinite(result):
        raise PipeSolverError(f"{name} must be finite, got {value!r}.")
    return result


@dataclass(frozen=True, slots=True)
class SecondaryFluidSpecSI:
    carrier: SecondaryFluidType | str
    mass_fraction: float = 0.0


@dataclass(frozen=True, slots=True)
class BoundaryStateInputSI:
    p_abs_pa: float
    t_k: float | None = None
    enthalpy_j_kg: float | None = None
    superheat_k: float | None = None
    subcooling_k: float | None = None

    def __post_init__(self) -> None:
        _require_finite(self.p_abs_pa, "p_abs_pa")
        specs = (
            ("t_k", self.t_k),
            ("enthalpy_j_kg", self.enthalpy_j_kg),
            ("superheat_k", self.superheat_k),
            ("subcooling_k", self.subcooling_k),
        )
        provided = [(k, v) for k, v in specs if v is not None]
        if len(provided) != 1:
            raise PipeSolverError(
                "Exactly one of (t_k, enthalpy_j_kg, superheat_k, subcooling_k) must be provided."
            )
        _require_finite(provided[0][1], provided[0][0])


@dataclass(frozen=True, slots=True)
class EndpointStateSI:
    p_abs_pa: float
    t_k: float
    rho_kg_m3: float
    mu_pa_s: float
    h_j_kg: float
    phase: PhaseRegion | None
    velocity_m_s: float
    reynolds: float
    regime: FlowRegime
    mach_number: float | None


@dataclass(frozen=True, slots=True)
class PipeSegmentRunInputSI:
    pipe: PipeSnapshotSI
    length_m: float
    mass_flow_kg_s: float
    boundary: BoundaryStateInputSI
    direction: CalculationDirection = CalculationDirection.FORWARD
    fluid_name: str | None = None
    secondary_fluid: SecondaryFluidSpecSI | None = None
    elevation_change_m: float = 0.0
    fittings: tuple[InstalledFittingSI, ...] = ()
    area_changes: tuple[AreaChangeSpecSI, ...] = ()
    zeta_extra: float = 0.0

    def __post_init__(self) -> None:
        if _require_finite(self.length_m, "length_m") < 0.0:
            raise PipeSolverError("length_m must be >= 0.")
        if _require_finite(self.mass_flow_kg_s, "mass_flow_kg_s") < 0.0:
            raise PipeSolverError("mass_flow_kg_s must be >= 0.")
        _require_finite(self.elevation_change_m, "elevation_change_m")
        if _require_finite(self.zeta_extra, "zeta_extra") < 0.0:
            raise PipeSolverError("zeta_extra must be >= 0.")
        if (self.fluid_name is None) == (self.secondary_fluid is None):
            raise PipeSolverError("Exactly one of fluid_name or secondary_fluid must be provided.")
        if self.fluid_name is not None and not self.fluid_name.strip():
            raise PipeSolverError("fluid_name cannot be empty.")


@dataclass(frozen=True, slots=True)
class PipeSegmentRunResultSI:
    fluid_label: str
    is_compressible: bool
    direction: CalculationDirection
    num_segments: int
    mass_flow_kg_s: float
    inlet: EndpointStateSI
    outlet: EndpointStateSI
    v_max_m_s: float
    mach_max: float | None
    friction_factor_mean: float
    zeta_total: float
    delta_p_lin_pa: float
    delta_p_loc_pa: float
    delta_p_friction_pa: float
    delta_p_stat_pa: float
    delta_p_acc_pa: float
    delta_p_tot_pa: float
    unit_friction_drop_pa_m: float
    warnings: tuple[ValidationIssue, ...] = ()


@dataclass(frozen=True, slots=True)
class _ThermoPoint:
    p_abs_pa: float
    t_k: float
    rho_kg_m3: float
    mu_pa_s: float
    h_j_kg: float
    s_j_kg_k: float | None
    phase: PhaseRegion | None
    warnings: tuple[str, ...]


# [PERF] Wyznaczanie predkosci dzwieku bezposrednio z instancji AbstractState
# (st.speed_sound() oraz fallback izentropowy CP.PSmass_INPUTS) eliminuje
# narzut inicjalizacji CoolProp.PropsSI dla mieszanin .mix przy zachowaniu
# identycznych wartosci fizycznych i pelnej obslugi bledow.
# [PERF] W obszarze pary przegrzanej tymczasowo narzucamy faze gazowa (CP.iphase_gas)
# przed wywolaniem PT_INPUTS i speed_sound(), przywracajac CP.iphase_not_imposed w bloku
# finally. Pomija to powtarzany test obwiedni fazowej dla mieszanin zeotropowych .mix.
def compute_speed_of_sound_si(
    canonical_fluid: str,
    p_abs_pa: float,
    t_k: float,
    s_j_kg_k: float,
    rho_kg_m3: float,
    phase: PhaseRegion,
) -> float:
    try:
        st = _get_state(canonical_fluid)
        imposed = CP.iphase_gas if phase is PhaseRegion.SUPERHEATED_VAPOR else None
        try:
            if imposed is not None:
                st.specify_phase(imposed)
            if phase is PhaseRegion.SATURATED_VAPOR:
                st.update(CP.PQ_INPUTS, p_abs_pa, 1.0)
            else:
                st.update(CP.PT_INPUTS, p_abs_pa, t_k)
            a = float(st.speed_sound())
        finally:
            if imposed is not None:
                st.specify_phase(CP.iphase_not_imposed)
        if math.isfinite(a) and a > 0.0:
            return a
    except (ValueError, RuntimeError, ThermoError):
        pass

    try:
        st = _get_state(canonical_fluid)
        dp = max(10.0, 1e-4 * p_abs_pa)
        st.update(CP.PSmass_INPUTS, p_abs_pa + dp, s_j_kg_k)
        rho_plus = float(st.rhomass())
        a_fallback = math.sqrt(dp / max(1e-12, rho_plus - rho_kg_m3))
    except (ValueError, RuntimeError, ThermoError) as exc:
        raise AcousticChokingError(f"Unable to compute speed of sound: {exc}") from exc
    if not math.isfinite(a_fallback) or a_fallback <= 0.0:
        raise AcousticChokingError("Computed speed of sound is non-positive or non-finite.")
    return a_fallback


def _endpoint_from_point(
    pt: _ThermoPoint,
    pipe: PipeSnapshotSI,
    m_dot: float,
    is_compressible: bool,
    canonical_fluid: str | None,
) -> EndpointStateSI:
    kin = compute_kinematics_si(
        m_dot, pipe.inner_diameter_m, pt.rho_kg_m3, pt.mu_pa_s, area_m2=pipe.cross_section_area_m2
    )
    mach: float | None = None
    if is_compressible:
        if kin.velocity_m_s == 0.0:
            mach = 0.0
        else:
            if canonical_fluid is None or pt.phase is None or pt.s_j_kg_k is None:
                raise PipeSolverError("Missing compressible fluid state for Mach calculation.")
            a = compute_speed_of_sound_si(
                canonical_fluid, pt.p_abs_pa, pt.t_k, pt.s_j_kg_k, pt.rho_kg_m3, pt.phase
            )
            mach = kin.velocity_m_s / a
            if mach > MACH_CHOKING_LIMIT:
                raise AcousticChokingError(
                    f"Mach number {mach:.3f} exceeds limit {MACH_CHOKING_LIMIT:.2f}."
                )
    return EndpointStateSI(
        p_abs_pa=pt.p_abs_pa,
        t_k=pt.t_k,
        rho_kg_m3=pt.rho_kg_m3,
        mu_pa_s=pt.mu_pa_s,
        h_j_kg=pt.h_j_kg,
        phase=pt.phase,
        velocity_m_s=kin.velocity_m_s,
        reynolds=kin.reynolds,
        regime=kin.regime,
        mach_number=mach,
    )


def _point_from_fluid_state(st: FluidStateSI, p_exact_pa: float | None = None) -> _ThermoPoint:
    if st.phase is PhaseRegion.TWO_PHASE:
        raise PipeSolverError("Two-phase state is not supported by single-phase pipe solver.")
    if st.mu_pa_s is None:
        raise PipeSolverError(f"Dynamic viscosity unavailable for fluid {st.fluid!r}.")
    return _ThermoPoint(
        p_abs_pa=st.p_abs_pa if p_exact_pa is None else p_exact_pa,
        t_k=st.t_k,
        rho_kg_m3=st.rho_kg_m3,
        mu_pa_s=st.mu_pa_s,
        h_j_kg=st.h_j_kg,
        s_j_kg_k=st.s_j_kg_k,
        phase=st.phase,
        warnings=st.warnings,
    )


def _resolve_boundary_refrigerant(meta: FluidMetadata, b: BoundaryStateInputSI) -> _ThermoPoint:
    if b.t_k is not None:
        st = state_from_pt_si(meta.canonical_name, b.p_abs_pa, b.t_k)
    elif b.enthalpy_j_kg is not None:
        st = state_from_ph_si(meta.canonical_name, b.p_abs_pa, b.enthalpy_j_kg)
    elif b.superheat_k is not None:
        st = state_from_p_superheat_si(meta.canonical_name, b.p_abs_pa, b.superheat_k)
    else:
        assert b.subcooling_k is not None
        st = state_from_p_subcooling_si(meta.canonical_name, b.p_abs_pa, b.subcooling_k)
    return _point_from_fluid_state(st, p_exact_pa=b.p_abs_pa)


def _eval_state_at_pressure(
    p_pa: float,
    *,
    is_compressible: bool,
    meta: FluidMetadata | None,
    h_const: float | None,
    carrier: SecondaryFluidType | None,
    t_const: float | None,
    mass_fraction: float,
) -> _ThermoPoint:
    if meta is not None:
        assert h_const is not None
        if p_pa <= 0.0:
            raise (AcousticChokingError if is_compressible else PressureChokingError)(
                f"Pressure dropped to non-positive value ({p_pa:.2f} Pa)."
            )
        if not is_compressible:
            if p_pa < meta.p_crit_pa:
                try:
                    sat = saturation_from_pressure_si(meta.canonical_name, p_pa)
                except ThermoError as exc:
                    raise PressureChokingError(str(exc)) from exc
                if h_const > sat.h_liq_j_kg + FLASH_GAS_ENTHALPY_TOL_J_KG:
                    raise FlashGasError(
                        f"Flash gas detected at {p_pa:.1f} Pa: "
                        f"h={h_const:.1f} > h_L={sat.h_liq_j_kg:.1f} J/kg."
                    )
            try:
                st = state_from_ph_si(meta.canonical_name, p_pa, h_const)
            except ThermoError as exc:
                raise PressureChokingError(str(exc)) from exc
            if st.phase is PhaseRegion.TWO_PHASE:
                raise FlashGasError(f"Flash gas detected (two-phase state at {p_pa:.1f} Pa).")
            return _point_from_fluid_state(st, p_exact_pa=p_pa)

        try:
            st = state_from_ph_si(meta.canonical_name, p_pa, h_const)
        except ThermoError as exc:
            raise AcousticChokingError(str(exc)) from exc
        return _point_from_fluid_state(st, p_exact_pa=p_pa)

    assert carrier is not None and t_const is not None
    if p_pa <= 0.0:
        raise PressureChokingError(f"Pressure dropped to non-positive value ({p_pa:.2f} Pa).")
    try:
        sec = secondary_fluid_state_si(carrier, p_pa, t_const, mass_fraction)
    except SecondaryFluidError as exc:
        if any(tok in str(exc).lower() for tok in _BOILING_ERROR_TOKENS):
            raise FlashGasError(str(exc)) from exc
        raise PipeSolverError(str(exc)) from exc
    if sec.t_boil_k is not None and sec.t_k >= sec.t_boil_k:
        raise FlashGasError(f"Secondary fluid boiling at {p_pa:.1f} Pa (T >= T_boil).")
    return _ThermoPoint(
        p_abs_pa=p_pa,
        t_k=sec.t_k,
        rho_kg_m3=sec.rho_kg_m3,
        mu_pa_s=sec.mu_pa_s,
        h_j_kg=sec.h_j_kg,
        s_j_kg_k=None,
        phase=None,
        warnings=sec.warnings,
    )


def _eval_subsegment(
    run: PipeSegmentRunInputSI,
    m_dot: float,
    length_k: float,
    dz_k: float,
    w_loc: float,
    rho: float,
    mu: float,
    p_k_in: float,
    is_compressible: bool,
) -> tuple[float, float, float, float, float, tuple[ValidationIssue, ...]]:
    pipe = run.pipe
    seg = evaluate_elementary_segment_si(
        length_m=length_k,
        inner_diameter_m=pipe.inner_diameter_m,
        mass_flow_kg_s=m_dot,
        rho_kg_m3=rho,
        mu_pa_s=mu,
        roughness_m=pipe.roughness_m,
        elevation_change_m=dz_k,
        fittings=(),
        area_changes=run.area_changes,
        zeta_extra=run.zeta_extra,
        inlet_pressure_pa=None,
        is_compressible=is_compressible,
    )
    loc = evaluate_local_losses_si(
        fittings=run.fittings,
        inner_diameter_m=pipe.inner_diameter_m,
        rho_kg_m3=rho,
        mass_flow_kg_s=seg.kinematics.mass_flow_kg_s,
        roughness_m=pipe.roughness_m,
        friction_factor=(seg.friction_factor if seg.friction_factor > 0.0 else None),
        inlet_pressure_pa=p_k_in,
        is_compressible=is_compressible,
    )
    if seg.kinematics.regime is FlowRegime.REST:
        dp_loc_full = 0.0
    else:
        dp_loc_full = (
            loc.delta_p_miejsc_pa
            + (seg.zeta_area_changes + seg.zeta_extra) * seg.kinematics.dynamic_pressure_pa
        )
    zeta_k = loc.zeta_sum + seg.zeta_area_changes + seg.zeta_extra
    return (
        seg.friction_factor,
        zeta_k,
        seg.delta_p_lin_pa,
        dp_loc_full * w_loc,
        seg.delta_p_stat_pa,
        loc.warnings,
    )


def _collect_warnings(
    run: PipeSegmentRunInputSI,
    inlet: EndpointStateSI,
    outlet: EndpointStateSI,
    local_warnings: list[ValidationIssue],
    fluid_warnings: tuple[str, ...],
) -> tuple[ValidationIssue, ...]:
    items: list[ValidationIssue] = []
    if run.length_m > PIPE_LENGTH_WARN_LIMIT_M:
        items.append(
            ValidationIssue(
                field="length_m",
                code="pipe_length_high",
                message=(
                    f"Pipe length {run.length_m:.1f} m exceeds "
                    f"{PIPE_LENGTH_WARN_LIMIT_M:.0f} m."
                ),
                severity=ValidationSeverity.WARNING,
            )
        )
    if run.pipe.relative_roughness > REL_ROUGHNESS_WARN_LIMIT:
        items.append(
            ValidationIssue(
                field="pipe",
                code="rel_roughness_high",
                message=(
                    f"Relative roughness {run.pipe.relative_roughness:.4f} "
                    f"exceeds {REL_ROUGHNESS_WARN_LIMIT:.2f}."
                ),
                severity=ValidationSeverity.WARNING,
            )
        )
    p_issue = check_pipe_pressure_limit(
        run.pipe.max_pressure_pa, max(inlet.p_abs_pa, outlet.p_abs_pa), run.pipe.label
    )
    if p_issue is not None:
        items.append(p_issue)
    items.extend(local_warnings)
    for msg in fluid_warnings:
        items.append(
            ValidationIssue(
                field="fluid",
                code="fluid_warning",
                message=msg,
                severity=ValidationSeverity.WARNING,
            )
        )
    seen: set[tuple[str, str, str, ValidationSeverity]] = set()
    unique: list[ValidationIssue] = []
    for w in items:
        key = (w.field, w.code, w.message, w.severity)
        if key not in seen:
            seen.add(key)
            unique.append(w)
    return tuple(unique)


def solve_pipe_segment_si(run: PipeSegmentRunInputSI) -> PipeSegmentRunResultSI:
    validate_thermo_bounds_si(run.boundary.p_abs_pa, run.boundary.t_k)
    m_dot = normalize_mass_flow_si(run.mass_flow_kg_s)

    meta: FluidMetadata | None = None
    carrier: SecondaryFluidType | None = None
    mass_fraction = 0.0
    h_const: float | None = None
    t_const: float | None = None

    if run.fluid_name is not None:
        meta = resolve_fluid(run.fluid_name)
        check_material_compatibility(
            run.pipe.incompatible_fluids, meta.canonical_name, run.pipe.material_name
        )
        fluid_label = meta.canonical_name
        boundary_pt = _resolve_boundary_refrigerant(meta, run.boundary)
        is_compressible = boundary_pt.phase in _COMPRESSIBLE_PHASES
        h_const = boundary_pt.h_j_kg
    else:
        assert run.secondary_fluid is not None
        if run.boundary.t_k is None:
            raise PipeSolverError("Secondary fluid requires boundary temperature t_k.")
        carrier = resolve_secondary_fluid_type(run.secondary_fluid.carrier)
        mass_fraction = run.secondary_fluid.mass_fraction
        check_material_compatibility(
            run.pipe.incompatible_fluids, carrier.value, run.pipe.material_name
        )
        fluid_label = (
            carrier.value
            if carrier is SecondaryFluidType.WATER
            else f"{carrier.value} ({mass_fraction * 100.0:.1f}%)"
        )
        t_const = run.boundary.t_k
        boundary_pt = _eval_state_at_pressure(
            run.boundary.p_abs_pa,
            is_compressible=False,
            meta=None,
            h_const=None,
            carrier=carrier,
            t_const=t_const,
            mass_fraction=mass_fraction,
        )
        is_compressible = False

    canonical = meta.canonical_name if meta is not None else None
    _endpoint_from_point(boundary_pt, run.pipe, m_dot, is_compressible, canonical)
    mass_flux = m_dot / run.pipe.cross_section_area_m2

    def _run_forward(p_in_pa: float, in_pt: _ThermoPoint | None = None) -> PipeSegmentRunResultSI:
        pt_in = (
            in_pt
            if in_pt is not None
            else _eval_state_at_pressure(
                p_in_pa,
                is_compressible=is_compressible,
                meta=meta,
                h_const=h_const,
                carrier=carrier,
                t_const=t_const,
                mass_fraction=mass_fraction,
            )
        )
        ep_in = _endpoint_from_point(pt_in, run.pipe, m_dot, is_compressible, canonical)

        est = evaluate_elementary_segment_si(
            length_m=run.length_m,
            inner_diameter_m=run.pipe.inner_diameter_m,
            mass_flow_kg_s=m_dot,
            rho_kg_m3=pt_in.rho_kg_m3,
            mu_pa_s=pt_in.mu_pa_s,
            roughness_m=run.pipe.roughness_m,
            elevation_change_m=run.elevation_change_m,
            fittings=run.fittings,
            area_changes=run.area_changes,
            zeta_extra=run.zeta_extra,
            inlet_pressure_pa=None,
            is_compressible=is_compressible,
        )
        rel_dp = abs(est.delta_p_tot_pa) / pt_in.p_abs_pa
        if not is_compressible or rel_dp <= DISCRETIZATION_REL_DP_THRESHOLD:
            n_seg = 1
        else:
            step_dp = DISCRETIZATION_STEP_REL_DP * pt_in.p_abs_pa
            raw_n = math.ceil(abs(est.delta_p_tot_pa) / step_dp)
            n_seg = min(MAX_GAS_SEGMENTS, max(MIN_GAS_SEGMENTS, raw_n))

        length_k = run.length_m / n_seg
        dz_k = run.elevation_change_m / n_seg
        w_loc = 1.0 / n_seg

        pt_curr = pt_in
        ep_curr = ep_in
        v_max = ep_in.velocity_m_s
        mach_max = ep_in.mach_number
        sum_lam = sum_zeta = sum_lin = sum_loc = sum_stat = sum_acc = 0.0
        local_warns: list[ValidationIssue] = []

        for _ in range(n_seg):
            _, _, dp_lin_p, dp_loc_p, dp_stat_p, _ = _eval_subsegment(
                run, m_dot, length_k, dz_k, w_loc, pt_curr.rho_kg_m3, pt_curr.mu_pa_s,
                pt_curr.p_abs_pa, is_compressible,
            )
            p_pred = pt_curr.p_abs_pa - (dp_lin_p + dp_loc_p + dp_stat_p)
            pt_pred = _eval_state_at_pressure(
                p_pred, is_compressible=is_compressible, meta=meta, h_const=h_const,
                carrier=carrier, t_const=t_const, mass_fraction=mass_fraction,
            )
            rho_avg = 0.5 * (pt_curr.rho_kg_m3 + pt_pred.rho_kg_m3)
            mu_avg = 0.5 * (pt_curr.mu_pa_s + pt_pred.mu_pa_s)
            lam_k, zeta_k, dp_lin_k, dp_loc_k, dp_stat_k, warns_k = _eval_subsegment(
                run, m_dot, length_k, dz_k, w_loc, rho_avg, mu_avg,
                pt_curr.p_abs_pa, is_compressible,
            )
            # [PERF] W kroku predyktor-korektor pomijamy powtorne wywolania
            # _eval_state_at_pressure oraz _endpoint_from_point, gdy skorygowane
            # cisnienie p_out_k rozni sie od p_pred o mniej niz 1e-6 Pa. Eliminuje to
            # zbedne obliczenia HEOS (H, P) dla mieszanin zeotropowych przy identycznym wyniku.
            # [PERF] Prog ponownego przeliczenia stanu w korektorze przyspieszenia
            # ustawiono na 1e-3 Pa (100x ostrzej niz SECANT_PRESSURE_TOL_PA = 0.1 Pa),
            # co eliminuje redundantne wywolania EOS przy niemierzalnych zmianach gestosci.
            dp_acc_k = (mass_flux**2) * (1.0 / pt_pred.rho_kg_m3 - 1.0 / pt_curr.rho_kg_m3)
            p_out_k = pt_curr.p_abs_pa - (dp_lin_k + dp_loc_k + dp_stat_k + dp_acc_k)
            pt_out_k = (
                pt_pred
                if abs(p_out_k - p_pred) <= 1e-3
                else _eval_state_at_pressure(
                    p_out_k, is_compressible=is_compressible, meta=meta, h_const=h_const,
                    carrier=carrier, t_const=t_const, mass_fraction=mass_fraction,
                )
            )

            dp_acc_2 = (mass_flux**2) * (1.0 / pt_out_k.rho_kg_m3 - 1.0 / pt_curr.rho_kg_m3)
            p_out_2 = pt_curr.p_abs_pa - (dp_lin_k + dp_loc_k + dp_stat_k + dp_acc_2)
            if abs(p_out_2 - p_out_k) > 1e-3:
                dp_acc_k = dp_acc_2
                p_out_k = p_out_2
                pt_out_k = _eval_state_at_pressure(
                    p_out_k, is_compressible=is_compressible, meta=meta, h_const=h_const,
                    carrier=carrier, t_const=t_const, mass_fraction=mass_fraction,
                )
            ep_out_k = _endpoint_from_point(pt_out_k, run.pipe, m_dot, is_compressible, canonical)

            sum_lam += lam_k
            sum_zeta += zeta_k
            sum_lin += dp_lin_k
            sum_loc += dp_loc_k
            sum_stat += dp_stat_k
            sum_acc += dp_acc_k
            local_warns.extend(warns_k)
            v_max = max(v_max, ep_out_k.velocity_m_s)
            if mach_max is not None and ep_out_k.mach_number is not None:
                mach_max = max(mach_max, ep_out_k.mach_number)
            pt_curr, ep_curr = pt_out_k, ep_out_k

        dp_fric = sum_lin + sum_loc
        dp_tot = dp_fric + sum_stat + sum_acc
        warnings = _collect_warnings(
            run, ep_in, ep_curr, local_warns, pt_in.warnings + pt_curr.warnings
        )
        return PipeSegmentRunResultSI(
            fluid_label=fluid_label,
            is_compressible=is_compressible,
            direction=run.direction,
            num_segments=n_seg,
            mass_flow_kg_s=m_dot,
            inlet=ep_in,
            outlet=ep_curr,
            v_max_m_s=v_max,
            mach_max=mach_max,
            friction_factor_mean=sum_lam / n_seg,
            zeta_total=sum_zeta / n_seg,
            delta_p_lin_pa=sum_lin,
            delta_p_loc_pa=sum_loc,
            delta_p_friction_pa=dp_fric,
            delta_p_stat_pa=sum_stat,
            delta_p_acc_pa=sum_acc,
            delta_p_tot_pa=dp_tot,
            unit_friction_drop_pa_m=dp_fric / run.length_m if run.length_m > 0.0 else 0.0,
            warnings=warnings,
        )

    if run.direction is CalculationDirection.FORWARD:
        return _run_forward(boundary_pt.p_abs_pa, in_pt=boundary_pt)

    # Tryb przeciwbieżny (BACKWARD): metoda siecznych dla g(p_in) = p_out(p_in) - p_out_target = 0
    p_target = boundary_pt.p_abs_pa
    est_b = evaluate_elementary_segment_si(
        length_m=run.length_m,
        inner_diameter_m=run.pipe.inner_diameter_m,
        mass_flow_kg_s=m_dot,
        rho_kg_m3=boundary_pt.rho_kg_m3,
        mu_pa_s=boundary_pt.mu_pa_s,
        roughness_m=run.pipe.roughness_m,
        elevation_change_m=run.elevation_change_m,
        fittings=run.fittings,
        area_changes=run.area_changes,
        zeta_extra=run.zeta_extra,
        inlet_pressure_pa=None,
        is_compressible=is_compressible,
    )
    # [PERF] Przerywamy eskalacje probnego cisnienia wlotowego p_0 w trybie BACKWARD
    # natychmiast po przekroczeniu gornej granicy dziedziny fizycznej (P_ABS_MAX_PA / p_max).
    # Zapobiega to serii jalowych przebiegow 100-segmentowych na zdlawionych przewodach.
    p_max_back = min(P_ABS_MAX_PA, meta.p_max_pa) if meta is not None else P_ABS_MAX_PA
    p_0 = max(p_target * 0.5, p_target + est_b.delta_p_tot_pa)
    res_0: PipeSegmentRunResultSI | None = None
    for _ in range(10):
        if p_0 > p_max_back:
            break
        try:
            res_0 = _run_forward(p_0)
            break
        except (PressureChokingError, AcousticChokingError, FlashGasError):
            p_0 = max(p_0 * 1.25, p_target + abs(est_b.delta_p_tot_pa) + 5000.0)
    if res_0 is None:
        raise (AcousticChokingError if is_compressible else PipeSolverError)(
            "Backward solver could not find a valid starting inlet pressure."
        )

    g_0 = res_0.outlet.p_abs_pa - p_target
    if abs(g_0) <= SECANT_PRESSURE_TOL_PA:
        return res_0

    p_1 = max(p_target * 0.25, p_0 - g_0)
    if abs(p_1 - p_0) < 1.0:
        p_1 = p_0 + 10.0

    for _ in range(SECANT_MAX_ITER):
        try:
            res_1 = _run_forward(p_1)
        except (PressureChokingError, AcousticChokingError, FlashGasError):
            p_1 = 0.5 * (p_1 + p_0) if p_1 < p_0 else p_1 * 1.2 + 100.0
            continue
        g_1 = res_1.outlet.p_abs_pa - p_target
        if abs(g_1) <= SECANT_PRESSURE_TOL_PA:
            return res_1
        denom = g_1 - g_0
        p_next = p_1 - g_1 if abs(denom) < 1e-12 else p_1 - g_1 * (p_1 - p_0) / denom
        p_next = max(p_target * 0.1, p_next)
        p_0, g_0, p_1 = p_1, g_1, p_next

    raise (AcousticChokingError if is_compressible else PipeSolverError)(
        f"Backward solver did not converge within {SECANT_MAX_ITER} secant iterations."
    )