# Deploys the cloud Worker. Reads CLOUDFLARE_D1_ID from the laptop .env (add the line once: `wrangler d1 list` shows the id),
# writes cloud\worker\wrangler.toml from the template (that file is never in the zip, so an extract never resets it),
# makes sure the database tables exist (safe to repeat), then deploys. Your tokens stay in Cloudflare.
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File S:\CodeBase\needful\scripts\windows\deploy_worker.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$envFile = Join-Path $root ".env"
if (-not (Test-Path $envFile)) { throw "No .env file in $root. Add the line CLOUDFLARE_D1_ID=<database id> to it." }
$id = $null
foreach ($line in Get-Content $envFile) {
  if ($line -match '^\s*CLOUDFLARE_D1_ID\s*=\s*(.+?)\s*$') { $id = $Matches[1].Trim('"').Trim("'") }
}
if (-not $id -or $id -eq "PASTE_ID_FROM_WRANGLER_D1_CREATE") { throw "Add the line CLOUDFLARE_D1_ID=<database id> to $envFile (run: wrangler d1 list)." }
$dir = Join-Path $root "cloud\worker"
$text = (Get-Content (Join-Path $dir "wrangler.template.toml") -Raw).Replace("PASTE_ID_FROM_WRANGLER_D1_CREATE", $id)
[System.IO.File]::WriteAllText((Join-Path $dir "wrangler.toml"), $text, (New-Object System.Text.UTF8Encoding($false)))
Push-Location $dir
try {
  wrangler d1 execute needful --remote --file=schema.sql
  if ($LASTEXITCODE -ne 0) { throw "Creating the tables failed (see the red line above)." }
  wrangler deploy
  if ($LASTEXITCODE -ne 0) { throw "Deploy failed (see the red line above)." }
  Write-Host "Deployed. Open your Worker address to check."
} finally { Pop-Location }
