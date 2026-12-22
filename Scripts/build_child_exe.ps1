<#
.SYNOPSIS
    Compiles a stripped, profile-scoped Child .exe from the AI Primer Agent baseline
    directly into the target project folder based on app_profile.json.
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$ProfilePath,
    [string]$OutputDir = "",
    [string]$WorkspaceRoot = "",
    [switch]$SkipSmokeTest
)

$ErrorActionPreference = "Stop"

$script_dir = Split-Path -Parent $MyInvocation.MyCommand.Path

$root_dir = if ([string]::IsNullOrWhiteSpace($WorkspaceRoot)) {
    if ((Split-Path -Leaf $script_dir) -ieq "Scripts") { Split-Path -Parent $script_dir } else { $script_dir }
} else { $WorkspaceRoot }

if (-not (Test-Path -LiteralPath $ProfilePath)) {
    throw "Profile not found: $ProfilePath"
}

$profile  = Get-Content -LiteralPath $ProfilePath -Raw | ConvertFrom-Json
$exe_name = ($profile.exe_name -replace '[^A-Za-z0-9_.-]+', '_')

if ([string]::IsNullOrWhiteSpace($exe_name)) {
    $exe_name = "AI_Child_Agent"
}

$out_dir = if (-not [string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir
} elseif (-not [string]::IsNullOrWhiteSpace($profile.source_dir)) {
    $profile.source_dir
} else {
    Split-Path -Parent $ProfilePath
}

if (-not (Test-Path -LiteralPath $out_dir)) {
    New-Item -ItemType Directory -Path $out_dir -Force | Out-Null
}

$venv_py   = Join-Path $env:LOCALAPPDATA "DevHub\build_venv\Scripts\python.exe"
$build_tmp = Join-Path $env:LOCALAPPDATA ("DevHub\child_build_" + $exe_name)

if (-not (Test-Path -LiteralPath $venv_py)) {
    throw "PyInstaller venv not found at $venv_py. Run Scripts\build_exe.ps1 first."
}

if (Test-Path -LiteralPath $build_tmp) {
    Remove-Item -LiteralPath $build_tmp -Recurse -Force -ErrorAction SilentlyContinue
}

New-Item -ItemType Directory -Path $build_tmp -Force | Out-Null

$bin_dir      = Join-Path $root_dir "bin"
$sysadmin_dir = Join-Path $root_dir "SysAdmin"
$sysadmin_bin = Join-Path $sysadmin_dir "bin"
$tpl_root     = Join-Path $root_dir "Templates"
$skills_root  = Join-Path $root_dir "Skills"

$hidden_mods = @(
    "hub_paths", "hub_auto_router", "hub_backend", "hub_capabilities", "hub_chat_ui",
    "hub_child_builder", "hub_console_setup_ui",
    "hub_db", "hub_db_v3", "hub_db_targets", "hub_mcp_schema_proxy", "hub_debug_tools",
    "hub_embedded_cline", "hub_enhancements_ui", "hub_github", "hub_installer", "hub_llm_discovery",
    "hub_logger", "hub_playbooks", "hub_playbook_ui", "hub_portable_llm", "hub_project_wizard_ui",
    "hub_projects", "hub_router_guards", "hub_skills", "hub_setup_ui", "hub_template_engine",
    "hub_vault", "hub_web_search", "hub_docs_mcp", "gemini_relay", "sysadmin_backend", "sysadmin_installer",
    "customtkinter"
)

if ($profile.include_remote_access) { $hidden_mods += "hub_remote_ops" }
if ($profile.include_open_interpreter) { $hidden_mods += "hub_open_interpreter" }

$stage_tpl = Join-Path $build_tmp "Templates"
New-Item -ItemType Directory -Path $stage_tpl -Force | Out-Null

if (Test-Path -LiteralPath (Join-Path $tpl_root "_Common")) {
    Copy-Item -LiteralPath (Join-Path $tpl_root "_Common") -Destination (Join-Path $stage_tpl "_Common") -Recurse -Force
}

$allowed_types = @($profile.project_types)
if ($allowed_types -notcontains "Python") { $allowed_types += "Python" }

foreach ($pt in $allowed_types) {
    $t_src = Join-Path $tpl_root $pt
    if (Test-Path -LiteralPath $t_src) {
        Copy-Item -LiteralPath $t_src -Destination (Join-Path $stage_tpl $pt) -Recurse -Force
    }
}

$stage_skills = Join-Path $build_tmp "Skills"
New-Item -ItemType Directory -Path $stage_skills -Force | Out-Null

foreach ($sk in @($profile.skills)) {
    $s_src = Join-Path $skills_root $sk
    if (Test-Path -LiteralPath $s_src) {
        Copy-Item -LiteralPath $s_src -Destination (Join-Path $stage_skills $sk) -Recurse -Force
    }
}

# Stage any AI-deployed project-scoped skills (<Project>\.cline\skills\*) and templates (<Project>\Templates\*)
$proj_roots = @()
if (-not [string]::IsNullOrWhiteSpace($profile.source_dir)) { $proj_roots += $profile.source_dir }
if (-not [string]::IsNullOrWhiteSpace($profile.managed_project_dir)) { $proj_roots += $profile.managed_project_dir }
$proj_roots += (Split-Path -Parent $ProfilePath)

foreach ($pr in ($proj_roots | Select-Object -Unique)) {
    $proj_sk_dir = Join-Path $pr ".cline\skills"
    if (Test-Path -LiteralPath $proj_sk_dir) {
        foreach ($sd in (Get-ChildItem -LiteralPath $proj_sk_dir -Directory -ErrorAction SilentlyContinue)) {
            Copy-Item -LiteralPath $sd.FullName -Destination (Join-Path $stage_skills $sd.Name) -Recurse -Force
        }
    }

    $proj_tpl_dir = Join-Path $pr "Templates"
    if (Test-Path -LiteralPath $proj_tpl_dir) {
        foreach ($td in (Get-ChildItem -LiteralPath $proj_tpl_dir -ErrorAction SilentlyContinue)) {
            Copy-Item -LiteralPath $td.FullName -Destination (Join-Path $stage_tpl $td.Name) -Recurse -Force
        }
    }
}

$data_pairs = @(
    "$ProfilePath;.", "$(Join-Path $bin_dir 'gemini_relay_node.cjs');bin",
    "$(Join-Path $bin_dir 'hub_web_search.py');bin", "$(Join-Path $bin_dir 'hub_docs_mcp.py');bin",
    "$(Join-Path $root_dir 'LICENSE');.", "$stage_skills;Skills", "$stage_tpl;Templates"
)

if ($profile.include_remote_access) {
    $data_pairs += "$(Join-Path $bin_dir 'hub_remote_ops.py');bin"
    $rem_files = @("bin\sysadmin-run.ps1", "bin\ssh-dpapi.ps1", "Windows\connect_rdp.ps1", "Windows\connect_winrm.ps1", "Windows\win-rm.ps1", "Linux\connect_linux_ssh.ps1", "MacOS\connect_macos_ssh.ps1")

    foreach ($rel_s in $rem_files) {
        $full_s = Join-Path $sysadmin_dir $rel_s
        if (Test-Path -LiteralPath $full_s) {
            $data_pairs += "$full_s;SysAdmin\$(Split-Path -Parent $rel_s)"
        }
    }
}

if ($profile.include_open_interpreter) {
    $data_pairs += "$(Join-Path $bin_dir 'hub_open_interpreter.py');bin"
    $oi_dir = Join-Path $sysadmin_dir "OpenInterpreter"
    if (Test-Path -LiteralPath $oi_dir) { $data_pairs += "$oi_dir;SysAdmin\OpenInterpreter" }
}

$pi_args = @(
    "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
    "--collect-data", "customtkinter",
    "--name", $exe_name, "--distpath", $out_dir,
    "--workpath", (Join-Path $build_tmp "work"), "--specpath", (Join-Path $build_tmp "spec"),
    "--paths", $bin_dir, "--paths", $sysadmin_dir, "--paths", $sysadmin_bin
)

foreach ($mod in $hidden_mods) {
    $pi_args += @("--hidden-import", $mod)
}

foreach ($pair in $data_pairs) {
    $src_f = ($pair -split ";")[0]
    if (Test-Path -LiteralPath $src_f) {
        $pi_args += @("--add-data", $pair)
    }
}

$pi_args += (Join-Path $bin_dir "dev_hub.py")

Write-Host "[*] Building stripped Child .exe: $out_dir\$exe_name.exe..." -ForegroundColor Cyan
& $venv_py @pi_args

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed for $exe_name (exit $LASTEXITCODE)."
}

$exe_out = Join-Path $out_dir "$exe_name.exe"
$exe_mb  = [math]::Round((Get-Item -LiteralPath $exe_out).Length / 1MB, 2)
Write-Host "[PASS] Built child executable: $exe_out ($exe_mb MB)" -ForegroundColor Green

if (-not $SkipSmokeTest) {
    $smoke_out = Join-Path $build_tmp "child_smoke.txt"
    $proc = Start-Process -FilePath $exe_out -ArgumentList "--smoke-test --smoke-out `"$smoke_out`"" -PassThru -Wait

    if ($proc.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $smoke_out)) {
        throw "Child smoke test failed (exit $($proc.ExitCode))."
    }

    Write-Host "[PASS] Child smoke test: $((Get-Content -LiteralPath $smoke_out -Raw).Trim())" -ForegroundColor Green
}
