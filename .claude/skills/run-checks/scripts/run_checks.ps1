# Runs backend and frontend checks, prints failures, then a summary table.
# Usage: run_checks.ps1 [backend|frontend]
param([string]$Which = "all")
$root = Resolve-Path (Join-Path $PSScriptRoot "../../../..")
$results = @()
$logs = @{}

function Invoke-Check($name, $dir, $cmd) {
  Push-Location (Join-Path $root $dir)
  try { $out = & cmd /c "$cmd 2>&1" | Out-String; $code = $LASTEXITCODE }
  finally { Pop-Location }
  $script:logs[$name] = $out
  $script:results += [pscustomobject]@{ Check = $name; Result = $(if ($code -eq 0) { "pass" } else { "FAIL" }); Exit = $code }
}

if ($Which -eq "all" -or $Which -eq "backend") {
  Invoke-Check "backend: sync" "backend" "uv sync"
  Invoke-Check "backend: ruff check" "backend" "uv run ruff check ."
  Invoke-Check "backend: ruff format" "backend" "uv run ruff format --check ."
  Invoke-Check "backend: mypy" "backend" "uv run mypy"
  Invoke-Check "backend: pytest" "backend" "uv run pytest"
}
if ($Which -eq "all" -or $Which -eq "frontend") {
  Invoke-Check "frontend: install" "frontend" "npm install"
  Invoke-Check "frontend: format:check" "frontend" "npm run format:check"
  Invoke-Check "frontend: lint" "frontend" "npm run lint"
  Invoke-Check "frontend: typecheck" "frontend" "npm run typecheck"
  Invoke-Check "frontend: test" "frontend" "npm run test"
  Invoke-Check "frontend: build" "frontend" "npm run build"
}

foreach ($r in $results | Where-Object { $_.Result -eq "FAIL" }) {
  Write-Host "=== FAILED: $($r.Check) (last 40 lines) ==="
  ($logs[$r.Check] -split "`n" | Select-Object -Last 40) -join "`n" | Write-Host
}
Write-Host ""
Write-Host "Summary"
$results | Format-Table -AutoSize | Out-String | Write-Host
Write-Host "(pytest skips integration tests when PostgreSQL is not running)"
if ($results | Where-Object { $_.Result -eq "FAIL" }) { exit 1 } else { exit 0 }
