# Needful M0 laptop check. Read-only. Prints PASS/FAIL/INFO and counts only:
# no file names, window titles, URLs or personal text.
# Run in an ADMIN PowerShell (manage-bde needs admin).

$ErrorActionPreference = "Continue"

function Show($status, $name, $detail) { "{0,-5} {1,-28} {2}" -f $status, $name, $detail }

# 1. Windows edition and account type
$os = Get-CimInstance Win32_OperatingSystem
Show "INFO" "windows" ("{0} build {1}" -f $os.Caption, $os.BuildNumber)
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Show ($(if ($isAdmin) { "PASS" } else { "FAIL" })) "admin_shell" ("is_admin=" + $isAdmin)
$domain = (Get-CimInstance Win32_ComputerSystem).PartOfDomain
Show ($(if (-not $domain) { "PASS" } else { "FAIL" })) "not_domain_joined" ("domain_joined=" + $domain)
$prov = @(Get-ChildItem "HKLM:\SOFTWARE\Microsoft\Enrollments" -ErrorAction SilentlyContinue |
  ForEach-Object { (Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue).ProviderID } | Where-Object { $_ })
Show "INFO" "mdm_enrollment_providers" ("count={0} names={1}" -f $prov.Count, ($prov -join ","))

# 2. Encryption (HARD STOP if not on)
$bde = manage-bde -status C: 2>&1 | Out-String
$on = $bde -match "Protection On"
Show ($(if ($on) { "PASS" } else { "FAIL" })) "disk_encryption_C" ("protection_on=" + $on + " (FAIL = hard stop, no tracker)")

# 2a. The drive that holds the project and data\needful.db must be encrypted too
$proj = Split-Path -Qualifier (Split-Path (Split-Path $PSScriptRoot))
if ($proj) {
  $pb = manage-bde -status $proj 2>&1 | Out-String
  $pon = $pb -match "Protection On"
  Show ($(if ($pon) { "PASS" } else { "FAIL" })) "disk_encryption_data_drive" ("drive=$proj protection_on=$pon (FAIL = hard stop, no tracker)")
  $pm = [regex]::Match($pb, "Percentage Encrypted\s*:\s*(\S+)")
  Show "INFO" "data_drive_percent_encrypted" $(if ($pm.Success) { $pm.Groups[1].Value } else { "n/a" })
}

# 2b. Management and encryption detail (YES/NO and status words only)
$ds = dsregcmd /status 2>&1 | Out-String
foreach ($k in "AzureAdJoined", "WorkplaceJoined", "DomainJoined") {
  $m = [regex]::Match($ds, "$k\s*:\s*(\w+)")
  Show "INFO" "dsreg_$k" $(if ($m.Success) { $m.Groups[1].Value } else { "n/a" })
}
$mdmUrl = [regex]::Match($ds, "MdmUrl\s*:\s*(\S+)").Success
Show "INFO" "dsreg_mdm_url_present" ("present=" + $mdmUrl)
$joined = [regex]::Matches($ds, "(AzureAdJoined|WorkplaceJoined|DomainJoined)\s*:\s*YES").Count
Show ($(if ($joined -eq 0 -and -not $mdmUrl) { "PASS" } else { "FAIL" })) "not_employer_managed" ("joined_flags_yes=$joined mdm_url=$mdmUrl (FAIL: stop, no tracker)")
foreach ($k in "Conversion Status", "Protection Status", "Encryption Method") {
  $m = [regex]::Match($bde, "$k\s*:\s*(.+)")
  Show "INFO" ("bde_" + ($k -replace " ", "_")) $(if ($m.Success) { $m.Groups[1].Value.Trim() } else { "n/a" })
}
$tpm = Get-Tpm -ErrorAction SilentlyContinue
Show "INFO" "tpm" ("present=" + $tpm.TpmPresent + " ready=" + $tpm.TpmReady)
$sb = try { Confirm-SecureBootUEFI } catch { "n/a" }
Show "INFO" "secure_boot" "$sb"
Show "INFO" "windows_edition_id" ((Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion").EditionID)

# 3. GPU
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) {
  $g = (nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader) -join ";"
  Show "PASS" "gpu" $g
  $cuda = (nvidia-smi | Select-String "CUDA Version").ToString().Trim()
  Show "INFO" "cuda_driver_support" ($cuda -replace ".*(CUDA Version: [0-9.]+).*", '$1')
} else { Show "FAIL" "gpu" "nvidia-smi not found" }

# 4. Power state
$batt = @(Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue).Count
Show "INFO" "battery_present" ("batteries=$batt")

# 5. Tools
foreach ($t in "winget", "git", "uv", "ollama") {
  $c = Get-Command $t -ErrorAction SilentlyContinue
  if ($c) {
    $v = (& $t --version 2>&1 | Select-Object -First 1)
    Show "PASS" $t "$v"
  } else { Show "FAIL" $t "not installed" }
}

# 6. Ollama models (names are public model tags, not personal data)
if (Get-Command ollama -ErrorAction SilentlyContinue) {
  $models = ollama list 2>&1 | Select-Object -Skip 1 | ForEach-Object { ($_ -split "\s+")[0] }
  foreach ($m in "llama3.1:8b", "qwen2.5-coder:7b") {
    Show ($(if ($models -contains $m) { "PASS" } else { "FAIL" })) "ollama_model" $m
  }
}

# 7. ActivityWatch (only report; install ONLY after encryption PASS)
$aw = Get-Process -Name "aw-server*", "aw-qt" -ErrorAction SilentlyContinue
Show "INFO" "activitywatch_processes" ("running=" + @($aw).Count)

# 8. Disk
$free = [math]::Round((Get-PSDrive C).Free / 1GB, 1)
Show ($(if ($free -ge 20) { "PASS" } else { "FAIL" })) "free_disk_gb" "$free (need >= 20)"
