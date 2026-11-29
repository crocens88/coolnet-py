from __future__ import annotations

# [M4.6] Added json and coolnet.project imports to integrate multi-zone project
# templates, atomic persistence, Level-B network evaluation, and unit conversion
# in the CLI while preserving every single-pipe helper and signature intact.
import argparse
import json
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
from coolnet.core.refrigeration_diag import PipelineZone
from coolnet.core.secondary_fluids import (
    SecondaryFluidError,
    SecondaryFluidType,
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
    temp_delta_from_si,
    temp_delta_to_si,
    temp_from_si,
    temp_to_si,
    to_si,
)
from coolnet.core.validation import InputValidationError
from coolnet.project.models import CoolNetProjectSI, ProjectModelError, ProjectZoneSI
from coolnet.project.persistence import (
    ProjectPersistenceError,
    load_project_file,
    save_project_file,
)
from coolnet.project.runner import (
    ProjectCalculationReportSI,
    ZoneCalculationReportSI,
    ZoneRunStatus,
    evaluate_project_si,
)
from coolnet.project.templates import (
    create_project_from_template_si,
    list_factory_templates,
)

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
    # [M4.6] Made subparsers optional on the root parser and registered non-conflicting
    # project-mode flags (--list-templates, --init-template, --project-out, --project,
    # --json). Existing subcommands (pipes, fittings, calc) remain 100% compatible.
    parser.add_argument(
        "--list-templates",
        action="store_true",
        help="Wyswietl dostepne szablony fabryczne projektu sieciowego.",
    )
    parser.add_argument(
        "--init-template",
        type=str,
        default=None,
        metavar="ID",
        help="Utworz projekt z szablonu fabrycznego o podanym ID.",
    )
    parser.add_argument(
        "--project-out",
        type=str,
        default=None,
        metavar="PATH",
        help="Sciezka docelowa zapisu pliku .coolnet.json dla --init-template.",
    )
    parser.add_argument(
        "--project",
        type=str,
        default=None,
        metavar="PATH",
        help="Wczytaj i przelicz wielostrefowy projekt .coolnet.json.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Wypisz raport projektu sieciowego w formacie JSON (z flaga --project).",
    )
    sub = parser.add_subparsers(dest="command", required=False)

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

    p_gui = sub.add_parser("gui", help="Uruchom graficzny interfejs CoolNet-Py.")
    p_gui.add_argument(
        "--project",
        dest="gui_project",
        type=str,
        default=None,
        metavar="PATH",
        help="Sciezka projektu .coolnet.json do otwarcia w GUI.",
    )
    p_gui.add_argument(
        "--template",
        dest="gui_template",
        type=str,
        default=None,
        metavar="ID",
        help="ID szablonu fabrycznego do zaladowania na starcie GUI.",
    )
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


# [M4.6] Added display conversion (project_report_to_display_dict), tabular console
# formatter (format_project_report), and project CLI handlers (--list-templates,
# --init-template/--project-out, --project [--json]) with full domain error handling.
def _format_zone_medium(zone: ProjectZoneSI) -> str:
    if zone.fluid_name is not None:
        return zone.fluid_name
    if zone.secondary_fluid is not None:
        carrier = zone.secondary_fluid.carrier
        carrier_str = (
            carrier.value if isinstance(carrier, SecondaryFluidType) else str(carrier)
        )
        return f"{carrier_str} ({zone.secondary_fluid.mass_fraction * 100.0:.1f}%)"
    return "-"


def _validate_preferences_units(project: CoolNetProjectSI) -> None:
    prefs = project.preferences
    pressure_state_from_si(
        STANDARD_ATMOSPHERE_PA, prefs.pressure_unit, p_atm_pa=prefs.p_atm_pa
    )
    pressure_delta_from_si(0.0, prefs.pressure_drop_unit)
    temp_from_si(273.15, prefs.temperature_unit)
    temp_delta_from_si(0.0, prefs.temp_delta_unit)
    from_si(0.0, prefs.length_unit, QuantityCategory.LENGTH)
    from_si(0.0, prefs.diameter_unit, QuantityCategory.LENGTH)
    from_si(0.0, prefs.mass_flow_unit, QuantityCategory.MASS_FLOW)
    from_si(0.0, prefs.power_unit, QuantityCategory.POWER)


def _zone_report_to_display_dict(
    project: CoolNetProjectSI,
    zone_rep: ZoneCalculationReportSI,
) -> dict[str, Any]:
    prefs = project.preferences
    proj_zone = project.get_zone(zone_rep.zone_id)
    issues_list = [
        {
            "severity": iss.severity.value.upper(),
            "code": iss.code,
            "field": iss.field,
            "message": iss.message,
        }
        for iss in zone_rep.issues
    ]
    base: dict[str, Any] = {
        "zone_id": zone_rep.zone_id,
        "zone_name": zone_rep.zone_name,
        "zone_type": zone_rep.zone_type.value,
        "medium": _format_zone_medium(proj_zone),
        "status": zone_rep.status.value,
        "error_message": zone_rep.error_message,
        "issues": issues_list,
    }
    if (
        zone_rep.status != ZoneRunStatus.SOLVED
        or zone_rep.solution is None
        or zone_rep.diagnostics is None
        or zone_rep.validated_network is None
    ):
        base.update(
            {
                "archetype": None,
                "pressure_mode": None,
                "iterations": None,
                "is_diagnostics_ok": False,
                "total_fluid_charge_kg": None,
                "total_internal_volume_l": None,
                "nodes": [],
                "edges": [],
                "critical_path": None,
            }
        )
        return base

    sol = zone_rep.solution
    diag = zone_rep.diagnostics
    vnet = zone_rep.validated_network

    nodes_out = [
        {
            "node_id": n.node_id,
            "role": n.role.value,
            "label": vnet.get_node(n.node_id).label,
            "elevation": from_si(n.elevation_m, prefs.length_unit, QuantityCategory.LENGTH),
            "pressure": pressure_state_from_si(
                n.p_abs_pa, prefs.pressure_unit, p_atm_pa=prefs.p_atm_pa
            ),
            "temperature": temp_from_si(n.t_k, prefs.temperature_unit),
            "mass_flow": from_si(
                n.nominal_mass_flow_kg_s, prefs.mass_flow_unit, QuantityCategory.MASS_FLOW
            ),
            "phase": None if n.phase is None else n.phase.value,
            "is_active": n.is_active,
            "pressure_reserve": (
                None
                if n.pressure_reserve_pa is None
                else pressure_delta_from_si(n.pressure_reserve_pa, prefs.pressure_drop_unit)
            ),
        }
        for n in sol.nodes
    ]

    edges_out: list[dict[str, Any]] = []
    for e in sol.edges:
        te = vnet.get_edge(e.edge_id)
        ed = diag.get_edge_summary(e.edge_id)
        if e.single_phase_result is not None:
            v_max = e.single_phase_result.v_max_m_s
        elif e.two_phase_result is not None:
            v_max = max(
                e.two_phase_result.inlet.v_hom_m_s,
                e.two_phase_result.outlet.v_hom_m_s,
            )
        else:
            v_max = 0.0

        dt_sat_k: float | None = None
        if ed.segment_diagnostics is not None:
            sat_d = ed.segment_diagnostics.saturation_diag
            dt_sat_k = (
                sat_d.delta_t_sat_friction_k
                if zone_rep.zone_type == PipelineZone.LIQUID
                else sat_d.delta_t_sat_tot_k
            )
        elif e.two_phase_result is not None:
            dt_sat_k = e.two_phase_result.delta_t_sat_dew_k

        edges_out.append(
            {
                "edge_id": e.edge_id,
                "source_node_id": e.source_node_id,
                "target_node_id": e.target_node_id,
                "pipe_id": te.pipe.pipe_id,
                "pipe_label": te.pipe.label,
                "inner_diameter": from_si(
                    te.pipe.inner_diameter_m, prefs.diameter_unit, QuantityCategory.LENGTH
                ),
                "length": from_si(te.length_m, prefs.length_unit, QuantityCategory.LENGTH),
                "elevation_change": from_si(
                    te.elevation_change_m, prefs.length_unit, QuantityCategory.LENGTH
                ),
                "mass_flow": from_si(
                    e.nominal_mass_flow_kg_s, prefs.mass_flow_unit, QuantityCategory.MASS_FLOW
                ),
                "v_max_m_s": v_max,
                "delta_p_friction": pressure_delta_from_si(
                    e.delta_p_friction_pa, prefs.pressure_drop_unit
                ),
                "delta_p_tot": pressure_delta_from_si(
                    e.delta_p_tot_pa, prefs.pressure_drop_unit
                ),
                "delta_t_sat": (
                    None
                    if dt_sat_k is None
                    else temp_delta_from_si(dt_sat_k, prefs.temp_delta_unit)
                ),
                "fluid_charge_kg": ed.fluid_charge_kg,
                "status": "OK" if ed.is_edge_ok else "ALARM",
                "is_active": e.is_active,
            }
        )

    cp = diag.critical_path
    crit_dict = {
        "leaf_node_id": cp.leaf_node_id,
        "node_ids": list(cp.node_ids),
        "edge_ids": list(cp.edge_ids),
        "total_length": from_si(cp.total_length_m, prefs.length_unit, QuantityCategory.LENGTH),
        "delta_p_friction": pressure_delta_from_si(
            cp.delta_p_friction_pa, prefs.pressure_drop_unit
        ),
        "delta_p_tot": pressure_delta_from_si(cp.delta_p_tot_pa, prefs.pressure_drop_unit),
        "delta_t_sat_tot": (
            None
            if cp.delta_t_sat_tot_k is None
            else temp_delta_from_si(cp.delta_t_sat_tot_k, prefs.temp_delta_unit)
        ),
        "delta_t_sat_friction": (
            None
            if cp.delta_t_sat_friction_k is None
            else temp_delta_from_si(cp.delta_t_sat_friction_k, prefs.temp_delta_unit)
        ),
        "outlet_subcooling": (
            None
            if cp.outlet_subcooling_k is None
            else temp_delta_from_si(cp.outlet_subcooling_k, prefs.temp_delta_unit)
        ),
    }

    base.update(
        {
            "archetype": sol.archetype.value,
            "pressure_mode": sol.pressure_mode.value,
            "iterations": sol.iterations,
            "is_diagnostics_ok": diag.is_all_ok,
            "total_fluid_charge_kg": diag.total_fluid_charge_kg,
            "total_internal_volume_l": from_si(
                diag.total_internal_volume_m3, "L", QuantityCategory.VOLUME
            ),
            "nodes": nodes_out,
            "edges": edges_out,
            "critical_path": crit_dict,
        }
    )
    return base


def project_report_to_display_dict(
    project: CoolNetProjectSI,
    report: ProjectCalculationReportSI,
) -> dict[str, Any]:
    """Konwertuje raport obliczeniowy projektu SI do slownika jednostek prezentacji."""
    if not isinstance(project, CoolNetProjectSI):
        raise ValueError("Parametr 'project' musi byc instancja CoolNetProjectSI.")
    if not isinstance(report, ProjectCalculationReportSI):
        raise ValueError("Parametr 'report' musi byc instancja ProjectCalculationReportSI.")
    if project.metadata.project_id != report.project_id:
        raise ValueError("Niezgodnosc project_id miedzy dokumentem projektu a raportem.")

    _validate_preferences_units(project)
    prefs = project.preferences
    return {
        "project_id": report.project_id,
        "project_name": report.project_name,
        "author": project.metadata.author,
        "solved_count": report.solved_count,
        "not_ready_count": report.not_ready_count,
        "failed_count": report.failed_count,
        "is_all_solved": report.is_all_solved,
        "is_all_diagnostics_ok": report.is_all_diagnostics_ok,
        "units": {
            "p_atm_pa": prefs.p_atm_pa,
            "pressure": prefs.pressure_unit,
            "pressure_drop": prefs.pressure_drop_unit,
            "temperature": prefs.temperature_unit,
            "temp_delta": prefs.temp_delta_unit,
            "length": prefs.length_unit,
            "diameter": prefs.diameter_unit,
            "mass_flow": prefs.mass_flow_unit,
            "power": prefs.power_unit,
        },
        "zones": [_zone_report_to_display_dict(project, zr) for zr in report.zone_reports],
    }


def format_project_report(payload: Mapping[str, Any]) -> str:
    """Generuje czytelny raport tabelaryczny wielostrefowego projektu w konsoli."""
    u = payload["units"]
    p_u = u["pressure"]
    dp_u = u["pressure_drop"]
    t_u = u["temperature"]
    dt_u = u["temp_delta"]
    l_u = u["length"]
    d_u = u["diameter"]
    f_u = u["mass_flow"]

    zones = payload.get("zones", ())
    diag_state = "OK" if payload["is_all_diagnostics_ok"] else "ALARM/UWAGI"
    lines: list[str] = [
        "=== RAPORT PROJEKTU SIECIOWEGO (CoolNet-Py) ===",
        f"Projekt:       {payload['project_name']} [id={payload['project_id']}]",
        f"Podsumowanie:  strefy={len(zones)} (SOLVED={payload['solved_count']}, "
        f"NOT_READY={payload['not_ready_count']}, FAILED={payload['failed_count']}) "
        f"| diagnostyka={diag_state}",
        f"Jednostki:     p={p_u} (p_atm={u['p_atm_pa']:.0f} Pa), dp={dp_u}, T={t_u}, "
        f"dT={dt_u}, L={l_u}, dw={d_u}, m_dot={f_u}",
    ]
    if not zones:
        lines.append("Strefy:        Brak zdefiniowanych stref w projekcie.")
        return "\n".join(lines)

    for z in zones:
        status_up = str(z["status"]).upper()
        lines.append("")
        lines.append(
            f"--- Strefa [{z['zone_id']}] {z['zone_name']} | typ={z['zone_type']} "
            f"| medium={z['medium']} | status={status_up} ---"
        )
        if z["status"] == ZoneRunStatus.SOLVED.value:
            lines.append("Wezly:")
            n_hdr = (
                f"  {'Wezel':<12} | {'Rola':<9} | {'z [' + l_u + ']':>9} | "
                f"{'p [' + p_u + ']':>12} | {'T [' + t_u + ']':>10} | "
                f"{'m_dot [' + f_u + ']':>13}"
            )
            lines.append(n_hdr)
            lines.append("  " + "-" * (len(n_hdr) - 2))
            for n in z["nodes"]:
                lines.append(
                    f"  {n['node_id']:<12} | {n['role']:<9} | {n['elevation']:+9.2f} | "
                    f"{n['pressure']:12.4f} | {n['temperature']:10.2f} | "
                    f"{n['mass_flow']:13.3f}"
                )

            lines.append("Krawedzie:")
            e_hdr = (
                f"  {'Krawedz':<10} | {'Od -> Do':<19} | {'Rura':<16} | "
                f"{'dw [' + d_u + ']':>9} | {'L [' + l_u + ']':>8} | "
                f"{'m_dot [' + f_u + ']':>12} | {'v_max':>7} | "
                f"{'dp_tot [' + dp_u + ']':>13} | {'dT_sat [' + dt_u + ']':>11} | {'Status':<6}"
            )
            lines.append(e_hdr)
            lines.append("  " + "-" * (len(e_hdr) - 2))
            for e in z["edges"]:
                rel = f"{e['source_node_id']}->{e['target_node_id']}"
                dt_str = "-" if e["delta_t_sat"] is None else f"{e['delta_t_sat']:11.3f}"
                lines.append(
                    f"  {e['edge_id']:<10} | {rel:<19} | {e['pipe_id']:<16} | "
                    f"{e['inner_diameter']:9.2f} | {e['length']:8.2f} | "
                    f"{e['mass_flow']:12.3f} | {e['v_max_m_s']:7.2f} | "
                    f"{e['delta_p_tot']:+13.4f} | {dt_str:>11} | {e['status']:<6}"
                )

            cp = z["critical_path"]
            if cp is not None:
                route = " -> ".join(cp["node_ids"])
                cp_dt = (
                    "-"
                    if cp["delta_t_sat_friction"] is None
                    else f"{cp['delta_t_sat_friction']:.3f} {dt_u}"
                )
                lines.append(
                    f"Sciezka krytyczna: {route} (L={cp['total_length']:.2f} {l_u}, "
                    f"dp_fric={cp['delta_p_friction']:.4f} {dp_u}, "
                    f"dp_tot={cp['delta_p_tot']:+.4f} {dp_u}, dT_sat_f={cp_dt})"
                )
            lines.append(
                f"Ladunek czynnika:  {z['total_fluid_charge_kg']:.4f} kg "
                f"(V_wew={z['total_internal_volume_l']:.3f} L)"
            )
            if z["issues"]:
                lines.append("Ostrzezenia i diagnostyka:")
                for iss in z["issues"]:
                    fld = f" ({iss['field']})" if iss["field"] else ""
                    lines.append(f"  - [{iss['severity']}] {iss['code']}{fld}: {iss['message']}")
        else:
            lines.append("Wykaz problemow strefy:")
            if z["issues"]:
                for iss in z["issues"]:
                    fld = f" ({iss['field']})" if iss["field"] else ""
                    lines.append(f"  - [{iss['severity']}] {iss['code']}{fld}: {iss['message']}")
            elif z.get("error_message"):
                lines.append(f"  - {z['error_message']}")
    return "\n".join(lines)


def _cmd_list_templates(out: TextIO) -> None:
    for info in list_factory_templates():
        out.write(
            f"{info.template_id.value:<28} | zones={info.zone_count} | "
            f"{info.title} - {info.description}\n"
        )


def _cmd_init_template(
    repo: CatalogRepository,
    template_id: str,
    project_out: str,
    out: TextIO,
) -> None:
    project = create_project_from_template_si(template_id, repo=repo)
    saved_path = save_project_file(project, project_out)
    out.write(
        f"Utworzono projekt '{project.metadata.name}' "
        f"(szablon={template_id}, strefy={len(project.zones)}) -> {saved_path}\n"
    )


def _cmd_project(project_path: str, *, use_json: bool, out: TextIO) -> int:
    project = load_project_file(project_path)
    report = evaluate_project_si(project)
    payload = project_report_to_display_dict(project, report)
    if use_json:
        out.write(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    else:
        out.write(format_project_report(payload) + "\n")
    return EXIT_OK if report.failed_count == 0 else EXIT_DOMAIN_ERROR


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

    has_subcmd = args.command is not None
    has_list_tpl = bool(args.list_templates)
    has_init_tpl = args.init_template is not None or args.project_out is not None
    has_eval_proj = args.project is not None
    active_modes = sum((has_subcmd, has_list_tpl, has_init_tpl, has_eval_proj))

    if active_modes == 0:
        parser.error("Wymagane podanie podkomendy (pipes/fittings/calc) lub opcji projektu.")

    try:
        if active_modes > 1:
            raise ValueError("Nie mozna laczyc wielu trybow pracy CLI jednoczesnie.")
        if args.json and not has_eval_proj:
            raise ValueError("Opcja --json jest dostepna wylacznie z flaga --project.")

        if has_list_tpl:
            _cmd_list_templates(out)
            return EXIT_OK
        if has_init_tpl:
            if args.init_template is None or args.project_out is None:
                raise ValueError(
                    "Inicjalizacja szablonu wymaga podania obu flag: "
                    "--init-template oraz --project-out."
                )
            repo = CatalogRepository()
            _cmd_init_template(repo, args.init_template, args.project_out, out)
            return EXIT_OK
        if has_eval_proj:
            assert args.project is not None
            return _cmd_project(args.project, use_json=bool(args.json), out=out)

        if args.command == "gui":
            from coolnet.ui.main_window import launch_main_window

            launch_main_window(
                project_path=args.gui_project,
                template_id=args.gui_template,
            )
            return EXIT_OK

        repo = CatalogRepository()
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
        ProjectModelError,
        ProjectPersistenceError,
        ValueError,
    ) as exc:
        err.write(f"Błąd [{type(exc).__name__}]: {exc}\n")
        return EXIT_DOMAIN_ERROR


if __name__ == "__main__":
    raise SystemExit(run_cli())