# Usage (PowerShell, from the folder holding the zip):
#   .\unpack.ps1 -Zip .\needful.zip
# Terminal-install only (the owner extracts in File Explorer into S:\CodeBase). Extracts into $HOME\needful, keeping data\, .env and config.local.yaml if they exist, then runs uv sync.
param([Parameter(Mandatory = $true)][string]$Zip)

$ErrorActionPreference = "Stop"
$dest = Join-Path $HOME "needful"
$tmp = Join-Path $env:TEMP ("needful-unpack-" + [guid]::NewGuid())
Expand-Archive -Path $Zip -DestinationPath $tmp
$src = Join-Path $tmp "needful"
New-Item -ItemType Directory -Force $dest | Out-Null
# Copy code over the old tree. data\ and .env are never in the zip, so they are untouched.
# areas.yaml may hold your edits (the starting list): keep the laptop copy if present.
# config.yaml is shipped and always replaced; per-machine settings live in config.local.yaml.
$keep = @("areas.yaml")
foreach ($f in $keep) {
  if (Test-Path (Join-Path $dest $f)) { Remove-Item (Join-Path $src $f) -ErrorAction SilentlyContinue }
}
Copy-Item -Path (Join-Path $src "*") -Destination $dest -Recurse -Force
Remove-Item -Recurse -Force $tmp
Set-Location $dest
uv sync
$n = (Get-ChildItem -Recurse -File -Path (Join-Path $dest "src")).Count
"unpacked: src_files=$n dest=$dest"
