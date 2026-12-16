<#
.SYNOPSIS
    One-command verification of DataSentinel AI (Phases 1-10).

.DESCRIPTION
    1. Lint (ruff)
    2. Automated tests (pytest)
    3. Config validation (datasentinel check-config)
    4. Live end-to-end: start both mock APIs, fetch through the connector
    5. Live resilience: mock APIs inject 2 x HTTP 503, connector must retry and succeed
    6. Live mapping: fetch + map both APIs; injected defects must surface after mapping
    7. Live comparison + rules: exactly the 13 seeded discrepancies, each with the expected severity
    8. Live data QA suite: `datasentinel qa` must run 17 checks, fail 8 and exit with code 3
    9. Live investigation: `datasentinel investigate --provider playbook` must explain the
       7 serious products, critical first (never calls Claude, so it costs nothing)
    10. Dashboard tests (vitest), if the dashboard's packages are installed (cd web; npm ci)
    11. Live dashboard + drifting demo stores: `serve --demo` adds the three demo stores, the
        dashboard page loads, and each store's open issues equal what the store broke
    (Step 2 also runs the end-to-end scenarios, which start their own servers on free ports.)

    Uses throwaway credentials generated for this run only (process scope);
    your .env file is not read for secrets and not modified.

.PARAMETER Python
    Python interpreter to use. Default: .venv\Scripts\python.exe if present, else python.

.EXAMPLE
    .\scripts\verify.ps1
#>
param([string]$Python = "")

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $Python) {
    $Python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
}

# Stop early with a clear message if this Python does not have the project installed
# (usually: the virtual environment is not activated, so the prompt lacks "(venv)").
$ErrorActionPreference = "Continue"  # PS 5.1 turns native stderr into terminating errors
& $Python -c "import datasentinel, pytest, anthropic" 2>&1 | Out-Null
$installed = $LASTEXITCODE -eq 0
$ErrorActionPreference = "Stop"
if (-not $installed) {
    Write-Host "This Python ($Python) does not have DataSentinel installed." -ForegroundColor Red
    Write-Host "Activate the project's virtual environment first (the prompt must start with (venv))," -ForegroundColor Red
    Write-Host "or pass its python.exe:  .\scripts\verify.ps1 -Python <path>\Scripts\python.exe" -ForegroundColor Red
    Write-Host "If (venv) is active, install the project's packages:  python -m pip install -e "".[dev]""" -ForegroundColor Red
    exit 1
}

$results = [ordered]@{}
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) "datasentinel-verify"
New-Item -ItemType Directory -Force $tmp | Out-Null

function Write-Step([string]$name) { Write-Host "`n=== $name ===" -ForegroundColor Cyan }

function Test-MocksUp {
    try {
        Invoke-RestMethod http://127.0.0.1:8001/health -TimeoutSec 1 | Out-Null
        Invoke-RestMethod http://127.0.0.1:8002/health -TimeoutSec 1 | Out-Null
        return $true
    } catch { return $false }
}

function Invoke-Live([string]$label, [string[]]$mockArgs, [string[]]$cliArgs, [string[]]$expect,
                     [int]$expectExit = 0) {
    Write-Step $label
    if (Test-MocksUp) {
        Write-Host "Ports 8001/8002 are already in use. Stop running mock APIs first." -ForegroundColor Red
        return "FAIL"
    }
    $proc = Start-Process $Python -ArgumentList (@("-m", "datasentinel.mock_apis") + $mockArgs) `
        -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput "$tmp\mocks.out" -RedirectStandardError "$tmp\mocks.err"
    try {
        for ($i = 0; $i -lt 50 -and -not (Test-MocksUp); $i++) { Start-Sleep -Milliseconds 200 }
        if (-not (Test-MocksUp)) { Write-Host "Mock APIs did not start" -ForegroundColor Red; return "FAIL" }

        # Capture stdout (the summary) only; log lines on stderr go straight to the console.
        # (Redirecting a native command's stderr in Windows PowerShell 5.1 turns it into errors.)
        $ErrorActionPreference = "Continue"
        $out = @(& $Python -m datasentinel @cliArgs)
        $out | ForEach-Object { Write-Host $_ }
        $ok = $LASTEXITCODE -eq $expectExit
        if (-not $ok) { Write-Host "Exit code $LASTEXITCODE, expected $expectExit" -ForegroundColor Red }
        foreach ($pattern in $expect) {
            if (-not ($out -match [regex]::Escape($pattern))) {
                Write-Host "Expected output not found: $pattern" -ForegroundColor Red
                $ok = $false
            }
        }
        return $(if ($ok) { "PASS" } else { "FAIL" })
    } finally {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 500
    }
}

function Test-PortFree([int]$port) {
    $listener = $null
    try {
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
        $listener.Start(); return $true
    } catch { return $false } finally { if ($listener) { $listener.Stop() } }
}

function Invoke-DashboardDemo {
    Write-Step "Live: dashboard + drifting demo stores"
    $port = 8099
    foreach ($p in 8003, $port) {
        if (-not (Test-PortFree $p)) {
            Write-Host "Port $p is in use. Stop running demo stores / servers first." -ForegroundColor Red
            return "FAIL"
        }
    }
    $data = Join-Path $tmp "monitor-data"
    Remove-Item -Recurse -Force $data -ErrorAction SilentlyContinue
    $savedDataDir = $env:DATASENTINEL_DATA_DIR
    $env:DATASENTINEL_DATA_DIR = $data
    # One change per hour: the data cannot drift while this step compares it.
    $stores = Start-Process $Python -PassThru -WindowStyle Hidden `
        -ArgumentList @("-m", "datasentinel.mock_apis", "demo", "--change-seconds", "3600") `
        -RedirectStandardOutput "$tmp\demo.out" -RedirectStandardError "$tmp\demo.err"
    $server = Start-Process $Python -PassThru -WindowStyle Hidden `
        -ArgumentList @("-m", "datasentinel", "serve", "--demo", "--no-monitor", "--port", "$port") `
        -RedirectStandardOutput "$tmp\serve.out" -RedirectStandardError "$tmp\serve.err"
    $base = "http://127.0.0.1:$port"
    try {
        $up = $false
        for ($i = 0; $i -lt 75 -and -not $up; $i++) {
            Start-Sleep -Milliseconds 200
            try {
                Invoke-RestMethod "$base/api/health" -TimeoutSec 1 | Out-Null
                Invoke-RestMethod "http://127.0.0.1:8003/health" -TimeoutSec 1 | Out-Null
                $up = $true
            } catch { }
        }
        if (-not $up) { Write-Host "Dashboard or demo stores did not start" -ForegroundColor Red; return "FAIL" }

        $ok = $true
        $page = Invoke-WebRequest "$base/" -UseBasicParsing
        if ($page.Content -notmatch 'id="root"') { Write-Host "Dashboard page not served" -ForegroundColor Red; $ok = $false }
        $ids = @(Invoke-RestMethod "$base/api/integrations" | ForEach-Object { $_.id })
        foreach ($id in "demo-alpine", "demo-kitchen", "demo-gadgets") {
            if ($ids -notcontains $id) { Write-Host "Connection $id was not added" -ForegroundColor Red; $ok = $false }
        }

        $compared = 0
        foreach ($store in @(Invoke-RestMethod "http://127.0.0.1:8003/status")) {
            if (-not $store.marketplace_up) { Write-Host "$($store.shop): marketplace outage now, skipped"; continue }
            $id = "demo-$($store.id)"
            Invoke-RestMethod -Method Post "$base/api/integrations/$id/run" -Headers @{ "X-DataSentinel" = "1" } | Out-Null
            $run = $null
            for ($i = 0; $i -lt 100; $i++) {
                Start-Sleep -Milliseconds 300
                $run = @(Invoke-RestMethod "$base/api/runs?integration_id=$id&limit=1")[0]
                if ($run -and $run.status -ne "running") { break }
            }
            $truth = (@($store.problems) | ForEach-Object { $_.sku } | Sort-Object -Unique) -join ", "
            $found = (@(Invoke-RestMethod "$base/api/issues?status=open&integration_id=$id") |
                ForEach-Object { $_.sku } | Sort-Object -Unique) -join ", "
            $same = ($run.status -ne "error") -and ($truth -eq $found)
            $color = if ($same) { "Green" } else { "Red" }
            Write-Host ("{0,-40} broken: [{1}]  dashboard: [{2}]" -f $store.shop, $truth, $found) -ForegroundColor $color
            if (-not $same) { $ok = $false }
            $compared++
        }
        if ($compared -lt 2) { Write-Host "Fewer than 2 demo stores could be compared" -ForegroundColor Red; $ok = $false }
        return $(if ($ok) { "PASS" } else { "FAIL" })
    } finally {
        foreach ($proc in $server, $stores) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
        if ($null -eq $savedDataDir) { Remove-Item Env:DATASENTINEL_DATA_DIR -ErrorAction SilentlyContinue }
        else { $env:DATASENTINEL_DATA_DIR = $savedDataDir }
        Start-Sleep -Milliseconds 500
    }
}

# Throwaway credentials for this run only. The script runs inside your terminal session,
# so the previous values are restored at the end; otherwise anything you start later in
# the same terminal (e.g. the mock APIs) would keep these keys instead of the ones in .env.
$savedEnv = @{
    SOURCE_API_KEY        = $env:SOURCE_API_KEY
    DESTINATION_API_TOKEN = $env:DESTINATION_API_TOKEN
}
$env:SOURCE_API_KEY = "verify-" + [guid]::NewGuid().ToString("N")
$env:DESTINATION_API_TOKEN = "verify-" + [guid]::NewGuid().ToString("N")
try {

Write-Step "Lint (ruff)"
& $Python -m ruff check src tests
$results["Lint (ruff)"] = $(if ($LASTEXITCODE -eq 0) { "PASS" } else { "FAIL" })

Write-Step "Automated tests (pytest)"
& $Python -m pytest -q -p no:warnings
$results["Automated tests"] = $(if ($LASTEXITCODE -eq 0) { "PASS" } else { "FAIL" })

Write-Step "Config validation"
& $Python -m datasentinel check-config
$results["Config validation"] = $(if ($LASTEXITCODE -eq 0) { "PASS" } else { "FAIL" })

$fetchArgs = @("fetch", "--show", "0")
$fetchExpect = @("source 'source_shop': 12 items", "destination 'marketplace': 13 items")
$mapExpect = @(
    "source 'source_shop': 12 records -> 12 canonical products, 0 unmappable",
    "destination 'marketplace': 13 records -> 13 canonical products, 0 unmappable",
    "SKU-1008", "price=null",
    "SKU-1009", "stock=type_mismatch",
    "sku normalised from 'SKU-1012 '"
)
$results["Live: mock APIs -> connector"] = Invoke-Live "Live: mock APIs -> connector" @() $fetchArgs $fetchExpect
$results["Live: retry after injected 503s"] = Invoke-Live "Live: retry after injected 503s" @("--fail-first-n", "2") $fetchArgs $fetchExpect
$results["Live: connector -> field mapping"] = Invoke-Live "Live: connector -> field mapping" @() @("map") $mapExpect
$compareExpect = @(
    "matched SKUs: 11",
    "missing in destination: 1 | unexpected in destination: 1",
    "discrepancies: 13",
    "verdict: FAIL  (8 issue(s) at or above 'high'; highest: critical)",
    "by severity: critical 4 | high 4 | medium 3 | low 2 | info 0",
    "Fix first (critical): SKU-1001, SKU-1002, SKU-1010, SKU-1011",
    "Clean (identical on both sides): SKU-1007"
)
$results["Live: comparison + severity"] = Invoke-Live "Live: comparison + severity" @() @("compare", "--no-save") $compareExpect
$qaExpect = @(
    "8 failed, 9 passed",
    "DataSentinel QA verdict: FAIL (8 issue(s) at or above 'high')"
)
# Exit code 3 = the QA suite ran and the data failed the gate, which is correct for the seed data.
$results["Live: data QA suite (pytest)"] = Invoke-Live "Live: data QA suite (pytest)" @() @("qa", "--no-save") $qaExpect 3

$investigateExpect = @(
    "Investigation by built-in playbook: 7 product(s) at or above 'high'",
    "SKU-1001  CRITICAL",
    "SKU-1008  HIGH",
    "Likely cause:  The destination shows zero stock"
)
$results["Live: investigation (playbook)"] = Invoke-Live "Live: investigation (playbook)" @() @("investigate", "--no-save", "--provider", "playbook") $investigateExpect

Write-Step "Dashboard tests (vitest)"
if (Test-Path "web\node_modules") {
    Push-Location web
    $ErrorActionPreference = "Continue"
    npm test
    $results["Dashboard tests"] = $(if ($LASTEXITCODE -eq 0) { "PASS" } else { "FAIL" })
    $ErrorActionPreference = "Stop"
    Pop-Location
} else {
    Write-Host "Skipped: run 'npm ci' in web\ to install the dashboard's test tools." -ForegroundColor Yellow
    $results["Dashboard tests"] = "SKIP"
}

$results["Live: dashboard + demo stores"] = Invoke-DashboardDemo

} finally {
    foreach ($name in $savedEnv.Keys) {
        Set-Item -Path "Env:$name" -Value $savedEnv[$name] -ErrorAction SilentlyContinue
        if ($null -eq $savedEnv[$name]) { Remove-Item -Path "Env:$name" -ErrorAction SilentlyContinue }
    }
}

Write-Host "`n=== Summary ===" -ForegroundColor Cyan
$failed = 0
foreach ($k in $results.Keys) {
    $color = switch ($results[$k]) { "PASS" { "Green" } "SKIP" { "Yellow" } default { $failed++; "Red" } }
    Write-Host ("{0,-36} {1}" -f $k, $results[$k]) -ForegroundColor $color
}
exit $failed
