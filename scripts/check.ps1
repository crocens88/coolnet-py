param(
    [switch]$Fast,
    [string]$Target = ""
)

$ErrorActionPreference = "Continue"
$env:PYTHONUNBUFFERED = "1"
$logLines = [System.Collections.Generic.List[string]]::new()

function Invoke-LoggedStep {
    param(
        [string]$Title,
        [scriptblock]$Command
    )
    Write-Host $Title
    $logLines.Add($Title)
    & $Command 2>&1 | ForEach-Object {
        $line = $_.ToString()
        Write-Host $line
        $logLines.Add($line)
    }
    return $LASTEXITCODE
}

$ruffExit = Invoke-LoggedStep "=== [1/3] RUFF CHECK ===" { ruff check . }

if ($Target -ne "") {
    $pytestExit = Invoke-LoggedStep "`n=== [2/3] PYTEST (TARGET: $Target) ===" { pytest -q $Target }
} elseif ($Fast) {
    $slowFilter = "not (test_compare_material_pipes_cu_and_ppr or test_property_minimality_and_diameter_monotonicity or test_scenario_e_hypothesis_subcritical_dx_chain_invariants or test_double_riser_recommended_for_suction_riser_part_load or test_scenario_a_subcritical_dx_end_to_end or test_property_parallel_riser_mass_balance_and_equal_dp)"
    $pytestExit = Invoke-LoggedStep "`n=== [2/3] PYTEST + HYPOTHESIS (FAST MODE) ===" { pytest -q -k $slowFilter }
} else {
    $pytestExit = Invoke-LoggedStep "`n=== [2/3] PYTEST + HYPOTHESIS (FULL SUITE) ===" { pytest -q -n auto --dist worksteal }
}

$syncExit = 0
if (Test-Path .\tools\sync_map.py) {
    $syncExit = Invoke-LoggedStep "`n=== [3/3] SYNC_MAP CHECK ===" { python .\tools\sync_map.py --check }
}

$summary = "`n=== EXIT CODES: ruff=$ruffExit pytest=$pytestExit sync_map=$syncExit ==="
Write-Host $summary
$logLines.Add($summary)
($logLines -join "`r`n") | Set-Clipboard
Write-Host "`n[OK] Pelny log zostal skopiowany do schowka Windows (Ctrl+V)."

if ($ruffExit -ne 0 -or $pytestExit -ne 0 -or $syncExit -ne 0) {
    exit 1
}