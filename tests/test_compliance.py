from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from coolnet.catalog.models import PipeSnapshotSI
from coolnet.core.compliance import (
    AccessCategory,
    ComplianceError,
    FGasRegulationGroup,
    LocationClass,
    PedCategory,
    PedFluidGroup,
    PedPhaseState,
    SafetyGroup,
    classify_ped_piping,
    estimate_nominal_dn_mm,
    evaluate_en378_charge_limit,
    evaluate_fgas_compliance,
    evaluate_system_compliance,
    get_fluid_compliance_spec,
)
from coolnet.core.validation import ValidationSeverity

PED_ORDER = {
    PedCategory.OUT_OF_SCOPE: 0,
    PedCategory.SEP_ART_4_3: 1,
    PedCategory.CAT_I: 2,
    PedCategory.CAT_II: 3,
    PedCategory.CAT_III: 4,
}


def _make_k65_pipe(od_mm: float, wall_mm: float, max_bar: float = 130.0) -> PipeSnapshotSI:
    od_m = od_mm / 1000.0
    wall_m = wall_mm / 1000.0
    id_m = od_m - 2.0 * wall_m
    return PipeSnapshotSI(
        pipe_id=f"k65_{int(od_mm)}x{wall_mm}",
        material_id="k65",
        material_name="CuFe2P K65",
        label=f"K65 {od_mm:g}x{wall_mm:g}",
        outer_diameter_m=od_m,
        wall_thickness_m=wall_m,
        inner_diameter_m=id_m,
        roughness_m=1.5e-6,
        material_density_kg_m3=8940.0,
        max_pressure_pa=max_bar * 1e5,
    )


def test_k65_r744_130bar_ped_categories() -> None:
    p28 = _make_k65_pipe(28.0, 2.5, 130.0)
    p35 = _make_k65_pipe(35.0, 3.0, 130.0)
    p42 = _make_k65_pipe(42.0, 3.5, 130.0)
    assert estimate_nominal_dn_mm(p28) == 25.0
    assert estimate_nominal_dn_mm(p35) == 32.0
    assert estimate_nominal_dn_mm(p42) == 40.0

    report = evaluate_system_compliance(
        fluid_name="R744",
        piping_charge_kg=5.0,
        room_volume_m3=100.0,
        pipes=[("s1", p28, None), ("s2", p35, None), ("s3", p42, None)],
    )
    cats = {item.item_id: item.category for item in report.ped_items}
    assert cats["s1"] == PedCategory.SEP_ART_4_3
    assert cats["s2"] == PedCategory.SEP_ART_4_3
    assert cats["s3"] == PedCategory.CAT_II
    assert report.highest_ped_category == PedCategory.CAT_II


def test_r290_access_a_cap_1_5_kg() -> None:
    spec = get_fluid_compliance_spec("R290")
    assert spec.safety_group == SafetyGroup.A3
    assert spec.ped_fluid_group == PedFluidGroup.GROUP_1
    res_ok = evaluate_en378_charge_limit(
        fluid_spec=spec,
        total_charge_kg=1.4,
        room_volume_m3=500.0,
        access_category=AccessCategory.GENERAL_A,
    )
    assert res_ok.max_allowed_charge_kg == pytest.approx(1.5)
    assert res_ok.is_compliant is True
    res_fail = evaluate_en378_charge_limit(
        fluid_spec=spec,
        total_charge_kg=1.6,
        room_volume_m3=500.0,
        access_category=AccessCategory.GENERAL_A,
    )
    assert res_fail.is_compliant is False


def test_r1234zee_hfo_fgas_mass_thresholds() -> None:
    spec = get_fluid_compliance_spec("R1234ze(E)")
    assert spec.fgas_group == FGasRegulationGroup.ANNEX_II_HFO
    assert spec.ped_fluid_group == PedFluidGroup.GROUP_1
    no_det = evaluate_fgas_compliance(
        fluid_spec=spec, total_charge_kg=15.0, is_hermetic=False, has_leak_detection=False
    )
    assert no_det.requires_cro_registry is True
    assert no_det.leak_detection_mandatory is False
    assert no_det.leak_check_interval_months == 6

    with_det = evaluate_fgas_compliance(
        fluid_spec=spec, total_charge_kg=15.0, is_hermetic=False, has_leak_detection=True
    )
    assert with_det.leak_check_interval_months == 12


def test_r448a_4kg_hermetic_vs_non_hermetic() -> None:
    spec = get_fluid_compliance_spec("R448A")
    assert spec.fgas_group == FGasRegulationGroup.ANNEX_I_HFC
    non_herm = evaluate_fgas_compliance(fluid_spec=spec, total_charge_kg=4.0, is_hermetic=False)
    assert non_herm.co2e_tonnes == pytest.approx(5.548)
    assert non_herm.requires_cro_registry is True
    assert non_herm.leak_check_interval_months == 12

    herm = evaluate_fgas_compliance(fluid_spec=spec, total_charge_kg=4.0, is_hermetic=True)
    assert herm.co2e_tonnes == pytest.approx(5.548)
    assert herm.requires_cro_registry is False
    assert herm.leak_check_interval_months is None


def test_mpg_glycol_exempt_and_liquid_ped() -> None:
    pipe = _make_k65_pipe(42.0, 2.0, 10.0)
    report = evaluate_system_compliance(
        fluid_name="MPG",
        piping_charge_kg=80.0,
        room_volume_m3=20.0,
        pipes=[("g1", pipe, 6e5)],
    )
    assert report.fluid_spec.ped_phase_state == PedPhaseState.LIQUID_LOW_VP
    assert report.fluid_spec.fgas_group == FGasRegulationGroup.NATURAL_OR_EXEMPT
    assert report.en378.max_allowed_charge_kg is None
    assert report.en378.is_compliant is True
    assert report.fgas.leak_check_interval_months is None
    assert report.highest_ped_category == PedCategory.SEP_ART_4_3


def test_validation_rejects_bad_inputs_and_flags_issues() -> None:
    with pytest.raises(ComplianceError):
        get_fluid_compliance_spec("R9999_UNKNOWN")
    with pytest.raises(ComplianceError):
        classify_ped_piping(
            ps_pa=math.nan, dn_mm=25.0, ped_fluid_group=PedFluidGroup.GROUP_2
        )
    with pytest.raises(ComplianceError):
        evaluate_fgas_compliance(
            fluid_spec=get_fluid_compliance_spec("R448A"),
            total_charge_kg=True,  # type: ignore[arg-type]
        )
    report = evaluate_system_compliance(
        fluid_name="R404A",
        piping_charge_kg=150.0,
        room_volume_m3=50.0,
        has_leak_detection=False,
    )
    codes = {issue.code: issue.severity for issue in report.issues}
    assert codes["EN378_CHARGE_LIMIT_EXCEEDED"] == ValidationSeverity.ERROR
    assert codes["FGAS_LEAK_DETECTION_REQUIRED"] == ValidationSeverity.ERROR


@settings(max_examples=80, deadline=None)
@given(
    ps1=st.floats(min_value=0.0, max_value=8e7, allow_nan=False, allow_infinity=False),
    dps=st.floats(min_value=0.0, max_value=8e7, allow_nan=False, allow_infinity=False),
    dn1=st.floats(min_value=1.0, max_value=600.0, allow_nan=False, allow_infinity=False),
    ddn=st.floats(min_value=0.0, max_value=600.0, allow_nan=False, allow_infinity=False),
    group=st.sampled_from(list(PedFluidGroup)),
    phase=st.sampled_from(list(PedPhaseState)),
)
def test_hypothesis_ped_monotonicity(
    ps1: float,
    dps: float,
    dn1: float,
    ddn: float,
    group: PedFluidGroup,
    phase: PedPhaseState,
) -> None:
    c_base = classify_ped_piping(
        ps_pa=ps1, dn_mm=dn1, ped_fluid_group=group, ped_phase_state=phase
    )
    c_more_ps = classify_ped_piping(
        ps_pa=ps1 + dps, dn_mm=dn1, ped_fluid_group=group, ped_phase_state=phase
    )
    c_more_dn = classify_ped_piping(
        ps_pa=ps1, dn_mm=dn1 + ddn, ped_fluid_group=group, ped_phase_state=phase
    )
    assert PED_ORDER[c_base] <= PED_ORDER[c_more_ps]
    assert PED_ORDER[c_base] <= PED_ORDER[c_more_dn]


@settings(max_examples=80, deadline=None)
@given(
    fluid=st.sampled_from(["R448A", "R404A", "R32", "R1234yf", "R1234ze(E)", "R744", "MPG"]),
    m1=st.floats(min_value=0.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
    dm=st.floats(min_value=0.0, max_value=2000.0, allow_nan=False, allow_infinity=False),
    is_hermetic=st.booleans(),
)
def test_hypothesis_fgas_detection_doubles_and_charge_monotonic(
    fluid: str, m1: float, dm: float, is_hermetic: bool
) -> None:
    spec = get_fluid_compliance_spec(fluid)
    r1 = evaluate_fgas_compliance(
        fluid_spec=spec, total_charge_kg=m1, is_hermetic=is_hermetic, has_leak_detection=False
    )
    r1_det = evaluate_fgas_compliance(
        fluid_spec=spec, total_charge_kg=m1, is_hermetic=is_hermetic, has_leak_detection=True
    )
    r2 = evaluate_fgas_compliance(
        fluid_spec=spec,
        total_charge_kg=m1 + dm,
        is_hermetic=is_hermetic,
        has_leak_detection=False,
    )
    if r1.leak_check_interval_months is None:
        assert r1_det.leak_check_interval_months is None
    else:
        assert r1_det.leak_check_interval_months == r1.leak_check_interval_months * 2
        assert r2.leak_check_interval_months is not None
        assert r2.leak_check_interval_months <= r1.leak_check_interval_months


@settings(max_examples=80, deadline=None)
@given(
    fluid=st.sampled_from(["R744", "R290", "R717", "R32", "R1234ze(E)", "R448A", "MPG"]),
    v1=st.floats(min_value=1.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
    dv=st.floats(min_value=0.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
    access=st.sampled_from(list(AccessCategory)),
    loc=st.sampled_from(list(LocationClass)),
    extra_safety=st.booleans(),
)
def test_hypothesis_en378_volume_monotonic(
    fluid: str,
    v1: float,
    dv: float,
    access: AccessCategory,
    loc: LocationClass,
    extra_safety: bool,
) -> None:
    spec = get_fluid_compliance_spec(fluid)
    r1 = evaluate_en378_charge_limit(
        fluid_spec=spec,
        total_charge_kg=1.0,
        room_volume_m3=v1,
        access_category=access,
        location_class=loc,
        has_additional_safety_measures=extra_safety,
    )
    r2 = evaluate_en378_charge_limit(
        fluid_spec=spec,
        total_charge_kg=1.0,
        room_volume_m3=v1 + dv,
        access_category=access,
        location_class=loc,
        has_additional_safety_measures=extra_safety,
    )
    if r1.max_allowed_charge_kg is None:
        assert r2.max_allowed_charge_kg is None
    else:
        assert r2.max_allowed_charge_kg is not None
        assert r2.max_allowed_charge_kg >= r1.max_allowed_charge_kg - 1e-12