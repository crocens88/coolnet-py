param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("save", "list", "restore")]
    [string]$Action,

    [string]$Target = "docs\skills_snapshot.md",
    [string]$StoreDir = ".skills_snapshots",
    [string]$Label = "snapshot",
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$utf8NoBom = [System.Text.UTF8Encoding]::new($false)

$fullTarget = if ([System.IO.Path]::IsPathRooted($Target)) { $Target } else { Join-Path $PWD $Target }
$fullStore = if ([System.IO.Path]::IsPathRooted($StoreDir)) { $StoreDir } else { Join-Path $PWD $StoreDir }

if (-not (Test-Path -LiteralPath $fullTarget)) {
    throw "Nie znaleziono pliku/katalogu: $fullTarget"
}

$isFile = Test-Path -LiteralPath $fullTarget -PathType Leaf
New-Item -ItemType Directory -Force -Path $fullStore | Out-Null

if ($Action -eq "save") {
    $ts = Get-Date -Format "yyyyMMdd_HHmmss"
    $safeLabel = ($Label -replace '[^a-zA-Z0-9_-]', '_').Trim('_')
    if ([string]::IsNullOrWhiteSpace($safeLabel)) { $safeLabel = "snap" }
    $snapId = "${ts}_${safeLabel}"
    $dest = Join-Path $fullStore $snapId
    New-Item -ItemType Directory -Force -Path $dest | Out-Null

    if ($isFile) {
        $fileName = [System.IO.Path]::GetFileName($fullTarget)
        Copy-Item -LiteralPath $fullTarget -Destination (Join-Path $dest $fileName) -Force
        $meta = "id=$snapId`ntype=file`nname=$fileName`ncreated=$(Get-Date -Format o)`nlabel=$Label`nsource=$fullTarget`n"
    } else {
        Copy-Item -LiteralPath $fullTarget -Destination (Join-Path $dest "content") -Recurse -Force
        $meta = "id=$snapId`ntype=dir`ncreated=$(Get-Date -Format o)`nlabel=$Label`nsource=$fullTarget`n"
    }
    [System.IO.File]::WriteAllText((Join-Path $dest "snapshot_meta.txt"), $meta, $utf8NoBom)
    Write-Host "[OK] Zapisano wersje: $snapId"
    exit 0
}

if ($Action -eq "list") {
    $dirs = Get-ChildItem -LiteralPath $fullStore -Directory | Sort-Object Name -Descending
    if ($dirs.Count -eq 0) {
        Write-Host "Brak zapisanych wersji w $fullStore"
        exit 0
    }
    foreach ($d in $dirs) {
        $metaPath = Join-Path $d.FullName "snapshot_meta.txt"
        $lbl = ""
        if (Test-Path -LiteralPath $metaPath) {
            $line = Get-Content -LiteralPath $metaPath | Where-Object { $_ -like "label=*" } | Select-Object -First 1
            if ($line) { $lbl = $line.Substring(6) }
        }
        Write-Host ("{0}  |  {1}" -f $d.Name, $lbl)
    }
    exit 0
}

if ($Action -eq "restore") {
    if ([string]::IsNullOrWhiteSpace($Version)) {
        throw "Podaj -Version <nazwa_wersji> (sprawdz nazwy przez: -Action list)"
    }
    $src = Join-Path $fullStore $Version
    if (-not (Test-Path -LiteralPath $src)) {
        throw "Nie znaleziono wersji: $Version"
    }
    $preId = "pre_restore_" + (Get-Date -Format "yyyyMMdd_HHmmss")
    $preDest = Join-Path $fullStore $preId
    New-Item -ItemType Directory -Force -Path $preDest | Out-Null

    if ($isFile) {
        $fileName = [System.IO.Path]::GetFileName($fullTarget)
        Copy-Item -LiteralPath $fullTarget -Destination (Join-Path $preDest $fileName) -Force
        $srcFile = Join-Path $src $fileName
        if (-not (Test-Path -LiteralPath $srcFile -PathType Leaf)) {
            throw "Brak pliku $fileName w migawce $Version"
        }
        Copy-Item -LiteralPath $srcFile -Destination $fullTarget -Force
    } else {
        Copy-Item -LiteralPath $fullTarget -Destination (Join-Path $preDest "content") -Recurse -Force
        Get-ChildItem -LiteralPath $fullTarget -Force | Remove-Item -Recurse -Force
        $srcContent = Join-Path $src "content"
        Get-ChildItem -LiteralPath $srcContent -Force | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $fullTarget $_.Name) -Recurse -Force
        }
    }
    Write-Host "[OK] Przywrocono wersje: $Version (kopia bezpieczenstwa: $preId)"
    exit 0
}