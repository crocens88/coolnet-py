$ErrorActionPreference = "Continue"
$out = & {
    Write-Host "=== [1/3] RUFF CHECK ==="
    ruff check .
    $ruffExit =$LASTEXITCODE

    Write-Host "`n=== [2/3] PYTEST + HYPOTHESIS ==="
    pytest -q
    $pytestExit = $LASTEXITCODE

    $syncExit = 0
    if (Test-Path .\tools\sync_map.py) {
        Write-Host "`n=== [3/3] SYNC_MAP CHECK ==="
        python .\tools\sync_map.py --check
        $syncExit =$LASTEXITCODE
    }

    Write-Host "`n=== EXIT CODES: ruff=$ruffExit pytest=$pytestExit sync_map=$syncExit ==="
} 2>&1
$out | ForEach-Object { Write-Host $_ }
($out | Out-String) | Set-Clipboard
Write-Host "`n[OK] Pelny log zostal skopiowany do schowka Windows (Ctrl+V)."
