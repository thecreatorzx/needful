# Read-only report on what the GitHub repo exposes (changes nothing). Run inside the repo folder that has the .git directory:
#   powershell -ExecutionPolicy Bypass -File github_hygiene_check.ps1
# Prints file names and yes/no only; never prints a file's content.
$ErrorActionPreference = "Continue"
if (-not (Test-Path .git)) { Write-Host "FAIL  run this inside the folder that contains .git"; exit 1 }
Write-Host "remotes:"; git remote -v
Write-Host ""
foreach ($f in @("cloud/worker/wrangler.toml", "docs/phone.md", ".env", "config.local.yaml")) {
  $tracked = (git ls-files -- $f) -ne $null -and (git ls-files -- $f).Length -gt 0
  $everInHistory = (git log --all --oneline -- $f | Measure-Object).Count
  Write-Host ("{0,-30} tracked now: {1,-5} commits touching it: {2}" -f $f, $tracked, $everInHistory)
}
Write-Host ""
Write-Host "Files in the repo whose text mentions workers.dev (names only):"
git grep -l "workers.dev" -- . 2>$null
Write-Host ""
Write-Host "Repo visibility (needs the gh CLI signed in to your PERSONAL account, never the GoComet one):"
if (Get-Command gh -ErrorAction SilentlyContinue) { gh auth status 2>&1 | Select-String "Logged in|account"; gh repo view --json nameWithOwner,visibility 2>&1 }
else { Write-Host "gh is not installed: check Settings > General > Danger Zone on github.com instead." }
