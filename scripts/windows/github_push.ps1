# Puts this project on GitHub as a PRIVATE repo in your PERSONAL account. Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File scripts\windows\github_push.ps1 -User YOUR-GITHUB-NAME
# It refuses to continue if anything private (.env, config.local.yaml, a database, the data folder) would be uploaded.
param([Parameter(Mandatory = $true)][string]$User, [string]$Repo = "needful")
$ErrorActionPreference = "Continue"   # git prints progress on stderr; success is judged by exit codes below
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
if (-not (Test-Path .git)) { git init -b main | Out-Null }
git add .
$staged = git diff --cached --name-only
$bad = $staged | Where-Object { $_ -match '(^|/)(\.env|config\.local\.yaml|\.dev\.vars)$' -or $_ -match '\.(db|db-wal|db-shm)$' -or $_ -match '^(data|data-demo)/' }
if ($bad) { Write-Host "STOP: these private files would be uploaded:"; $bad; git reset | Out-Null; exit 1 }
Write-Host ("{0} files will be committed (none private)." -f @($staged).Count)
git -c user.name="$User" -c user.email="$User@users.noreply.github.com" commit -m "Needful: first upload" 2>&1 | Out-Null
$url = "https://github.com/$User/$Repo.git"
if (Get-Command gh -ErrorAction SilentlyContinue) {
  Write-Host "gh is installed: it must be signed in to your PERSONAL account (gh auth status)."
  gh repo create "$User/$Repo" --private --source . --remote origin --push
  if ($LASTEXITCODE -ne 0) { Write-Host "gh failed (exit $LASTEXITCODE). Run: gh auth status"; exit 1 }
} else {
  Write-Host "Create an EMPTY PRIVATE repo named '$Repo' at https://github.com/new (personal account, no README), then press Enter."
  Read-Host | Out-Null
  if (git remote | Where-Object { $_ -eq "origin" }) { git remote remove origin }
  git remote add origin $url
  git push -u origin main
  if ($LASTEXITCODE -ne 0) { Write-Host "Push failed (exit $LASTEXITCODE). Is the empty PRIVATE repo '$Repo' created in the right account?"; exit 1 }
}
Write-Host "Done: $url (private)."
