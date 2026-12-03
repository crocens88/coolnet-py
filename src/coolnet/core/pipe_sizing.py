from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import PipeSnapshotSI, check_material_compatibility
from coolnet.core.hydraulics import AreaChangeSpecSI, HydraulicsError, PressureChokingError
from coolnet.core.pipe_solver import (
    AcousticChokingError,
    BoundaryStateInputSI,
    CalculationDirection,
    FlashGasError,
    PipeSegmentRunInputSI,
    PipeSegmentRunResultSI,
    PipeSolverError,
    SecondaryFluidSpecSI,
    solve_pipe_segment_si,
)
from coolnet.core.refrigeration_diag import (
    PipelineZone,
    PipeOrientation,
    SegmentDiagnosticsResultSI,
    ZoneDesignCriteriaSI,
    classify_pipe_orientation,
    default_zone_criteria_si,
    evaluate_pipe_segment_diagnostics_si,
)
from coolnet.core.validation import (
    MASS_FLOW_ZERO_THRESHOLD_KG_S,
    ValidationIssue,
    ValidationSeverity,
)

DOUBLE_RISER_DP_TOL_PA: Final[float] = 5.0
DOUBLE_RISER_PHI_TOL: Final[float] = 1e-5
DOUBLE_RISER_MAX_ITER: Final[int] = 40

_BISECTION_PHI_MIN: Final[float] = 1e-4
_BISECTION_PHI_MAX: Final[float] = 1.0 - 1e-4
_HYDROSTATIC_FLASH_CODES: Final[frozenset[str]] = frozenset(
    {"FLASH_GAS_ERROR", "FLASH_GAS_DETECTED", "LOW_SUBCOOLING_MARGIN"}
)


class PipeSizingError(ValueError):
    """Raised when pipe sizing inputs are invalid or parallel split fails to converge."""


class SizingStatus(StrEnum):
    SINGLE_PIPE_SELECTED = "single_pipe_selected"
    DOUBLE_RISER_RECOMMENDED = "double_riser_recommended"
    NO_SUITABLE_PIPE = "no_suitable_pipe"


@dataclass(frozen=True, slots=True)
class PipeSizingInputSI:
    candidates: tuple[PipeSnapshotSI, ...]
    zone: PipelineZone
    length_m: float
    mass_flow_nominal_kg_s: float
    boundary: BoundaryStateInputSI
    direction: CalculationDirection = CalculationDirection.FORWARD
    fluid_name: str | None = None
    secondary_fluid: SecondaryFluidSpecSI | None = None
    elevation_change_m: float = 0.0
    fittings: tuple[InstalledFittingSI, ...] = ()
    area_changes: tuple[AreaChangeSpecSI, ...] = ()
    zeta_extra: float = 0.0
    min_load_fraction: float = 1.0
    design_pressure_pa: float | None = None
    criteria: ZoneDesignCriteriaSI | None = None
    max_delta_p_friction_pa: float | None = None
    max_unit_friction_drop_pa_m: float | None = None
    allow_double_riser: bool = True


@dataclass(frozen=True, slots=True)
class PipeCandidateEvaluationSI:
    pipe: PipeSnapshotSI
    is_feasible: bool
    is_feasible_at_nominal_only: bool
    run_result: PipeSegmentRunResultSI | None
    diagnostics: SegmentDiagnosticsResultSI | None
    rejection_reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DoubleRiserRecommendationSI:
    small_riser: PipeSnapshotSI
    auxiliary_riser: PipeSnapshotSI
    small_riser_part_load_result: PipeSegmentRunResultSI
    small_riser_part_load_diagnostics: SegmentDiagnosticsResultSI
    small_riser_nominal_result: PipeSegmentRunResultSI
    small_riser_nominal_diagnostics: SegmentDiagnosticsResultSI
    auxiliary_riser_nominal_result: PipeSegmentRunResultSI
    auxiliary_riser_nominal_diagnostics: SegmentDiagnosticsResultSI
    small_riser_mass_flow_nominal_kg_s: float
    auxiliary_riser_mass_flow_nominal_kg_s: float
    nominal_pressure_drop_pa: float


class NeighborRejectionCode(StrEnum):
    SERIES_BOUNDARY = "SERIES_BOUNDARY"
    MAX_VELOCITY_EXCEEDED = "MAX_VELOCITY_EXCEEDED"
    PRESSURE_DROP_BUDGET_EXCEEDED = "PRESSURE_DROP_BUDGET_EXCEEDED"
    FLASH_GAS_OR_LOW_SUBCOOLING = "FLASH_GAS_OR_LOW_SUBCOOLING"
    MAX_PRESSURE_EXCEEDED = "MAX_PRESSURE_EXCEEDED"
    OIL_RETURN_FAILED = "OIL_RETURN_FAILED"
    OVERSIZED_VOLUME_PENALTY = "OVERSIZED_VOLUME_PENALTY"
    SOLVER_INFEASIBLE = "SOLVER_INFEASIBLE"


@dataclass(frozen=True, slots=True)
class NeighborPipeSummarySI:
    step_direction: int
    pipe: PipeSnapshotSI | None
    is_series_boundary: bool
    unit_friction_drop_pa_m: float | None = None
    v_max_nominal_m_s: float | None = None
    v_min_part_load_m_s: float | None = None
    delta_t_sat_k: float | None = None
    internal_volume_m3: float | None = None
    rejection_codes: tuple[NeighborRejectionCode, ...] = ()


@dataclass(frozen=True, slots=True)
class NeighborComparisonSI:
    reference_pipe: PipeSnapshotSI
    reference_internal_volume_m3: float
    smaller: NeighborPipeSummarySI
    larger: NeighborPipeSummarySI


@dataclass(frozen=True, slots=True)
class PipeSizingResultSI:
    status: SizingStatus
    zone: PipelineZone
    criteria: ZoneDesignCriteriaSI
    selected_pipe: PipeSnapshotSI | None
    selected_evaluation: PipeCandidateEvaluationSI | None
    double_riser: DoubleRiserRecommendationSI | None
    evaluations: tuple[PipeCandidateEvaluationSI, ...]
    issues: tuple[ValidationIssue, ...] = ()
    neighbor_comparison: NeighborComparisonSI | None = None


def _require_finite(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PipeSizingError(f"{name} must be a real number, got {type(value).__name__}.")
    result = float(value)
    if not math.isfinite(result):
        raise PipeSizingError(f"{name} must be finite, got {value!r}.")
    return result


def _validate_request(request: PipeSizingInputSI, *, require_candidates: bool = True) -> None:
    if require_candidates:
        if not isinstance(request.candidates, (tuple, list)) or len(request.candidates) == 0:
            raise PipeSizingError("candidates must be a non-empty collection of PipeSnapshotSI.")
        if any(not isinstance(pipe, PipeSnapshotSI) for pipe in request.candidates):
            raise PipeSizingError("All elements of candidates must be PipeSnapshotSI instances.")

    length_m = _require_finite(request.length_m, "length_m")
    if length_m < 0.0:
        raise PipeSizingError("length_m must be >= 0.0.")

    mass_flow = _require_finite(request.mass_flow_nominal_kg_s, "mass_flow_nominal_kg_s")
    if mass_flow < MASS_FLOW_ZERO_THRESHOLD_KG_S:
        raise PipeSizingError(
            f"mass_flow_nominal_kg_s must be >= {MASS_FLOW_ZERO_THRESHOLD_KG_S}."
        )

    _require_finite(request.elevation_change_m, "elevation_change_m")
    _require_finite(request.zeta_extra, "zeta_extra")

    min_load = _require_finite(request.min_load_fraction, "min_load_fraction")
    if not (0.0 < min_load <= 1.0):
        raise PipeSizingError("min_load_fraction must satisfy 0.0 < min_load_fraction <= 1.0.")

    p_abs = _require_finite(request.boundary.p_abs_pa, "boundary.p_abs_pa")
    if p_abs <= 0.0:
        raise PipeSizingError("boundary.p_abs_pa must be > 0.0.")

    for field_name, opt_val in (
        ("design_pressure_pa", request.design_pressure_pa),
        ("max_delta_p_friction_pa", request.max_delta_p_friction_pa),
        ("max_unit_friction_drop_pa_m", request.max_unit_friction_drop_pa_m),
    ):
        if opt_val is not None:
            parsed = _require_finite(opt_val, field_name)
            if parsed <= 0.0:
                raise PipeSizingError(f"{field_name} must be > 0.0.")

    has_fluid = request.fluid_name is not None
    has_secondary = request.secondary_fluid is not None
    if has_fluid == has_secondary:
        raise PipeSizingError("Specify exactly one of 'fluid_name' or 'secondary_fluid'.")
    if has_fluid and (not isinstance(request.fluid_name, str) or not request.fluid_name.strip()):
        raise PipeSizingError("fluid_name must be a non-empty string.")


def _build_run_input(
    pipe: PipeSnapshotSI,
    request: PipeSizingInputSI,
    mass_flow_kg_s: float,
) -> PipeSegmentRunInputSI:
    return PipeSegmentRunInputSI(
        pipe=pipe,
        length_m=request.length_m,
        mass_flow_kg_s=mass_flow_kg_s,
        boundary=request.boundary,
        direction=request.direction,
        fluid_name=request.fluid_name,
        secondary_fluid=request.secondary_fluid,
        elevation_change_m=request.elevation_change_m,
        fittings=request.fittings,
        area_changes=request.area_changes,
        zeta_extra=request.zeta_extra,
    )


def _collect_rejection_reasons(
    pipe: PipeSnapshotSI,
    res: PipeSegmentRunResultSI,
    diag: SegmentDiagnosticsResultSI,
    request: PipeSizingInputSI,
) -> tuple[str, ...]:
    reasons: list[str] = []

    def _add(code: str) -> None:
        if code not in reasons:
            reasons.append(code)

    if max(res.inlet.p_abs_pa, res.outlet.p_abs_pa) > pipe.max_pressure_pa:
        _add("PRESSURE_LIMIT_EXCEEDED")

    for issue in diag.issues:
        if issue.severity == ValidationSeverity.ERROR or issue.code == "LOW_SUBCOOLING_MARGIN":
            _add(issue.code)

    if (
        request.max_delta_p_friction_pa is not None
        and res.delta_p_friction_pa > request.max_delta_p_friction_pa
    ):
        _add("MAX_DELTA_P_FRICTION_EXCEEDED")

    if (
        request.max_unit_friction_drop_pa_m is not None
        and res.unit_friction_drop_pa_m > request.max_unit_friction_drop_pa_m
    ):
        _add("MAX_UNIT_FRICTION_DROP_EXCEEDED")

    return tuple(reasons)


def _evaluate_candidate(
    *,
    pipe: PipeSnapshotSI,
    request: PipeSizingInputSI,
    eff_criteria: ZoneDesignCriteriaSI,
    required_p_max: float,
    mass_flow_kg_s: float,
    min_load_fraction: float,
) -> PipeCandidateEvaluationSI:
    if pipe.max_pressure_pa < required_p_max:
        return PipeCandidateEvaluationSI(
            pipe=pipe,
            is_feasible=False,
            is_feasible_at_nominal_only=False,
            run_result=None,
            diagnostics=None,
            rejection_reasons=("PRESSURE_LIMIT_EXCEEDED",),
        )

    run_input = _build_run_input(pipe, request, mass_flow_kg_s)
    try:
        res = solve_pipe_segment_si(run_input)
    except FlashGasError:
        reason = "FLASH_GAS_ERROR"
    except AcousticChokingError:
        reason = "ACOUSTIC_CHOKING"
    except PressureChokingError:
        reason = "PRESSURE_CHOKING"
    except (PipeSolverError, HydraulicsError):
        reason = "SOLVER_ERROR"
    else:
        diag = evaluate_pipe_segment_diagnostics_si(
            result=res,
            zone=request.zone,
            inner_diameter_m=pipe.inner_diameter_m,
            length_m=request.length_m,
            elevation_change_m=request.elevation_change_m,
            fluid_name=request.fluid_name,
            min_load_fraction=min_load_fraction,
            criteria=eff_criteria,
        )
        reasons = _collect_rejection_reasons(pipe, res, diag, request)
        is_feasible = len(reasons) == 0
        is_feasible_nominal_only = all(
            code == "OIL_RETURN_PART_LOAD_FAILED" for code in reasons
        )
        return PipeCandidateEvaluationSI(
            pipe=pipe,
            is_feasible=is_feasible,
            is_feasible_at_nominal_only=is_feasible_nominal_only,
            run_result=res,
            diagnostics=diag,
            rejection_reasons=reasons,
        )

    return PipeCandidateEvaluationSI(
        pipe=pipe,
        is_feasible=False,
        is_feasible_at_nominal_only=False,
        run_result=None,
        diagnostics=None,
        rejection_reasons=(reason,),
    )


def _solve_parallel_riser_split_internal(
    *,
    small_riser: PipeSnapshotSI,
    auxiliary_riser: PipeSnapshotSI,
    request: PipeSizingInputSI,
) -> tuple[PipeSegmentRunResultSI, PipeSegmentRunResultSI, float, float]:
    if not isinstance(small_riser, PipeSnapshotSI) or not isinstance(
        auxiliary_riser, PipeSnapshotSI
    ):
        raise PipeSizingError("small_riser and auxiliary_riser must be PipeSnapshotSI instances.")

    _validate_request(request, require_candidates=False)
    if request.fluid_name is not None:
        check_material_compatibility(
            small_riser.incompatible_fluids, request.fluid_name, small_riser.material_name
        )
        check_material_compatibility(
            auxiliary_riser.incompatible_fluids, request.fluid_name, auxiliary_riser.material_name
        )

    phi_lo = _BISECTION_PHI_MIN
    phi_hi = _BISECTION_PHI_MAX
    m_nom = request.mass_flow_nominal_kg_s
    last_converged: tuple[PipeSegmentRunResultSI, PipeSegmentRunResultSI, float, float] | None = (
        None
    )

    for _ in range(DOUBLE_RISER_MAX_ITER):
        mid = 0.5 * (phi_lo + phi_hi)
        m_a = mid * m_nom
        m_b = (1.0 - mid) * m_nom

        res_a: PipeSegmentRunResultSI | None
        res_b: PipeSegmentRunResultSI | None
        try:
            res_a = solve_pipe_segment_si(_build_run_input(small_riser, request, m_a))
        except (PipeSolverError, HydraulicsError):
            res_a = None

        try:
            res_b = solve_pipe_segment_si(_build_run_input(auxiliary_riser, request, m_b))
        except (PipeSolverError, HydraulicsError):
            res_b = None

        if res_a is None and res_b is None:
            raise PipeSizingError("Both parallel risers failed to solve at split midpoint.")
        if res_a is None:
            phi_hi = mid
            continue
        if res_b is None:
            phi_lo = mid
            continue

        last_converged = (res_a, res_b, m_a, m_b)
        diff = res_a.delta_p_tot_pa - res_b.delta_p_tot_pa
        if abs(diff) <= DOUBLE_RISER_DP_TOL_PA or (phi_hi - phi_lo) <= DOUBLE_RISER_PHI_TOL:
            return res_a, res_b, m_a, m_b

        if diff < 0.0:
            phi_lo = mid
        else:
            phi_hi = mid

    if last_converged is not None:
        res_a, res_b, m_a, m_b = last_converged
        fallback_tol = max(
            DOUBLE_RISER_DP_TOL_PA * 10.0,
            0.005 * max(abs(res_a.delta_p_tot_pa), 1.0),
        )
        if abs(res_a.delta_p_tot_pa - res_b.delta_p_tot_pa) <= fallback_tol:
            return res_a, res_b, m_a, m_b

    raise PipeSizingError("Parallel riser flow split did not converge within pressure tolerance.")


def solve_parallel_riser_split_si(
    *,
    small_riser: PipeSnapshotSI,
    auxiliary_riser: PipeSnapshotSI,
    request: PipeSizingInputSI,
) -> tuple[PipeSegmentRunResultSI, PipeSegmentRunResultSI]:
    res_a, res_b, _, _ = _solve_parallel_riser_split_internal(
        small_riser=small_riser,
        auxiliary_riser=auxiliary_riser,
        request=request,
    )
    return res_a, res_b


def _detect_hydrostatic_flash_dominance(
    *,
    request: PipeSizingInputSI,
    evaluations: tuple[PipeCandidateEvaluationSI, ...],
    required_p_max: float,
) -> ValidationIssue | None:
    if request.zone != PipelineZone.LIQUID or request.elevation_change_m <= 0.0:
        return None

    pressure_ok_evals = [
        ev for ev in evaluations if ev.pipe.max_pressure_pa >= required_p_max
    ]
    if not pressure_ok_evals:
        return None

    largest = pressure_ok_evals[-1]
    if not largest.rejection_reasons or not set(largest.rejection_reasons).issubset(
        _HYDROSTATIC_FLASH_CODES
    ):
        return None

    is_hydrostatic_dominant = "FLASH_GAS_ERROR" in largest.rejection_reasons or (
        largest.run_result is not None
        and largest.run_result.delta_p_stat_pa > largest.run_result.delta_p_friction_pa
    )
    if not is_hydrostatic_dominant:
        return None

    return ValidationIssue(
        field="elevation_change_m",
        code="HYDROSTATIC_FLASH_DOMINATED",
        message=(
            "Hydrostatic head exceeds available liquid subcooling regardless of "
            "pipe diameter; increase subcooling or inlet pressure."
        ),
        severity=ValidationSeverity.ERROR,
    )


def _select_double_riser(
    *,
    request: PipeSizingInputSI,
    eff_criteria: ZoneDesignCriteriaSI,
    required_p_max: float,
    pressure_ok_pipes: tuple[PipeSnapshotSI, ...],
) -> DoubleRiserRecommendationSI | None:
    m_min = request.min_load_fraction * request.mass_flow_nominal_kg_s
    small_riser: PipeSnapshotSI | None = None
    small_part_res: PipeSegmentRunResultSI | None = None
    small_part_diag: SegmentDiagnosticsResultSI | None = None

    for pipe in reversed(pressure_ok_pipes):
        ev_part = _evaluate_candidate(
            pipe=pipe,
            request=request,
            eff_criteria=eff_criteria,
            required_p_max=required_p_max,
            mass_flow_kg_s=m_min,
            min_load_fraction=1.0,
        )
        if (
            ev_part.is_feasible
            and ev_part.run_result is not None
            and ev_part.diagnostics is not None
            and ev_part.diagnostics.is_all_ok
        ):
            small_riser = pipe
            small_part_res = ev_part.run_result
            small_part_diag = ev_part.diagnostics
            break

    if small_riser is None or small_part_res is None or small_part_diag is None:
        return None

    for aux_pipe in pressure_ok_pipes:
        try:
            res_a, res_b, m_a, m_b = _solve_parallel_riser_split_internal(
                small_riser=small_riser,
                auxiliary_riser=aux_pipe,
                request=request,
            )
        except PipeSizingError:
            continue

        diag_a = evaluate_pipe_segment_diagnostics_si(
            result=res_a,
            zone=request.zone,
            inner_diameter_m=small_riser.inner_diameter_m,
            length_m=request.length_m,
            elevation_change_m=request.elevation_change_m,
            fluid_name=request.fluid_name,
            min_load_fraction=1.0,
            criteria=eff_criteria,
        )
        diag_b = evaluate_pipe_segment_diagnostics_si(
            result=res_b,
            zone=request.zone,
            inner_diameter_m=aux_pipe.inner_diameter_m,
            length_m=request.length_m,
            elevation_change_m=request.elevation_change_m,
            fluid_name=request.fluid_name,
            min_load_fraction=1.0,
            criteria=eff_criteria,
        )
        reasons_a = _collect_rejection_reasons(small_riser, res_a, diag_a, request)
        reasons_b = _collect_rejection_reasons(aux_pipe, res_b, diag_b, request)
        if not reasons_a and not reasons_b and diag_a.is_all_ok and diag_b.is_all_ok:
            return DoubleRiserRecommendationSI(
                small_riser=small_riser,
                auxiliary_riser=aux_pipe,
                small_riser_part_load_result=small_part_res,
                small_riser_part_load_diagnostics=small_part_diag,
                small_riser_nominal_result=res_a,
                small_riser_nominal_diagnostics=diag_a,
                auxiliary_riser_nominal_result=res_b,
                auxiliary_riser_nominal_diagnostics=diag_b,
                small_riser_mass_flow_nominal_kg_s=m_a,
                auxiliary_riser_mass_flow_nominal_kg_s=m_b,
                nominal_pressure_drop_pa=0.5 * (res_a.delta_p_tot_pa + res_b.delta_p_tot_pa),
            )

    return None


def _classify_neighbor_evaluation(
    *,
    step_direction: int,
    ev: PipeCandidateEvaluationSI | None,
    reference_pipe: PipeSnapshotSI,
    reference_is_feasible: bool,
    length_m: float,
) -> NeighborPipeSummarySI:
    if ev is None:
        return NeighborPipeSummarySI(
            step_direction=step_direction,
            pipe=None,
            is_series_boundary=True,
            rejection_codes=(NeighborRejectionCode.SERIES_BOUNDARY,),
        )

    codes: list[NeighborRejectionCode] = []

    def _add(code: NeighborRejectionCode) -> None:
        if code not in codes:
            codes.append(code)

    reasons = ev.rejection_reasons
    diag = ev.diagnostics
    run_res = ev.run_result

    if "PRESSURE_LIMIT_EXCEEDED" in reasons:
        _add(NeighborRejectionCode.MAX_PRESSURE_EXCEEDED)

    if "ACOUSTIC_CHOKING" in reasons or (
        diag is not None and not diag.velocity_oil_diag.is_max_velocity_ok
    ):
        _add(NeighborRejectionCode.MAX_VELOCITY_EXCEEDED)

    if any(
        code in reasons
        for code in (
            "MAX_DELTA_P_FRICTION_EXCEEDED",
            "MAX_UNIT_FRICTION_DROP_EXCEEDED",
            "PRESSURE_CHOKING",
        )
    ) or (diag is not None and not diag.saturation_diag.is_delta_t_sat_ok):
        _add(NeighborRejectionCode.PRESSURE_DROP_BUDGET_EXCEEDED)

    if "FLASH_GAS_ERROR" in reasons or (
        diag is not None
        and (diag.saturation_diag.has_flash_gas or not diag.saturation_diag.is_subcooling_ok)
    ):
        _add(NeighborRejectionCode.FLASH_GAS_OR_LOW_SUBCOOLING)

    if diag is not None and (
        not diag.velocity_oil_diag.is_oil_return_nominal_ok
        or not diag.velocity_oil_diag.is_oil_return_part_load_ok
    ):
        _add(NeighborRejectionCode.OIL_RETURN_FAILED)

    if "SOLVER_ERROR" in reasons:
        _add(NeighborRejectionCode.SOLVER_INFEASIBLE)

    if (
        not codes
        and step_direction == 1
        and (reference_is_feasible or ev.pipe.inner_diameter_m > reference_pipe.inner_diameter_m)
    ):
        _add(NeighborRejectionCode.OVERSIZED_VOLUME_PENALTY)

    return NeighborPipeSummarySI(
        step_direction=step_direction,
        pipe=ev.pipe,
        is_series_boundary=False,
        unit_friction_drop_pa_m=(
            run_res.unit_friction_drop_pa_m if run_res is not None else None
        ),
        v_max_nominal_m_s=run_res.v_max_m_s if run_res is not None else None,
        v_min_part_load_m_s=(
            diag.velocity_oil_diag.v_min_part_load_m_s if diag is not None else None
        ),
        delta_t_sat_k=diag.saturation_diag.delta_t_sat_tot_k if diag is not None else None,
        internal_volume_m3=ev.pipe.unit_volume_m3_per_m * length_m,
        rejection_codes=tuple(codes),
    )


def build_neighbor_comparison_si(
    *,
    reference_pipe: PipeSnapshotSI,
    reference_is_feasible: bool,
    evaluations: Sequence[PipeCandidateEvaluationSI],
    request: PipeSizingInputSI,
) -> NeighborComparisonSI:
    same_material = [
        ev for ev in evaluations if ev.pipe.material_id == reference_pipe.material_id
    ]
    pool = same_material if same_material else list(evaluations)
    ordered = sorted(
        pool,
        key=lambda ev: (ev.pipe.inner_diameter_m, ev.pipe.max_pressure_pa, ev.pipe.pipe_id),
    )

    ref_d = reference_pipe.inner_diameter_m
    smaller_ev: PipeCandidateEvaluationSI | None = None
    larger_ev: PipeCandidateEvaluationSI | None = None
    for ev in ordered:
        if ev.pipe.inner_diameter_m < ref_d - 1e-9:
            smaller_ev = ev
        elif ev.pipe.inner_diameter_m > ref_d + 1e-9 and larger_ev is None:
            larger_ev = ev

    smaller = _classify_neighbor_evaluation(
        step_direction=-1,
        ev=smaller_ev,
        reference_pipe=reference_pipe,
        reference_is_feasible=reference_is_feasible,
        length_m=request.length_m,
    )
    larger = _classify_neighbor_evaluation(
        step_direction=1,
        ev=larger_ev,
        reference_pipe=reference_pipe,
        reference_is_feasible=reference_is_feasible,
        length_m=request.length_m,
    )
    return NeighborComparisonSI(
        reference_pipe=reference_pipe,
        reference_internal_volume_m3=reference_pipe.unit_volume_m3_per_m * request.length_m,
        smaller=smaller,
        larger=larger,
    )


def select_pipe_from_series_si(request: PipeSizingInputSI) -> PipeSizingResultSI:
    _validate_request(request, require_candidates=True)

    if request.fluid_name is not None:
        for pipe in request.candidates:
            check_material_compatibility(
                pipe.incompatible_fluids, request.fluid_name, pipe.material_name
            )

    eff_criteria = (
        request.criteria
        if request.criteria is not None
        else default_zone_criteria_si(request.zone, request.fluid_name)
    )
    required_p_max = max(request.boundary.p_abs_pa, request.design_pressure_pa or 0.0)
    sorted_candidates = tuple(
        sorted(
            request.candidates,
            key=lambda p: (p.inner_diameter_m, p.max_pressure_pa, p.pipe_id),
        )
    )

    evaluations = tuple(
        _evaluate_candidate(
            pipe=pipe,
            request=request,
            eff_criteria=eff_criteria,
            required_p_max=required_p_max,
            mass_flow_kg_s=request.mass_flow_nominal_kg_s,
            min_load_fraction=request.min_load_fraction,
        )
        for pipe in sorted_candidates
    )

    for ev in evaluations:
        if ev.is_feasible:
            neighbor_cmp = build_neighbor_comparison_si(
                reference_pipe=ev.pipe,
                reference_is_feasible=True,
                evaluations=evaluations,
                request=request,
            )
            return PipeSizingResultSI(
                status=SizingStatus.SINGLE_PIPE_SELECTED,
                zone=request.zone,
                criteria=eff_criteria,
                selected_pipe=ev.pipe,
                selected_evaluation=ev,
                double_riser=None,
                evaluations=evaluations,
                issues=(),
                neighbor_comparison=neighbor_cmp,
            )

    issues: list[ValidationIssue] = []
    hydrostatic_issue = _detect_hydrostatic_flash_dominance(
        request=request,
        evaluations=evaluations,
        required_p_max=required_p_max,
    )
    if hydrostatic_issue is not None:
        issues.append(hydrostatic_issue)

    orientation = classify_pipe_orientation(request.length_m, request.elevation_change_m)
    should_try_double_riser = (
        request.allow_double_riser
        and orientation == PipeOrientation.RISER
        and eff_criteria.check_oil_return
        and request.min_load_fraction < 1.0
        and any(ev.is_feasible_at_nominal_only for ev in evaluations)
    )
    if should_try_double_riser:
        pressure_ok_pipes = tuple(
            p for p in sorted_candidates if p.max_pressure_pa >= required_p_max
        )
        recommendation = _select_double_riser(
            request=request,
            eff_criteria=eff_criteria,
            required_p_max=required_p_max,
            pressure_ok_pipes=pressure_ok_pipes,
        )
        if recommendation is not None:
            neighbor_cmp = build_neighbor_comparison_si(
                reference_pipe=recommendation.auxiliary_riser,
                reference_is_feasible=False,
                evaluations=evaluations,
                request=request,
            )
            return PipeSizingResultSI(
                status=SizingStatus.DOUBLE_RISER_RECOMMENDED,
                zone=request.zone,
                criteria=eff_criteria,
                selected_pipe=None,
                selected_evaluation=None,
                double_riser=recommendation,
                evaluations=evaluations,
                issues=tuple(issues),
                neighbor_comparison=neighbor_cmp,
            )

    issues.append(
        ValidationIssue(
            field="candidates",
            code="NO_SUITABLE_PIPE",
            message="No suitable single pipe or double riser found in the provided series.",
            severity=ValidationSeverity.ERROR,
        )
    )
    return PipeSizingResultSI(
        status=SizingStatus.NO_SUITABLE_PIPE,
        zone=request.zone,
        criteria=eff_criteria,
        selected_pipe=None,
        selected_evaluation=None,
        double_riser=None,
        evaluations=evaluations,
        issues=tuple(issues),
    )