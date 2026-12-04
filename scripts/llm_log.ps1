param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("log", "think", "show")]
    [string]$Action,

    [Parameter(Position = 1)]
    [string]$Value = "",

    [string]$Task = "",
    [string]$Role = "Programista",
    [string]$Model = "Sredni",
    [string]$Settings = "default",
    [int]$Fixes = 0,
    [string]$Status = "OK",
    [string[]]$Files = @(),
    [double]$ThinkSec = -1,
    [string]$Notes = ""
)

$ErrorActionPreference = "Stop"
$utf8 = [System.Text.UTF8Encoding]::new($false)
$csvPath = Join-Path $PSScriptRoot "..\docs\llm_metrics.csv"
$mdPath  = Join-Path $PSScriptRoot "..\docs\llm_metrics.md"

function Estimate-Tokens([string]$Text) {
    if ([string]::IsNullOrEmpty($Text)) { return 0 }
    $byChars  = [math]::Ceiling($Text.Length / 3.5)
    $chunks   = ([regex]::Matches($Text, '\w+|[^\w\s]')).Count
    $byChunks = [math]::Ceiling($chunks * 1.25)
    return [int][math]::Round(($byChars + $byChunks) / 2.0)
}

function Rebuild-MarkdownTable {
    if (-not (Test-Path $csvPath)) { return }
    $rows = @(Import-Csv -Path $csvPath -Encoding UTF8)
    $lines = [System.Collections.Generic.List[string]]::new()
    $lines.Add("# Telemetria sesji LLM (CoolNet-Py)")
    $lines.Add("")
    $lines.Add("<!-- Generowane automatycznie przez scripts/llm_log.ps1 -->")
    $lines.Add("")
    $lines.Add("| Data | Zadanie | Rola | Model | Ustawienia | Poprawki | Linie_kodu | Tok_est | Myslenie_s | Status | Pliki | Uwagi |")
    $lines.Add("|---|---|---|---|---|---:|---:|---:|---:|---|---|---|")
    foreach ($r in $rows) {
        $safeNotes = ($r.Notes -replace '\|', '/') -replace '[\r\n]+', ' '
        $safeFiles = ($r.Files -replace '\|', '/') -replace '[\r\n]+', ' '
        $thinkDisp = if ([string]::IsNullOrWhiteSpace($r.ThinkSec)) { "-" } else { $r.ThinkSec }
        $lines.Add("| $($r.Date) | $($r.Task) | $($r.Role) | $($r.Model) | $($r.Settings) | $($r.Fixes) | $($r.CodeLines) | $($r.EstTokens) | $thinkDisp | $($r.Status) | $safeFiles | $safeNotes |")
    }
    $lines.Add("")
    $lines.Add("## Podsumowanie wedlug modelu")
    $lines.Add("")
    $lines.Add("| Model | Sesje | Poprawki | Linie_kodu | Suma_tok_est | Srednio_tok | Sr_myslenie_s |")
    $lines.Add("|---|---:|---:|---:|---:|---:|---:|")
    foreach ($grp in ($rows | Group-Object Model)) {
        $cnt = $grp.Count
        $fixSum = ($grp.Group | Measure-Object Fixes -Sum).Sum
        $locSum = ($grp.Group | Measure-Object CodeLines -Sum).Sum
        $tokSum = ($grp.Group | Measure-Object EstTokens -Sum).Sum
        $avgTok = if ($cnt -gt 0) { [int][math]::Round($tokSum / $cnt) } else { 0 }
        $thinkVals = @($grp.Group | Where-Object { -not [string]::IsNullOrWhiteSpace($_.ThinkSec) } | ForEach-Object { [double]$_.ThinkSec })
        $avgThink = if ($thinkVals.Count -gt 0) { [math]::Round((($thinkVals | Measure-Object -Average).Average), 1) } else { "-" }
        $lines.Add("| $($grp.Name) | $cnt | $fixSum | $locSum | $tokSum | $avgTok | $avgThink |")
    }
    [System.IO.File]::WriteAllText($mdPath, ($lines -join "`n") + "`n", $utf8)
}

switch ($Action) {
    "log" {
        if (-not $Task) { $Task = "unnamed" }
        $totalLines = 0
        $totalTokens = 0
        $existingFiles = [System.Collections.Generic.List[string]]::new()
        foreach ($f in $Files) {
            if ([string]::IsNullOrWhiteSpace($f)) { continue }
            $full = if ([System.IO.Path]::IsPathRooted($f)) { $f } else { Join-Path $PWD $f }
            if (Test-Path -LiteralPath $full -PathType Leaf) {
                $content = [System.IO.File]::ReadAllText($full, $utf8)
                $lineCount = ($content -split "`r?`n").Count
                $totalLines += $lineCount
                $totalTokens += Estimate-Tokens $content
                $existingFiles.Add($f)
            }
        }
        $thinkStr = if ($ThinkSec -ge 0) { [string][math]::Round($ThinkSec, 1) } else { "" }
        $row = [PSCustomObject]@{
            Date      = (Get-Date).ToString("yyyy-MM-dd HH:mm")
            Task      = $Task
            Role      = $Role
            Model     = $Model
            Settings  = $Settings
            Fixes     = $Fixes
            CodeLines = $totalLines
            EstTokens = $totalTokens
            ThinkSec  = $thinkStr
            Status    = $Status
            Files     = ($existingFiles -join "; ")
            Notes     = $Notes
        }
        $rows = [System.Collections.Generic.List[object]]::new()
        if (Test-Path $csvPath) {
            foreach ($existing in @(Import-Csv -Path $csvPath -Encoding UTF8)) { $rows.Add($existing) }
        }
        $rows.Add($row)
        $rows | Export-Csv -Path $csvPath -NoTypeInformation -Encoding UTF8
        Rebuild-MarkdownTable
        Write-Host "[TELEMETRIA] $Task | Model=$Model | Poprawki=$Fixes | LOC=$totalLines | ~Tok=$totalTokens | Status=$Status" -ForegroundColor Cyan
    }

    "think" {
        if (-not (Test-Path $csvPath)) { throw "Brak pliku $csvPath." }
        $sec = if ($ThinkSec -ge 0) { $ThinkSec } elseif ($Value) { [double]($Value -replace ',', '.') } else { throw "Podaj czas w sekundach, np.: .\scripts\llm_log.ps1 think 42" }
        $rows = @(Import-Csv -Path $csvPath -Encoding UTF8)
        if ($rows.Count -eq 0) { throw "Tabela metryk jest pusta." }
        $rows[-1].ThinkSec = [string][math]::Round($sec, 1)
        $rows | Export-Csv -Path $csvPath -NoTypeInformation -Encoding UTF8
        Rebuild-MarkdownTable
        Write-Host "[TELEMETRIA] Dopisano czas myslenia $($rows[-1].ThinkSec) s do zadania '$($rows[-1].Task)'." -ForegroundColor Green
    }

    "show" {
        if (-not (Test-Path $csvPath)) {
            Write-Host "Brak zapisanych sesji w $csvPath." -ForegroundColor Yellow
            return
        }
        Import-Csv -Path $csvPath -Encoding UTF8 | Format-Table Date, Task, Role, Model, Fixes, CodeLines, EstTokens, ThinkSec, Status -AutoSize
    }
}