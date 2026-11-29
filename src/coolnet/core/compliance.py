from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from coolnet.catalog.models import PipeSnapshotSI, normalize_fluid_token
from coolnet.core.validation import ValidationIssue, ValidationSeverity


class ComplianceError(ValueError):
    pass


class SafetyGroup(StrEnum):
    A1 = "A1"
    A2L = "A2L"
    A2 = "A2"
    A3 = "A3"
    B1 = "B1"
    B2L = "B2L"
    B2 = "B2"
    B3 = "B3"


class PedFluidGroup(StrEnum):
    GROUP_1 = "group_1"
    GROUP_2 = "group_2"


class PedPhaseState(StrEnum):
    GAS_OR_VAPOR_HIGH_VP = "gas"
    LIQUID_LOW_VP = "liquid"


class PedCategory(StrEnum):
    OUT_OF_SCOPE = "out_of_scope"
    SEP_ART_4_3 = "sep_art_4_3"
    CAT_I = "cat_I"
    CAT_II = "cat_II"
    CAT_III = "cat_III"


class FGasRegulationGroup(StrEnum):
    ANNEX_I_HFC = "annex_I_hfc"
    ANNEX_II_HFO = "annex_II_hfo"
    NATURAL_OR_EXEMPT = "natural_or_exempt"


class AccessCategory(StrEnum):
    GENERAL_A = "a"
    SUPERVISED_B = "b"
    AUTHORIZED_C = "c"


class LocationClass(StrEnum):
    CLASS_I = "I"
    CLASS_II = "II"
    CLASS_III = "III"
    CLASS_IV = "IV"


@dataclass(frozen=True)
class FluidComplianceSpec:
    canonical_token: str
    display_name: str
    safety_group: SafetyGroup
    ped_fluid_group: PedFluidGroup
    ped_phase_state: PedPhaseState
    fgas_group: FGasRegulationGroup
    gwp_100: float
    practical_limit_kg_m3: float | None
    lfl_kg_m3: float | None = None


@dataclass(frozen=True)
class En378ChargeCheckResult:
    total_charge_kg: float
    room_volume_m3: float
    access_category: AccessCategory
    location_class: LocationClass
    safety_group: SafetyGroup
    max_allowed_charge_kg: float | None
    utilization_ratio: float | None
    is_compliant: bool
    note_ascii_pl: str


@dataclass(frozen=True)
class FGasCheckResult:
    fgas_group: FGasRegulationGroup
    total_charge_kg: float
    gwp_100: float
    co2e_tonnes: float
    is_hermetic: bool
    has_leak_detection: bool
    requires_cro_registry: bool
    leak_detection_mandatory: bool
    leak_check_interval_months: int | None
    note_ascii_pl: str


@dataclass(frozen=True)
class PedPipeCheckItem:
    item_id: str
    pipe_label: str
    dn_mm: float
    ps_bar: float
    ps_times_dn: float
    ped_fluid_group: PedFluidGroup
    ped_phase_state: PedPhaseState
    category: PedCategory


@dataclass(frozen=True)
class SystemComplianceReport:
    fluid_spec: FluidComplianceSpec
    en378: En378ChargeCheckResult
    fgas: FGasCheckResult
    ped_items: tuple[PedPipeCheckItem, ...]
    highest_ped_category: PedCategory
    issues: tuple[ValidationIssue, ...] = ()


_DN_SERIES_MM: tuple[int, ...] = (
    6,
    8,
    10,
    12,
    15,
    20,
    25,
    32,
    40,
    50,
    65,
    80,
    100,
    125,
    150,
    200,
    250,
    300,
    350,
    400,
    500,
)

_PED_RANK: dict[PedCategory, int] = {
    PedCategory.OUT_OF_SCOPE: 0,
    PedCategory.SEP_ART_4_3: 1,
    PedCategory.CAT_I: 2,
    PedCategory.CAT_II: 3,
    PedCategory.CAT_III: 4,
}

_FLAM_CAPS_A2_A3: dict[AccessCategory, float] = {
    AccessCategory.GENERAL_A: 1.5,
    AccessCategory.SUPERVISED_B: 2.5,
    AccessCategory.AUTHORIZED_C: 10.0,
}

_G1 = PedFluidGroup.GROUP_1
_G2 = PedFluidGroup.GROUP_2
_GAS = PedPhaseState.GAS_OR_VAPOR_HIGH_VP
_LIQ = PedPhaseState.LIQUID_LOW_VP
_HFC = FGasRegulationGroup.ANNEX_I_HFC
_HFO = FGasRegulationGroup.ANNEX_II_HFO
_NAT = FGasRegulationGroup.NATURAL_OR_EXEMPT

_R1234ZEE_SPEC = FluidComplianceSpec(
    "R1234ZEE", "R1234ze(E)", SafetyGroup.A2L, _G1, _GAS, _HFO, 7.0, 0.061, 0.303
)

_FLUID_SPECS: dict[str, FluidComplianceSpec] = {
    "R744": FluidComplianceSpec("R744", "R744", SafetyGroup.A1, _G2, _GAS, _NAT, 1.0, 0.10),
    "R290": FluidComplianceSpec("R290", "R290", SafetyGroup.A3, _G1, _GAS, _NAT, 3.0, 0.008, 0.038),
    "R600A": FluidComplianceSpec(
        "R600A", "R600a", SafetyGroup.A3, _G1, _GAS, _NAT, 3.0, 0.008, 0.043
    ),
    "R717": FluidComplianceSpec(
        "R717", "R717", SafetyGroup.B2L, _G1, _GAS, _NAT, 0.0, 0.00035, 0.116
    ),
    "R1234YF": FluidComplianceSpec(
        "R1234YF", "R1234yf", SafetyGroup.A2L, _G1, _GAS, _HFO, 4.0, 0.058, 0.289
    ),
    "R1234ZEE": _R1234ZEE_SPEC,
    "R1234ZE(E)": _R1234ZEE_SPEC,
    "R32": FluidComplianceSpec("R32", "R32", SafetyGroup.A2L, _G1, _GAS, _HFC, 675.0, 0.061, 0.307),
    "R454C": FluidComplianceSpec(
        "R454C", "R454C", SafetyGroup.A2L, _G1, _GAS, _HFC, 148.0, 0.058, 0.293
    ),
    "R455A": FluidComplianceSpec(
        "R455A", "R455A", SafetyGroup.A2L, _G1, _GAS, _HFC, 148.0, 0.065, 0.431
    ),
    "R134A": FluidComplianceSpec("R134A", "R134a", SafetyGroup.A1, _G2, _GAS, _HFC, 1430.0, 0.25),
    "R448A": FluidComplianceSpec("R448A", "R448A", SafetyGroup.A1, _G2, _GAS, _HFC, 1387.0, 0.39),
    "R449A": FluidComplianceSpec("R449A", "R449A", SafetyGroup.A1, _G2, _GAS, _HFC, 1397.0, 0.36),
    "R404A": FluidComplianceSpec("R404A", "R404A", SafetyGroup.A1, _G2, _GAS, _HFC, 3922.0, 0.52),
    "R407C": FluidComplianceSpec("R407C", "R407C", SafetyGroup.A1, _G2, _GAS, _HFC, 1774.0, 0.31),
    "R410A": FluidComplianceSpec("R410A", "R410A", SafetyGroup.A1, _G2, _GAS, _HFC, 2088.0, 0.44),
    "R507A": FluidComplianceSpec("R507A", "R507A", SafetyGroup.A1, _G2, _GAS, _HFC, 3985.0, 0.53),
    "R452A": FluidComplianceSpec("R452A", "R452A", SafetyGroup.A1, _G2, _GAS, _HFC, 2140.0, 0.42),
    "WATER": FluidComplianceSpec("WATER", "Water", SafetyGroup.A1, _G2, _LIQ, _NAT, 0.0, None),
    "MEG": FluidComplianceSpec("MEG", "MEG", SafetyGroup.A1, _G2, _LIQ, _NAT, 0.0, None),
    "MPG": FluidComplianceSpec("MPG", "MPG", SafetyGroup.A1, _G2, _LIQ, _NAT, 0.0, None),
}


def _validate_finite_float(value: float, name: str, *, allow_zero: bool) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ComplianceError(f"{name} must be a finite real number.")
    val = float(value)
    if not math.isfinite(val):
        raise ComplianceError(f"{name} must be finite.")
    if allow_zero:
        if val < 0.0:
            raise ComplianceError(f"{name} must be >= 0.")
    elif val <= 0.0:
        raise ComplianceError(f"{name} must be > 0.")
    return val


def get_fluid_compliance_spec(fluid_name: str) -> FluidComplianceSpec:
    if not isinstance(fluid_name, str) or not fluid_name.strip():
        raise ComplianceError("fluid_name must be a non-empty string.")
    token = normalize_fluid_token(fluid_name)
    spec = _FLUID_SPECS.get(token)
    if spec is None:
        raise ComplianceError(f"Unsupported fluid for compliance check: {fluid_name!r}")
    return spec


def estimate_nominal_dn_mm(pipe: PipeSnapshotSI) -> float:
    inner_m = _validate_finite_float(pipe.inner_diameter_m, "inner_diameter_m", allow_zero=False)
    outer_m = _validate_finite_float(pipe.outer_diameter_m, "outer_diameter_m", allow_zero=False)
    id_mm = inner_m * 1000.0
    if id_mm > 500.0:
        return round(id_mm, 1)
    dn = float(min(_DN_SERIES_MM, key=lambda d: (abs(d - id_mm), d)))
    if outer_m <= 0.0285:
        return min(dn, 25.0)
    if outer_m <= 0.0355:
        return min(dn, 32.0)
    # FIX: thick-wall copper/K65 OD 42x3.5 has ID 35 mm but nominal DN 40 per EN 12735
    if outer_m >= 0.040 and dn < 40.0:
        return 40.0
    return dn


def classify_ped_piping(
    *,
    ps_pa: float,
    dn_mm: float,
    ped_fluid_group: PedFluidGroup,
    ped_phase_state: PedPhaseState = PedPhaseState.GAS_OR_VAPOR_HIGH_VP,
) -> PedCategory:
    ps = _validate_finite_float(ps_pa, "ps_pa", allow_zero=True)
    dn = _validate_finite_float(dn_mm, "dn_mm", allow_zero=False)
    ps_bar = ps / 1e5
    if ps_bar <= 0.5:
        return PedCategory.OUT_OF_SCOPE
    ps_dn = ps_bar * dn
    if ped_phase_state == PedPhaseState.GAS_OR_VAPOR_HIGH_VP:
        if ped_fluid_group == PedFluidGroup.GROUP_1:
            if dn <= 25.0:
                return PedCategory.SEP_ART_4_3
            if dn <= 100.0 and ps_dn <= 1000.0:
                return PedCategory.CAT_I
            if (dn <= 350.0 and 1000.0 < ps_dn <= 3500.0) or (
                100.0 < dn <= 350.0 and ps_dn <= 1000.0
            ):
                return PedCategory.CAT_II
            return PedCategory.CAT_III
        if dn <= 32.0 or ps_dn <= 1000.0:
            return PedCategory.SEP_ART_4_3
        if dn > 250.0 and ps_dn > 5000.0:
            return PedCategory.CAT_III
        if ps_dn > 3500.0:
            return PedCategory.CAT_II
        return PedCategory.CAT_I
    if ped_fluid_group == PedFluidGroup.GROUP_2:
        if dn <= 200.0 or ps_bar <= 10.0 or ps_dn <= 5000.0:
            return PedCategory.SEP_ART_4_3
        if ps_bar > 500.0:
            return PedCategory.CAT_II
        return PedCategory.CAT_I
    if dn <= 25.0 or ps_dn <= 2000.0:
        return PedCategory.SEP_ART_4_3
    if ps_bar > 500.0:
        return PedCategory.CAT_III
    if ps_bar > 10.0:
        return PedCategory.CAT_II
    return PedCategory.CAT_I


def evaluate_en378_charge_limit(
    *,
    fluid_spec: FluidComplianceSpec,
    total_charge_kg: float,
    room_volume_m3: float,
    access_category: AccessCategory = AccessCategory.GENERAL_A,
    location_class: LocationClass = LocationClass.CLASS_II,
    has_additional_safety_measures: bool = False,
) -> En378ChargeCheckResult:
    charge = _validate_finite_float(total_charge_kg, "total_charge_kg", allow_zero=True)
    volume = _validate_finite_float(room_volume_m3, "room_volume_m3", allow_zero=False)
    if (
        location_class == LocationClass.CLASS_III
        and access_category == AccessCategory.AUTHORIZED_C
    ):
        return En378ChargeCheckResult(
            total_charge_kg=charge,
            room_volume_m3=volume,
            access_category=access_category,
            location_class=location_class,
            safety_group=fluid_spec.safety_group,
            max_allowed_charge_kg=None,
            utilization_ratio=None,
            is_compliant=True,
            note_ascii_pl="Brak limitu ladunku EN 378-1 (maszynownia / klasa III, dostep c).",
        )
    if fluid_spec.practical_limit_kg_m3 is None:
        return En378ChargeCheckResult(
            total_charge_kg=charge,
            room_volume_m3=volume,
            access_category=access_category,
            location_class=location_class,
            safety_group=fluid_spec.safety_group,
            max_allowed_charge_kg=None,
            utilization_ratio=None,
            is_compliant=True,
            note_ascii_pl="Nosnik wtorny (woda/glikol) - brak limitu ladunku wg EN 378-1.",
        )
    m_tox = fluid_spec.practical_limit_kg_m3 * volume
    m_max = m_tox
    if fluid_spec.lfl_kg_m3 is not None:
        lfl = fluid_spec.lfl_kg_m3
        if fluid_spec.safety_group in (
            SafetyGroup.A3,
            SafetyGroup.A2,
            SafetyGroup.B3,
            SafetyGroup.B2,
        ):
            cap = _FLAM_CAPS_A2_A3[access_category]
            m_flam = min(cap, max(4.0 * lfl, 0.20 * lfl * volume))
            m_max = min(m_tox, m_flam)
        elif fluid_spec.safety_group in (SafetyGroup.A2L, SafetyGroup.B2L):
            cap_a2l = (195.0 if has_additional_safety_measures else 39.0) * lfl
            m_flam = min(0.20 * lfl * volume, cap_a2l)
            m_max = min(m_tox, m_flam)
    ratio = charge / m_max if m_max > 0.0 else None
    compliant = charge <= m_max + 1e-9
    status = "Zgodny z EN 378-1" if compliant else "Przekroczony limit ladunku EN 378-1"
    note = f"{status}: ladunek {charge:.3f} kg, limit {m_max:.3f} kg."
    return En378ChargeCheckResult(
        total_charge_kg=charge,
        room_volume_m3=volume,
        access_category=access_category,
        location_class=location_class,
        safety_group=fluid_spec.safety_group,
        max_allowed_charge_kg=m_max,
        utilization_ratio=ratio,
        is_compliant=compliant,
        note_ascii_pl=note,
    )


def evaluate_fgas_compliance(
    *,
    fluid_spec: FluidComplianceSpec,
    total_charge_kg: float,
    is_hermetic: bool = False,
    has_leak_detection: bool = False,
) -> FGasCheckResult:
    charge = _validate_finite_float(total_charge_kg, "total_charge_kg", allow_zero=True)
    co2e = charge * fluid_spec.gwp_100 / 1000.0
    interval: int | None = None
    cro = False
    det_mand = False
    if fluid_spec.fgas_group == FGasRegulationGroup.ANNEX_I_HFC:
        threshold = 10.0 if is_hermetic else 5.0
        if co2e >= 500.0:
            interval, cro, det_mand = 3, True, True
        elif co2e >= 50.0:
            interval, cro = 6, True
        elif co2e >= threshold:
            interval, cro = 12, True
    elif fluid_spec.fgas_group == FGasRegulationGroup.ANNEX_II_HFO:
        threshold = 2.0 if is_hermetic else 1.0
        if charge >= 100.0:
            interval, cro, det_mand = 3, True, True
        elif charge >= 10.0:
            interval, cro = 6, True
        elif charge >= threshold:
            interval, cro = 12, True
    if interval is not None and has_leak_detection:
        interval *= 2
    if interval is None:
        note = "Brak obowiazkowych kontroli szczelnosci i wpisu CRO wg UE 2024/573."
    else:
        det_txt = " (z detekcja wyciekow)" if has_leak_detection else ""
        note = f"Kontrola szczelnosci co {interval} mies.{det_txt}; wymagany wpis CRO."
    return FGasCheckResult(
        fgas_group=fluid_spec.fgas_group,
        total_charge_kg=charge,
        gwp_100=fluid_spec.gwp_100,
        co2e_tonnes=co2e,
        is_hermetic=is_hermetic,
        has_leak_detection=has_leak_detection,
        requires_cro_registry=cro,
        leak_detection_mandatory=det_mand,
        leak_check_interval_months=interval,
        note_ascii_pl=note,
    )


def evaluate_system_compliance(
    *,
    fluid_name: str,
    piping_charge_kg: float,
    equipment_extra_charge_kg: float = 0.0,
    room_volume_m3: float = 100.0,
    access_category: AccessCategory = AccessCategory.GENERAL_A,
    location_class: LocationClass = LocationClass.CLASS_II,
    is_hermetic: bool = False,
    has_leak_detection: bool = False,
    has_additional_safety_measures: bool = False,
    pipes: Sequence[tuple[str, PipeSnapshotSI, float | None]] = (),
) -> SystemComplianceReport:
    piping_kg = _validate_finite_float(piping_charge_kg, "piping_charge_kg", allow_zero=True)
    extra_kg = _validate_finite_float(
        equipment_extra_charge_kg, "equipment_extra_charge_kg", allow_zero=True
    )
    total_charge_kg = piping_kg + extra_kg
    fluid_spec = get_fluid_compliance_spec(fluid_name)
    en378 = evaluate_en378_charge_limit(
        fluid_spec=fluid_spec,
        total_charge_kg=total_charge_kg,
        room_volume_m3=room_volume_m3,
        access_category=access_category,
        location_class=location_class,
        has_additional_safety_measures=has_additional_safety_measures,
    )
    fgas = evaluate_fgas_compliance(
        fluid_spec=fluid_spec,
        total_charge_kg=total_charge_kg,
        is_hermetic=is_hermetic,
        has_leak_detection=has_leak_detection,
    )
    ped_items_list: list[PedPipeCheckItem] = []
    issues: list[ValidationIssue] = []
    for item_id, pipe_snapshot, design_ps_pa in pipes:
        ps_pa = pipe_snapshot.max_pressure_pa if design_ps_pa is None else design_ps_pa
        dn_mm = estimate_nominal_dn_mm(pipe_snapshot)
        category = classify_ped_piping(
            ps_pa=ps_pa,
            dn_mm=dn_mm,
            ped_fluid_group=fluid_spec.ped_fluid_group,
            ped_phase_state=fluid_spec.ped_phase_state,
        )
        ps_bar = ps_pa / 1e5
        ped_items_list.append(
            PedPipeCheckItem(
                item_id=item_id,
                pipe_label=pipe_snapshot.label,
                dn_mm=dn_mm,
                ps_bar=ps_bar,
                ps_times_dn=ps_bar * dn_mm,
                ped_fluid_group=fluid_spec.ped_fluid_group,
                ped_phase_state=fluid_spec.ped_phase_state,
                category=category,
            )
        )
        incompat = {normalize_fluid_token(tok) for tok in pipe_snapshot.incompatible_fluids}
        if fluid_spec.canonical_token in incompat:
            issues.append(
                ValidationIssue(
                    field=f"pipes.{item_id}",
                    code="PIPE_FLUID_INCOMPATIBLE",
                    message=(
                        f"Material {pipe_snapshot.material_name} is incompatible "
                        f"with {fluid_spec.display_name}."
                    ),
                    severity=ValidationSeverity.ERROR,
                )
            )
    highest_ped = max(
        (item.category for item in ped_items_list),
        key=lambda cat: _PED_RANK[cat],
        default=PedCategory.OUT_OF_SCOPE,
    )
    if not en378.is_compliant:
        issues.append(
            ValidationIssue(
                field="total_charge_kg",
                code="EN378_CHARGE_LIMIT_EXCEEDED",
                message=en378.note_ascii_pl,
                severity=ValidationSeverity.ERROR,
            )
        )
    if fgas.leak_detection_mandatory and not has_leak_detection:
        issues.append(
            ValidationIssue(
                field="has_leak_detection",
                code="FGAS_LEAK_DETECTION_REQUIRED",
                message="Automatic leak detection system is mandatory under EU 2024/573.",
                severity=ValidationSeverity.ERROR,
            )
        )
    if highest_ped in (PedCategory.CAT_II, PedCategory.CAT_III):
        issues.append(
            ValidationIssue(
                field="pipes",
                code="PED_HIGH_CATEGORY",
                message=f"Piping reaches PED category {highest_ped.value}.",
                severity=ValidationSeverity.WARNING,
            )
        )
    return SystemComplianceReport(
        fluid_spec=fluid_spec,
        en378=en378,
        fgas=fgas,
        ped_items=tuple(ped_items_list),
        highest_ped_category=highest_ped,
        issues=tuple(issues),
    )