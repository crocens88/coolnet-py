"""Bezstanowy moduł stabelaryzowanych właściwości czynników w SI (tryb offline)."""

import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final

from coolnet.core.thermo import (
    ExpectedPhase,
    FluidStateSI,
    PhaseRegion,
    SaturationReference,
    SaturationStateSI,
)
from coolnet.core.validation import REL_TOLERANCE


class OfflineTableError(ValueError):
    """Wyjątek domenowy dla błędów walidacji, interpolacji i serializacji tablic offline."""


SATURATION_GUARD_K: Final[float] = 0.02
ZEOTROPIC_GLIDE_THRESHOLD_K: Final[float] = 0.05


@dataclass(frozen=True, slots=True)
class SaturationTable1DSI:
    """Stabelaryzowana krzywa nasycenia 1D w funkcji ciśnienia (SI)."""

    p_pa: tuple[float, ...]
    t_bubble_k: tuple[float, ...]
    t_dew_k: tuple[float, ...]
    rho_liq_kg_m3: tuple[float, ...]
    rho_vap_kg_m3: tuple[float, ...]
    mu_liq_pa_s: tuple[float, ...]
    mu_vap_pa_s: tuple[float, ...]
    h_liq_j_kg: tuple[float, ...]
    h_vap_j_kg: tuple[float, ...]
    surface_tension_n_m: tuple[float, ...] | None = None


@dataclass(frozen=True, slots=True)
class SinglePhaseGrid2DSI:
    """Siatka 2D właściwości jednofazowych na osiach (p_pa, delta_t_k) w SI."""

    p_pa: tuple[float, ...]
    delta_t_k: tuple[float, ...]
    rho_kg_m3: tuple[tuple[float, ...], ...]
    mu_pa_s: tuple[tuple[float, ...], ...]
    h_j_kg: tuple[tuple[float, ...], ...]
    s_j_kg_k: tuple[tuple[float, ...], ...]


@dataclass(frozen=True, slots=True)
class OfflineFluidTableSI:
    """Kompletna karta właściwości offline czynnika w SI."""

    fluid: str
    saturation: SaturationTable1DSI
    subcooled_liquid: SinglePhaseGrid2DSI
    superheated_vapor: SinglePhaseGrid2DSI

    def __post_init__(self) -> None:
        validate_offline_table_si(self)


def _as_finite_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise OfflineTableError(f"{name} musi być liczbą rzeczywistą, otrzymano: {value!r}")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise OfflineTableError(f"{name} musi być wartością skończoną, otrzymano: {value!r}")
    return numeric


def _check_axis(axis: tuple[float, ...], name: str, *, require_positive: bool = False) -> None:
    if len(axis) < 2:
        raise OfflineTableError(f"Oś {name} musi mieć co najmniej 2 punkty.")
    prev = _as_finite_float(axis[0], f"{name}[0]")
    if require_positive and prev <= 0.0:
        raise OfflineTableError(f"Oś {name} musi mieć wartości dodatnie, otrzymano: {prev}")
    for idx in range(1, len(axis)):
        curr = _as_finite_float(axis[idx], f"{name}[{idx}]")
        if curr <= prev:
            raise OfflineTableError(f"Oś {name} musi być ściśle rosnąca (indeks {idx}).")
        prev = curr


def _check_vec_1d(
    vec: tuple[float, ...],
    expected_len: int,
    name: str,
    *,
    min_val: float | None = None,
    strict_min: bool = False,
) -> None:
    if len(vec) != expected_len:
        raise OfflineTableError(f"Wektor {name} ma długość {len(vec)}, oczekiwano {expected_len}.")
    for idx, raw in enumerate(vec):
        val = _as_finite_float(raw, f"{name}[{idx}]")
        if min_val is not None and (val <= min_val if strict_min else val < min_val):
            raise OfflineTableError(f"Nieprawidłowa wartość {name}[{idx}] = {val}.")


def _check_grid_2d(
    grid: SinglePhaseGrid2DSI, p_sat_min: float, p_sat_max: float, label: str
) -> None:
    _check_axis(grid.p_pa, f"{label}.p_pa", require_positive=True)
    _check_axis(grid.delta_t_k, f"{label}.delta_t_k")
    if abs(grid.delta_t_k[0]) > REL_TOLERANCE:
        raise OfflineTableError(f"{label}.delta_t_k[0] musi wynosić 0.0 (linia nasycenia).")
    tol_lo = REL_TOLERANCE * max(1.0, abs(p_sat_min))
    tol_hi = REL_TOLERANCE * max(1.0, abs(p_sat_max))
    if grid.p_pa[0] < p_sat_min - tol_lo or grid.p_pa[-1] > p_sat_max + tol_hi:
        raise OfflineTableError(f"Zakres ciśnień {label} wykracza poza krzywą nasycenia.")
    n_p, n_dt = len(grid.p_pa), len(grid.delta_t_k)
    for field_name, matrix, strict_pos in (
        ("rho_kg_m3", grid.rho_kg_m3, True),
        ("mu_pa_s", grid.mu_pa_s, True),
        ("h_j_kg", grid.h_j_kg, False),
        ("s_j_kg_k", grid.s_j_kg_k, False),
    ):
        if len(matrix) != n_p:
            raise OfflineTableError(f"{label}.{field_name}: niezgodna liczba wierszy ciśnień.")
        for i, row in enumerate(matrix):
            _check_vec_1d(
                row,
                n_dt,
                f"{label}.{field_name}[{i}]",
                min_val=0.0 if strict_pos else None,
                strict_min=strict_pos,
            )


def validate_offline_table_si(table: OfflineFluidTableSI) -> None:
    """Waliduje spójność geometryczną i fizyczną tablicy offline w SI."""
    if not isinstance(table.fluid, str) or not table.fluid.strip():
        raise OfflineTableError("Nazwa czynnika w tablicy offline nie może być pusta.")
    sat = table.saturation
    _check_axis(sat.p_pa, "saturation.p_pa", require_positive=True)
    n_p = len(sat.p_pa)
    _check_vec_1d(sat.t_bubble_k, n_p, "saturation.t_bubble_k", min_val=0.0, strict_min=True)
    _check_vec_1d(sat.t_dew_k, n_p, "saturation.t_dew_k", min_val=0.0, strict_min=True)
    _check_vec_1d(sat.rho_liq_kg_m3, n_p, "saturation.rho_liq_kg_m3", min_val=0.0, strict_min=True)
    _check_vec_1d(sat.rho_vap_kg_m3, n_p, "saturation.rho_vap_kg_m3", min_val=0.0, strict_min=True)
    _check_vec_1d(sat.mu_liq_pa_s, n_p, "saturation.mu_liq_pa_s", min_val=0.0, strict_min=True)
    _check_vec_1d(sat.mu_vap_pa_s, n_p, "saturation.mu_vap_pa_s", min_val=0.0, strict_min=True)
    _check_vec_1d(sat.h_liq_j_kg, n_p, "saturation.h_liq_j_kg")
    _check_vec_1d(sat.h_vap_j_kg, n_p, "saturation.h_vap_j_kg")
    if sat.surface_tension_n_m is not None:
        _check_vec_1d(sat.surface_tension_n_m, n_p, "saturation.surface_tension_n_m", min_val=0.0)
    for i in range(n_p):
        if sat.t_dew_k[i] < sat.t_bubble_k[i]:
            raise OfflineTableError(f"t_dew_k < t_bubble_k w węźle {i}.")
        if sat.h_vap_j_kg[i] <= sat.h_liq_j_kg[i]:
            raise OfflineTableError(f"h_vap_j_kg <= h_liq_j_kg w węźle {i}.")
    _check_grid_2d(table.subcooled_liquid, sat.p_pa[0], sat.p_pa[-1], "subcooled_liquid")
    _check_grid_2d(table.superheated_vapor, sat.p_pa[0], sat.p_pa[-1], "superheated_vapor")


def _clamp_axis(value: float, axis: tuple[float, ...], name: str) -> float:
    x = _as_finite_float(value, name)
    x_min, x_max = axis[0], axis[-1]
    tol_min = REL_TOLERANCE * max(1.0, abs(x_min))
    tol_max = REL_TOLERANCE * max(1.0, abs(x_max))
    if x < x_min - tol_min or x > x_max + tol_max:
        raise OfflineTableError(
            f"{name}={x} poza zakresem tablicy [{x_min}, {x_max}] (zakaz ekstrapolacji)."
        )
    return min(max(x, x_min), x_max)


def _pchip_eval(xs: tuple[float, ...], ys: tuple[float, ...], x: float) -> float:
    n = len(xs)
    if n == 2:
        t = (x - xs[0]) / (xs[1] - xs[0])
        return ys[0] + t * (ys[1] - ys[0])
    h = [xs[k + 1] - xs[k] for k in range(n - 1)]
    d = [(ys[k + 1] - ys[k]) / h[k] for k in range(n - 1)]
    m = [0.0] * n
    for k in range(1, n - 1):
        if d[k - 1] * d[k] > 0.0:
            w1 = 2.0 * h[k] + h[k - 1]
            w2 = h[k] + 2.0 * h[k - 1]
            m[k] = (w1 + w2) / (w1 / d[k - 1] + w2 / d[k])
    m0 = ((2.0 * h[0] + h[1]) * d[0] - h[0] * d[1]) / (h[0] + h[1])
    if m0 * d[0] <= 0.0:
        m0 = 0.0
    elif d[0] * d[1] <= 0.0 and abs(m0) > 3.0 * abs(d[0]):
        m0 = 3.0 * d[0]
    m[0] = m0
    mn = ((2.0 * h[-1] + h[-2]) * d[-1] - h[-1] * d[-2]) / (h[-1] + h[-2])
    if mn * d[-1] <= 0.0:
        mn = 0.0
    elif d[-1] * d[-2] <= 0.0 and abs(mn) > 3.0 * abs(d[-1]):
        mn = 3.0 * d[-1]
    m[-1] = mn
    k = min(max(bisect_right(xs, x) - 1, 0), n - 2)
    t = (x - xs[k]) / h[k]
    t2, t3 = t * t, t * t * t
    return (
        (2.0 * t3 - 3.0 * t2 + 1.0) * ys[k]
        + (t3 - 2.0 * t2 + t) * h[k] * m[k]
        + (-2.0 * t3 + 3.0 * t2) * ys[k + 1]
        + (t3 - t2) * h[k] * m[k + 1]
    )


def _bilinear_eval(
    xs: tuple[float, ...],
    ys: tuple[float, ...],
    q: tuple[tuple[float, ...], ...],
    x: float,
    y: float,
) -> float:
    i = min(max(bisect_right(xs, x) - 1, 0), len(xs) - 2)
    j = min(max(bisect_right(ys, y) - 1, 0), len(ys) - 2)
    u = (x - xs[i]) / (xs[i + 1] - xs[i])
    v = (y - ys[j]) / (ys[j + 1] - ys[j])
    return (
        (1.0 - u) * (1.0 - v) * q[i][j]
        + u * (1.0 - v) * q[i + 1][j]
        + (1.0 - u) * v * q[i][j + 1]
        + u * v * q[i + 1][j + 1]
    )


def offline_saturation_from_pressure_si(
    table: OfflineFluidTableSI, p_abs_pa: float
) -> SaturationStateSI:
    """Wyznacza stan nasycenia z tablicy 1D (PCHIP) dla zadanego ciśnienia."""
    sat = table.saturation
    p = _clamp_axis(p_abs_pa, sat.p_pa, "p_abs_pa")
    t_bubble = _pchip_eval(sat.p_pa, sat.t_bubble_k, p)
    t_dew = _pchip_eval(sat.p_pa, sat.t_dew_k, p)
    h_liq = _pchip_eval(sat.p_pa, sat.h_liq_j_kg, p)
    h_vap = _pchip_eval(sat.p_pa, sat.h_vap_j_kg, p)
    sigma = (
        _pchip_eval(sat.p_pa, sat.surface_tension_n_m, p)
        if sat.surface_tension_n_m is not None
        else None
    )
    return SaturationStateSI(
        fluid=table.fluid,
        p_sat_pa=p,
        t_bubble_k=t_bubble,
        t_dew_k=t_dew,
        glide_k=max(0.0, t_dew - t_bubble),
        rho_liq_kg_m3=_pchip_eval(sat.p_pa, sat.rho_liq_kg_m3, p),
        rho_vap_kg_m3=_pchip_eval(sat.p_pa, sat.rho_vap_kg_m3, p),
        mu_liq_pa_s=_pchip_eval(sat.p_pa, sat.mu_liq_pa_s, p),
        mu_vap_pa_s=_pchip_eval(sat.p_pa, sat.mu_vap_pa_s, p),
        h_liq_j_kg=h_liq,
        h_vap_j_kg=h_vap,
        h_vap_latent_j_kg=h_vap - h_liq,
        surface_tension_n_m=sigma,
        is_supercritical=False,
    )


def _sat_ref_temp(state: SaturationStateSI, ref: SaturationReference) -> float:
    if ref is SaturationReference.DEW:
        return state.t_dew_k
    if ref is SaturationReference.BUBBLE:
        return state.t_bubble_k
    return 0.5 * (state.t_bubble_k + state.t_dew_k)


def offline_saturation_from_temperature_si(
    table: OfflineFluidTableSI,
    t_sat_k: float,
    reference: SaturationReference = SaturationReference.DEW,
) -> SaturationStateSI:
    """Wyznacza stan nasycenia z tablicy dla zadanej temperatury metodą bisekcji."""
    if not isinstance(reference, SaturationReference):
        raise OfflineTableError(f"Nieprawidłowy punkt odniesienia nasycenia: {reference!r}")
    sat = table.saturation
    if reference is SaturationReference.DEW:
        t_nodes = sat.t_dew_k
    elif reference is SaturationReference.BUBBLE:
        t_nodes = sat.t_bubble_k
    else:
        t_nodes = tuple(0.5 * (b + d) for b, d in zip(sat.t_bubble_k, sat.t_dew_k, strict=True))
    t_target = _clamp_axis(t_sat_k, t_nodes, "t_sat_k")
    p_lo, p_hi = sat.p_pa[0], sat.p_pa[-1]
    p_mid = 0.5 * (p_lo + p_hi)
    for _ in range(64):
        p_mid = 0.5 * (p_lo + p_hi)
        t_mid = _sat_ref_temp(offline_saturation_from_pressure_si(table, p_mid), reference)
        if abs(t_mid - t_target) <= 1e-5:
            break
        if t_mid < t_target:
            p_lo = p_mid
        else:
            p_hi = p_mid
    return offline_saturation_from_pressure_si(table, p_mid)


def _eval_single_phase(
    table: OfflineFluidTableSI,
    grid: SinglePhaseGrid2DSI,
    p_abs_pa: float,
    delta_t_k: float,
    t_k: float,
    phase: PhaseRegion,
    quality: float | None,
) -> FluidStateSI:
    p = _clamp_axis(p_abs_pa, grid.p_pa, "p_abs_pa")
    dt = _clamp_axis(delta_t_k, grid.delta_t_k, "delta_t_k")
    return FluidStateSI(
        fluid=table.fluid,
        p_abs_pa=p,
        t_k=t_k,
        rho_kg_m3=_bilinear_eval(grid.p_pa, grid.delta_t_k, grid.rho_kg_m3, p, dt),
        mu_pa_s=_bilinear_eval(grid.p_pa, grid.delta_t_k, grid.mu_pa_s, p, dt),
        h_j_kg=_bilinear_eval(grid.p_pa, grid.delta_t_k, grid.h_j_kg, p, dt),
        s_j_kg_k=_bilinear_eval(grid.p_pa, grid.delta_t_k, grid.s_j_kg_k, p, dt),
        quality=quality,
        phase=phase,
    )


def offline_state_from_p_subcooling_si(
    table: OfflineFluidTableSI, p_abs_pa: float, subcooling_k: float
) -> FluidStateSI:
    """Wyznacza stan cieczy z siatki 2D dla zadanego ciśnienia i dochłodzenia."""
    grid = table.subcooled_liquid
    p = _clamp_axis(p_abs_pa, grid.p_pa, "p_abs_pa")
    sc = _clamp_axis(subcooling_k, grid.delta_t_k, "subcooling_k")
    sat = offline_saturation_from_pressure_si(table, p)
    phase = PhaseRegion.SATURATED_LIQUID if sc == 0.0 else PhaseRegion.SUBCOOLED_LIQUID
    quality = 0.0 if sc == 0.0 else None
    return _eval_single_phase(table, grid, p, sc, sat.t_bubble_k - sc, phase, quality)


def offline_state_from_p_superheat_si(
    table: OfflineFluidTableSI, p_abs_pa: float, superheat_k: float
) -> FluidStateSI:
    """Wyznacza stan pary z siatki 2D dla zadanego ciśnienia i przegrzania."""
    grid = table.superheated_vapor
    p = _clamp_axis(p_abs_pa, grid.p_pa, "p_abs_pa")
    sh = _clamp_axis(superheat_k, grid.delta_t_k, "superheat_k")
    sat = offline_saturation_from_pressure_si(table, p)
    phase = PhaseRegion.SATURATED_VAPOR if sh == 0.0 else PhaseRegion.SUPERHEATED_VAPOR
    quality = 1.0 if sh == 0.0 else None
    return _eval_single_phase(table, grid, p, sh, sat.t_dew_k + sh, phase, quality)


def offline_state_from_pt_si(
    table: OfflineFluidTableSI,
    p_abs_pa: float,
    t_k: float,
    expected_phase: ExpectedPhase | None = None,
) -> FluidStateSI:
    """Wyznacza stan punktu pracy (p, T) z tablicy offline z ochroną linii nasycenia."""
    if expected_phase is not None and not isinstance(expected_phase, ExpectedPhase):
        raise OfflineTableError(f"Nieprawidłowa oczekiwana faza: {expected_phase!r}")
    t_val = _as_finite_float(t_k, "t_k")
    sat = offline_saturation_from_pressure_si(table, p_abs_pa)
    if sat.glide_k <= ZEOTROPIC_GLIDE_THRESHOLD_K:
        t_sat = 0.5 * (sat.t_bubble_k + sat.t_dew_k)
        if abs(t_val - t_sat) < SATURATION_GUARD_K:
            if expected_phase is None:
                raise OfflineTableError("Niejednoznaczność fazowa w paśmie ochronnym nasycenia.")
            warn = f"Punkt w paśmie ochronnym {SATURATION_GUARD_K} K — odsunięto w głąb fazy."
            if expected_phase is ExpectedPhase.LIQUID:
                base = offline_state_from_p_subcooling_si(table, sat.p_sat_pa, SATURATION_GUARD_K)
            else:
                base = offline_state_from_p_superheat_si(table, sat.p_sat_pa, SATURATION_GUARD_K)
            return replace(base, warnings=(*base.warnings, warn))
        if t_val < t_sat:
            return offline_state_from_p_subcooling_si(
                table, sat.p_sat_pa, max(0.0, sat.t_bubble_k - t_val)
            )
        return offline_state_from_p_superheat_si(table, sat.p_sat_pa, max(0.0, t_val - sat.t_dew_k))
    if sat.t_bubble_k < t_val < sat.t_dew_k:
        x = (t_val - sat.t_bubble_k) / sat.glide_k
        rho = 1.0 / ((1.0 - x) / sat.rho_liq_kg_m3 + x / sat.rho_vap_kg_m3)
        h = (1.0 - x) * sat.h_liq_j_kg + x * sat.h_vap_j_kg
        liq, vap = table.subcooled_liquid, table.superheated_vapor
        p_l = _clamp_axis(sat.p_sat_pa, liq.p_pa, "p_abs_pa")
        p_v = _clamp_axis(sat.p_sat_pa, vap.p_pa, "p_abs_pa")
        s_l = _bilinear_eval(liq.p_pa, liq.delta_t_k, liq.s_j_kg_k, p_l, 0.0)
        s_v = _bilinear_eval(vap.p_pa, vap.delta_t_k, vap.s_j_kg_k, p_v, 0.0)
        return FluidStateSI(
            fluid=table.fluid,
            p_abs_pa=sat.p_sat_pa,
            t_k=t_val,
            rho_kg_m3=rho,
            mu_pa_s=None,
            h_j_kg=h,
            s_j_kg_k=(1.0 - x) * s_l + x * s_v,
            quality=x,
            phase=PhaseRegion.TWO_PHASE,
        )
    if t_val <= sat.t_bubble_k:
        return offline_state_from_p_subcooling_si(table, sat.p_sat_pa, sat.t_bubble_k - t_val)
    return offline_state_from_p_superheat_si(table, sat.p_sat_pa, t_val - sat.t_dew_k)


def _grid_to_dict(grid: SinglePhaseGrid2DSI) -> dict[str, Any]:
    return {
        "p_pa": list(grid.p_pa),
        "delta_t_k": list(grid.delta_t_k),
        "rho_kg_m3": [list(r) for r in grid.rho_kg_m3],
        "mu_pa_s": [list(r) for r in grid.mu_pa_s],
        "h_j_kg": [list(r) for r in grid.h_j_kg],
        "s_j_kg_k": [list(r) for r in grid.s_j_kg_k],
    }


def offline_table_to_dict(table: OfflineFluidTableSI) -> dict[str, Any]:
    """Serializuje tablicę offline do słownika zgodnego z JSON."""
    sat = table.saturation
    return {
        "fluid": table.fluid,
        "saturation": {
            "p_pa": list(sat.p_pa),
            "t_bubble_k": list(sat.t_bubble_k),
            "t_dew_k": list(sat.t_dew_k),
            "rho_liq_kg_m3": list(sat.rho_liq_kg_m3),
            "rho_vap_kg_m3": list(sat.rho_vap_kg_m3),
            "mu_liq_pa_s": list(sat.mu_liq_pa_s),
            "mu_vap_pa_s": list(sat.mu_vap_pa_s),
            "h_liq_j_kg": list(sat.h_liq_j_kg),
            "h_vap_j_kg": list(sat.h_vap_j_kg),
            "surface_tension_n_m": (
                list(sat.surface_tension_n_m) if sat.surface_tension_n_m is not None else None
            ),
        },
        "subcooled_liquid": _grid_to_dict(table.subcooled_liquid),
        "superheated_vapor": _grid_to_dict(table.superheated_vapor),
    }


def _to_1d_tuple(raw: object, name: str) -> tuple[float, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise OfflineTableError(f"Pole {name} musi być listą liczb.")
    return tuple(_as_finite_float(v, f"{name}[{i}]") for i, v in enumerate(raw))


def _to_2d_tuple(raw: object, name: str) -> tuple[tuple[float, ...], ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        raise OfflineTableError(f"Pole {name} musi być macierzą 2D.")
    return tuple(_to_1d_tuple(row, f"{name}[{i}]") for i, row in enumerate(raw))


def _grid_from_dict(raw: object, name: str) -> SinglePhaseGrid2DSI:
    if not isinstance(raw, Mapping):
        raise OfflineTableError(f"Sekcja {name} musi być słownikiem.")
    return SinglePhaseGrid2DSI(
        p_pa=_to_1d_tuple(raw["p_pa"], f"{name}.p_pa"),
        delta_t_k=_to_1d_tuple(raw["delta_t_k"], f"{name}.delta_t_k"),
        rho_kg_m3=_to_2d_tuple(raw["rho_kg_m3"], f"{name}.rho_kg_m3"),
        mu_pa_s=_to_2d_tuple(raw["mu_pa_s"], f"{name}.mu_pa_s"),
        h_j_kg=_to_2d_tuple(raw["h_j_kg"], f"{name}.h_j_kg"),
        s_j_kg_k=_to_2d_tuple(raw["s_j_kg_k"], f"{name}.s_j_kg_k"),
    )


def offline_table_from_dict(payload: Mapping[str, Any]) -> OfflineFluidTableSI:
    """Odtwarza i waliduje tablicę offline ze słownika (np. po json.loads)."""
    if not isinstance(payload, Mapping):
        raise OfflineTableError("Payload tablicy offline musi być słownikiem.")
    try:
        sat_raw = payload["saturation"]
        if not isinstance(sat_raw, Mapping):
            raise OfflineTableError("Sekcja saturation musi być słownikiem.")
        sigma_raw = sat_raw.get("surface_tension_n_m")
        sat = SaturationTable1DSI(
            p_pa=_to_1d_tuple(sat_raw["p_pa"], "saturation.p_pa"),
            t_bubble_k=_to_1d_tuple(sat_raw["t_bubble_k"], "saturation.t_bubble_k"),
            t_dew_k=_to_1d_tuple(sat_raw["t_dew_k"], "saturation.t_dew_k"),
            rho_liq_kg_m3=_to_1d_tuple(sat_raw["rho_liq_kg_m3"], "saturation.rho_liq_kg_m3"),
            rho_vap_kg_m3=_to_1d_tuple(sat_raw["rho_vap_kg_m3"], "saturation.rho_vap_kg_m3"),
            mu_liq_pa_s=_to_1d_tuple(sat_raw["mu_liq_pa_s"], "saturation.mu_liq_pa_s"),
            mu_vap_pa_s=_to_1d_tuple(sat_raw["mu_vap_pa_s"], "saturation.mu_vap_pa_s"),
            h_liq_j_kg=_to_1d_tuple(sat_raw["h_liq_j_kg"], "saturation.h_liq_j_kg"),
            h_vap_j_kg=_to_1d_tuple(sat_raw["h_vap_j_kg"], "saturation.h_vap_j_kg"),
            surface_tension_n_m=(
                _to_1d_tuple(sigma_raw, "saturation.surface_tension_n_m")
                if sigma_raw is not None
                else None
            ),
        )
        return OfflineFluidTableSI(
            fluid=payload["fluid"],
            saturation=sat,
            subcooled_liquid=_grid_from_dict(payload["subcooled_liquid"], "subcooled_liquid"),
            superheated_vapor=_grid_from_dict(payload["superheated_vapor"], "superheated_vapor"),
        )
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, OfflineTableError):
            raise
        raise OfflineTableError(f"Błąd deserializacji tablicy offline: {exc}") from exc
