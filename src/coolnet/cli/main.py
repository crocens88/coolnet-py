from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Mapping, Sequence
from typing import Any, Final, TextIO

from coolnet.catalog.losses import InstalledFittingSI
from coolnet.catalog.models import CatalogError
from coolnet.catalog.repository import CatalogRepository
from coolnet.core.hydraulics import HydraulicsError
from coolnet.core.pipe_solver import (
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
    glycol_volume_to_mass_fraction,
    resolve_secondary_fluid_type,
)
from coolnet.core.thermo import ThermoError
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

EXIT_OK: Final[int] = 0
EXIT_DOMAIN_ERROR: Final[int] = 2


def parse_fitting_token(token: str) -> tuple[str, int]:
    cleaned = token.strip()
    if not cleaned:
        raise ValueError("Token kształtki nie może być pusty.")
    parts = cleaned.split(":")
    if len(parts) > 2:
        raise ValueError(f"Nieprawidłowy format kształtki '{token}' (oczekiwano 'id' lub 'id:n').")
    fitting_id = parts[0].strip()
    if not fitting_id:
        raise ValueError(f"Brak identyfikatora kształtki w '{token}'.")
    if len(parts) == 1:
        return fitting_id, 1
    count_str = parts[1].strip()
    try:
        count = int(count_str)
    except ValueError as exc:
        raise ValueError(f"Nieprawidłowa liczba sztuk '{count_str}' dla '{fitting_id}'.") from exc
    if count < 1:
        raise ValueError(f"Liczba sztuk kształtki musi być >= 1, podano {count}.")
    return fitting_id, count


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="coolnet",
        description="Kalkulator hydrauliczny pojedynczego odcinka rurociągu (CoolNet-Py).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_pipes = sub.add_parser("pipes", help="Wyświetl katalog rur fabrycznych.")
    p_pipes.add_argument("--material", type=str, default=None, help="Filtr po ID materiału.")

    p_fit = sub.add_parser("fittings", help="Wyświetl katalog kształtek i armatury.")
    p_fit.add_argument("--category", type=str, default=None, help="Filtr po kategorii armatury.")

    p_calc = sub.add_parser("calc", help="Policz spadek ciśnienia dla pojedynczego odcinka.")
    p_calc.add_argument("--pipe", required=True, type=str, help="ID rury z katalogu.")
    p_calc.add_argument("--fluid", type=str, default=None, help="Czynnik chłodniczy (np. R134a).")
    p_calc.add_argument("--secondary", type=str, default=None, help="Nośnik: water, MEG, MPG.")
    p_calc.add_argument("--glycol-mass-frac", type=float, default=None, help="Stężenie masowe.")
    p_calc.add_argument(
        "--glycol-vol-frac", type=float, default=None, help="Stężenie objętościowe."
    )
    p_calc.add_argument("--p-in", required=True, type=float, help="Ciśnienie brzegowe.")
    p_calc.add_argument("--p-unit", type=str, default="bar(a)", help="Jednostka ciśnienia wejścia.")
    p_calc.add_argument("--p-atm", type=float, default=STANDARD_ATMOSPHERE_PA, help="p_atm [Pa].")
    p_calc.add_argument("--t-in", type=float, default=None, help="Temperatura brzegowa.")
    p_calc.add_argument("--t-unit", type=str, default="°C", help="Jednostka temperatury wejścia.")
    p_calc.add_argument("--superheat", type=float, default=None, help="Przegrzanie [K lub °C].")
    p_calc.add_argument("--subcooling", type=float, default=None, help="Dochłodzenie [K lub °C].")
    p_calc.add_argument("--enthalpy-j-kg", type=float, default=None, help="Entalpia [J/kg].")
    p_calc.add_argument("--length", required=True, type=float, help="Długość odcinka.")
    p_calc.add_argument("--length-unit", type=str, default="m", help="Jednostka długości.")
    p_calc.add_argument("--dz", type=float, default=0.0, help="Zmiana wysokości dz [m].")
    p_calc.add_argument("--flow", required=True, type=float, help="Strumień masy.")
    p_calc.add_argument("--flow-unit", type=str, default="kg/h", help="Jednostka strumienia masy.")
    p_calc.add_argument(
        "--direction",
        choices=("forward", "backward"),
        default="forward",
        help="Kierunek obliczeń (forward/backward).",
    )
    p_calc.add_argument(
        "--fitting",
        action="append",
        default=[],
        metavar="ID[:COUNT]",
        help="Kształtka katalogowa (można podać wielokrotnie).",
    )
    p_calc.add_argument("--out-p-unit", type=str, default="bar(a)", help="Jednostka ciśnienia wyj.")
    p_calc.add_argument("--out-dp-unit", type=str, default="kPa", help="Jednostka spadku dp wyj.")
    p_calc.add_argument("--out-t-unit", type=str, default="°C", help="Jednostka temperatury wyj.")
    p_calc.add_argument("--out-flow-unit", type=str, default="kg/h", help="Jednostka przepływu.")
    return parser


def run_result_to_display_dict(
    result: PipeSegmentRunResultSI,
    *,
    pipe_id: str,
    pipe_label: str,
    inner_diameter_m: float,
    length_m: float,
    elevation_change_m: float,
    p_unit: str = "bar(a)",
    dp_unit: str = "kPa",
    t_unit: str = "°C",
    flow_unit: str = "kg/h",
    p_atm_pa: float = STANDARD_ATMOSPHERE_PA,
) -> dict[str, Any]:
    return {
        "pipe_id": pipe_id,
        "pipe_label": pipe_label,
        "inner_diameter_mm": from_si(inner_diameter_m, "mm", QuantityCategory.LENGTH),
        "length_m": length_m,
        "elevation_change_m": elevation_change_m,
        "fluid_label": result.fluid_label,
        "direction": result.direction.value,
        "is_compressible": result.is_compressible,
        "num_segments": result.num_segments,
        "units": {"p": p_unit, "dp": dp_unit, "t": t_unit, "flow": flow_unit},
        "mass_flow": from_si(result.mass_flow_kg_s, flow_unit, QuantityCategory.MASS_FLOW),
        "p_in": pressure_state_from_si(result.inlet.p_abs_pa, p_unit, p_atm_pa=p_atm_pa),
        "p_out": pressure_state_from_si(result.outlet.p_abs_pa, p_unit, p_atm_pa=p_atm_pa),
        "t_in": temp_from_si(result.inlet.t_k, t_unit),
        "t_out": temp_from_si(result.outlet.t_k, t_unit),
        "v_in_m_s": result.inlet.velocity_m_s,
        "v_out_m_s": result.outlet.velocity_m_s,
        "v_max_m_s": result.v_max_m_s,
        "mach_max": result.mach_max,
        "re_in": result.inlet.reynolds,
        "re_out": result.outlet.reynolds,
        "regime_in": result.inlet.regime.value,
        "regime_out": result.outlet.regime.value,
        "friction_factor_mean": result.friction_factor_mean,
        "zeta_total": result.zeta_total,
        "delta_p_lin": pressure_delta_from_si(result.delta_p_lin_pa, dp_unit),
        "delta_p_loc": pressure_delta_from_si(result.delta_p_loc_pa, dp_unit),
        "delta_p_friction": pressure_delta_from_si(result.delta_p_friction_pa, dp_unit),
        "delta_p_stat": pressure_delta_from_si(result.delta_p_stat_pa, dp_unit),
        "delta_p_acc": pressure_delta_from_si(result.delta_p_acc_pa, dp_unit),
        "delta_p_tot": pressure_delta_from_si(result.delta_p_tot_pa, dp_unit),
        "unit_friction_drop_pa_m": result.unit_friction_drop_pa_m,
        "warnings": [
            f"[{w.severity.value.upper()}] {w.code}: {w.message}" for w in result.warnings
        ],
    }


def format_run_report(payload: Mapping[str, Any]) -> str:
    u = payload["units"]
    p_u, dp_u, t_u, f_u = u["p"], u["dp"], u["t"], u["flow"]
    mach_str = "-" if payload["mach_max"] is None else f"{payload['mach_max']:.4f}"
    lines = [
        "=== RAPORT HYDRAULICZNY ODCINKA (CoolNet-Py) ===",
        f"Rura:          {payload['pipe_id']} ({payload['pipe_label']}, "
        f"dw={payload['inner_diameter_mm']:.2f} mm)",
        f"Geometria:     L={payload['length_m']:.2f} m, dz={payload['elevation_change_m']:+.2f} m",
        f"Czynnik:       {payload['fluid_label']} | kierunek={payload['direction']} "
        f"| segmenty={payload['num_segments']}",
        f"Przepływ:      {payload['mass_flow']:.3f} {f_u}",
        f"Wlot:          p={payload['p_in']:.4f} {p_u}, T={payload['t_in']:.2f} {t_u}, "
        f"v={payload['v_in_m_s']:.2f} m/s (Re={payload['re_in']:.0f}, {payload['regime_in']})",
        f"Wylot:         p={payload['p_out']:.4f} {p_u}, T={payload['t_out']:.2f} {t_u}, "
        f"v={payload['v_out_m_s']:.2f} m/s (Re={payload['re_out']:.0f}, {payload['regime_out']})",
        f"Ekstrema:      v_max={payload['v_max_m_s']:.2f} m/s, Ma_max={mach_str}",
        f"Spadki [{dp_u}]:  lin={payload['delta_p_lin']:.4f}, loc={payload['delta_p_loc']:.4f}, "
        f"stat={payload['delta_p_stat']:+.4f}, acc={payload['delta_p_acc']:+.4f}, "
        f"TOT={payload['delta_p_tot']:+.4f}",
        f"Opór jedn.:    R={payload['unit_friction_drop_pa_m']:.2f} Pa/m "
        f"(lambda={payload['friction_factor_mean']:.5f}, zeta={payload['zeta_total']:.3f})",
    ]
    warnings = payload.get("warnings", ())
    if warnings:
        lines.append("Ostrzeżenia:")
        lines.extend(f"  - {item}" for item in warnings)
    return "\n".join(lines)


def _normalize_fraction(value: float, name: str) -> float:
    if not math.isfinite(value):
        raise ValueError(f"{name} musi być liczbą skończoną.")
    frac = value / 100.0 if value > 1.0 else value
    if not (0.0 <= frac <= 0.60):
        raise ValueError(f"{name} po normalizacji ({frac:.3f}) musi mieścić się w [0.0, 0.60].")
    return frac


def _cmd_pipes(repo: CatalogRepository, material_id: str | None, out: TextIO) -> None:
    pipes = repo.list_pipes(material_id=material_id)
    for p in pipes:
        dw_mm = from_si(p.inner_diameter_m, "mm", QuantityCategory.LENGTH)
        p_max_bar = pressure_state_from_si(p.max_pressure_pa, "bar(a)")
        out.write(
            f"{p.pipe_id:<22} | {p.material_id:<15} | {p.label:<18} | "
            f"dw={dw_mm:6.2f} mm | p_max={p_max_bar:5.1f} bar(a)\n"
        )


def _cmd_fittings(repo: CatalogRepository, category: str | None, out: TextIO) -> None:
    fittings = repo.list_fittings(category=category)
    for f in fittings:
        out.write(
            f"{f.fitting_id:<24} | {f.category:<12} | {f.model_type.value:<10} | "
            f"val={f.parameter_value:<8g} | {f.name}\n"
        )


def _cmd_calc(repo: CatalogRepository, args: argparse.Namespace, out: TextIO) -> None:
    pipe_snap = repo.snapshot_pipe(args.pipe)
    p_abs_pa = pressure_state_to_si(args.p_in, args.p_unit, p_atm_pa=args.p_atm)
    t_k = None if args.t_in is None else temp_to_si(args.t_in, args.t_unit)
    sh_k = None if args.superheat is None else temp_delta_to_si(args.superheat, args.t_unit)
    sc_k = None if args.subcooling is None else temp_delta_to_si(args.subcooling, args.t_unit)
    length_m = to_si(args.length, args.length_unit, QuantityCategory.LENGTH)
    mass_flow_kg_s = to_si(args.flow, args.flow_unit, QuantityCategory.MASS_FLOW)

    secondary_spec: SecondaryFluidSpecSI | None = None
    if args.secondary is not None:
        if args.glycol_mass_frac is not None and args.glycol_vol_frac is not None:
            raise ValueError("Podaj tylko jedno: --glycol-mass-frac albo --glycol-vol-frac.")
        carrier = resolve_secondary_fluid_type(args.secondary)
        mass_frac = 0.0
        if args.glycol_mass_frac is not None:
            mass_frac = _normalize_fraction(args.glycol_mass_frac, "--glycol-mass-frac")
        elif args.glycol_vol_frac is not None:
            vol_frac = args.glycol_vol_frac
            vol_raw = vol_frac / 100.0 if vol_frac > 1.0 else vol_frac
            mass_frac = glycol_volume_to_mass_fraction(carrier, vol_raw)
        secondary_spec = SecondaryFluidSpecSI(carrier=carrier, mass_fraction=mass_frac)

    installed: list[InstalledFittingSI] = []
    for token in args.fitting:
        fit_id, count = parse_fitting_token(token)
        installed.append(InstalledFittingSI(fitting=repo.snapshot_fitting(fit_id), count=count))

    run_input = PipeSegmentRunInputSI(
        pipe=pipe_snap,
        length_m=length_m,
        mass_flow_kg_s=mass_flow_kg_s,
        boundary=BoundaryStateInputSI(
            p_abs_pa=p_abs_pa,
            t_k=t_k,
            enthalpy_j_kg=args.enthalpy_j_kg,
            superheat_k=sh_k,
            subcooling_k=sc_k,
        ),
        direction=CalculationDirection(args.direction),
        fluid_name=args.fluid,
        secondary_fluid=secondary_spec,
        elevation_change_m=args.dz,
        fittings=tuple(installed),
    )
    result = solve_pipe_segment_si(run_input)
    payload = run_result_to_display_dict(
        result,
        pipe_id=pipe_snap.pipe_id,
        pipe_label=pipe_snap.label,
        inner_diameter_m=pipe_snap.inner_diameter_m,
        length_m=length_m,
        elevation_change_m=args.dz,
        p_unit=args.out_p_unit,
        dp_unit=args.out_dp_unit,
        t_unit=args.out_t_unit,
        flow_unit=args.out_flow_unit,
        p_atm_pa=args.p_atm,
    )
    out.write(format_run_report(payload) + "\n")


def run_cli(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr
    parser = build_cli_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    repo = CatalogRepository()

    try:
        if args.command == "pipes":
            _cmd_pipes(repo, args.material, out)
        elif args.command == "fittings":
            _cmd_fittings(repo, args.category, out)
        elif args.command == "calc":
            _cmd_calc(repo, args, out)
        return EXIT_OK
    except (
        UnitConversionError,
        InputValidationError,
        ThermoError,
        SecondaryFluidError,
        CatalogError,
        HydraulicsError,
        PipeSolverError,
        ValueError,
    ) as exc:
        err.write(f"Błąd [{type(exc).__name__}]: {exc}\n")
        return EXIT_DOMAIN_ERROR


if __name__ == "__main__":
    raise SystemExit(run_cli())