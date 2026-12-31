<#
.SYNOPSIS
    Compiles AI Primer Agent into a single portable Windows executable
    (AI_Primer_Agent.exe) directly in the workspace root.
#>
param(
    [string]$WorkspaceRoot = "",
    [string]$OutputDir = "",
    [switch]$SkipSmokeTest,
    [switch]$SkipSuite
)

$ErrorActionPreference = "Stop"

function Resolve-BuilderPython {
    param(
        [string]$RootDir
    )

    $candidates = @(
        (Join-Path $RootDir "Software\Thonny\python.exe"),
        (Join-Path $RootDir "Thonny\python.exe"),
        (Join-Path $RootDir "021226\Thonny\python.exe")
    )

    foreach ($cand in $candidates) {
        if (Test-Path -LiteralPath $cand) {
            return $cand
        }
    }

    $py_cmd = Get-Command "python.exe" -ErrorAction SilentlyContinue

    if ($py_cmd) {
        return $py_cmd.Source
    }

    throw "No Python interpreter with venv support found. Install portable Thonny first."
}

$script_dir = Split-Path -Parent $MyInvocation.MyCommand.Path

$root_dir = if ([string]::IsNullOrWhiteSpace($WorkspaceRoot)) {
    if ((Split-Path -Leaf $script_dir) -ieq "Scripts") {
        Split-Path -Parent $script_dir
    } else {
        $script_dir
    }
} else {
    $WorkspaceRoot
}

$out_dir = if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $root_dir
} else {
    $OutputDir
}

$local_base = Join-Path $env:LOCALAPPDATA "DevHub"
$venv_dir   = Join-Path $local_base "build_venv"
$build_tmp  = Join-Path $local_base "build_tmp"

$venv_py = Join-Path $venv_dir "Scripts\python.exe"

if (-not (Test-Path -LiteralPath $out_dir)) {
    New-Item -ItemType Directory -Path $out_dir -Force | Out-Null
}

$host_py = Resolve-BuilderPython -RootDir $root_dir

Write-Host "[*] Workspace : $root_dir" -ForegroundColor Cyan
Write-Host "[*] Output    : $out_dir" -ForegroundColor Cyan
Write-Host "[*] Python    : $host_py" -ForegroundColor Cyan

if (-not $SkipSuite) {
    $tests_dir_gate = Join-Path $root_dir "tests"
    $suite_py = Join-Path $tests_dir_gate "test_dev_hub.py"

    Write-Host "[*] Running ruff + mypy + pytest gate on typed domain modules..." -ForegroundColor Cyan
    & $host_py -m ruff check (Join-Path $root_dir "bin\models.py") (Join-Path $tests_dir_gate "test_storage.py") (Join-Path $tests_dir_gate "test_mcp.py")
    if ($LASTEXITCODE -ne 0) { throw "Ruff lint gate failed (exit $LASTEXITCODE). Aborting EXE build." }
    & $host_py -m mypy
    if ($LASTEXITCODE -ne 0) { throw "Mypy type-check gate failed (exit $LASTEXITCODE). Aborting EXE build." }
    & $host_py -m pytest (Join-Path $tests_dir_gate "test_storage.py") (Join-Path $tests_dir_gate "test_mcp.py")
    if ($LASTEXITCODE -ne 0) { throw "Pytest unit gate failed (exit $LASTEXITCODE). Aborting EXE build." }

    if (Test-Path -LiteralPath $suite_py) {
        Write-Host "[*] Running mandatory pre-release test gate (tests\test_dev_hub.py --offline-only)..." -ForegroundColor Cyan
        & $host_py -u $suite_py --offline-only

        if ($LASTEXITCODE -ne 0) {
            throw "Pre-release automated test gate failed (exit $LASTEXITCODE). Aborting EXE build."
        }

        Write-Host "[PASS] Pre-release test gate passed 100%." -ForegroundColor Green
    }
}

if (Test-Path -LiteralPath $venv_py) {
    $venv_cfg = Join-Path $venv_dir "pyvenv.cfg"
    $stale_venv = $false

    if (Test-Path -LiteralPath $venv_cfg) {
        $cfg_txt = Get-Content -LiteralPath $venv_cfg -Raw -ErrorAction SilentlyContinue
        if ($cfg_txt -match '(?m)^home\s*=\s*(.+)$') {
            $home_dir = $Matches[1].Trim()
            if (-not (Test-Path -LiteralPath (Join-Path $home_dir "python.exe"))) {
                $stale_venv = $true
            }
        }
    }

    if ($stale_venv) {
        Write-Host "[*] Refreshing relocated PyInstaller build venv at $venv_dir..." -ForegroundColor Cyan
        Remove-Item -LiteralPath $venv_dir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

if (-not (Test-Path -LiteralPath $venv_py)) {
    Write-Host "[*] Creating isolated PyInstaller build venv at $venv_dir..." -ForegroundColor Cyan
    & $host_py -m venv $venv_dir

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create build venv (exit $LASTEXITCODE)."
    }
}

$has_pi = $false

try {
    & $venv_py -c "import PyInstaller" 2>$null | Out-Null

    if ($LASTEXITCODE -eq 0) {
        $has_pi = $true
    }
} catch {
    $has_pi = $false
}

if (-not $has_pi) {
    Write-Host "[*] Installing PyInstaller into isolated build venv via AV-safe PyPI relay..." -ForegroundColor Cyan

    $install_script = @"
import sys
sys.path.insert(0, r'$root_dir\bin')
import llm as pllm
res = pllm._pip_install_via_av_safe_transport(r'$venv_py', 'pyinstaller', timeout=300)
if res.returncode != 0:
    print(res.stdout)
    print(res.stderr, file=sys.stderr)
    sys.exit(res.returncode)
print('PyInstaller installed cleanly.')
"@

    & $host_py -c $install_script

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install PyInstaller into build venv (exit $LASTEXITCODE)."
    }
}

$has_pydantic = $false

try {
    & $venv_py -c "import pydantic" 2>$null | Out-Null

    if ($LASTEXITCODE -eq 0) {
        $has_pydantic = $true
    }
} catch {
    $has_pydantic = $false
}

if (-not $has_pydantic) {
    Write-Host "[*] Installing pydantic into isolated build venv via AV-safe PyPI relay..." -ForegroundColor Cyan

    $install_pyd = @"
import sys
sys.path.insert(0, r'$root_dir\bin')
import llm as pllm
res = pllm._pip_install_via_av_safe_transport(r'$venv_py', 'pydantic', timeout=300)
if res.returncode != 0:
    print(res.stdout)
    print(res.stderr, file=sys.stderr)
    sys.exit(res.returncode)
print('pydantic installed cleanly.')
"@

    & $host_py -c $install_pyd

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install pydantic into build venv (exit $LASTEXITCODE)."
    }
}

if (Test-Path -LiteralPath $build_tmp) {
    Remove-Item -LiteralPath $build_tmp -Recurse -Force -ErrorAction SilentlyContinue
}

New-Item -ItemType Directory -Path $build_tmp -Force | Out-Null

$app_ver = "2.1.0"
$upd_py = Join-Path $root_dir "bin\workspace.py"

if (Test-Path -LiteralPath $upd_py) {
    $upd_raw = Get-Content -LiteralPath $upd_py -Raw -ErrorAction SilentlyContinue
    if ($upd_raw -match '(?m)^\s*APP_VERSION\s*=\s*["'']([0-9]+\.[0-9]+\.[0-9]+)["'']') {
        $app_ver = $Matches[1]
    }
}

$vp = $app_ver.Split('.')
$v_tuple = "$($vp[0]), $($vp[1]), $($vp[2]), 0"
$v_str = "$app_ver.0"

$ver_file = Join-Path $build_tmp "version_info.txt"
$ver_text = @"
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=($v_tuple),
    prodvers=($v_tuple),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'AI Primer Agent'),
          StringStruct('FileDescription', 'AI Primer Agent - Portable AI Dev, GitHub & IT Services Console'),
          StringStruct('FileVersion', '$v_str'),
          StringStruct('InternalName', 'AI_Primer_Agent'),
          StringStruct('LegalCopyright', 'Copyright (c) 2026 downsway-uk (MIT License)'),
          StringStruct('OriginalFilename', 'AI_Primer_Agent.exe'),
          StringStruct('ProductName', 'AI Primer Agent'),
          StringStruct('ProductVersion', '$v_str')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@

$utf8_nobom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($ver_file, $ver_text, $utf8_nobom)

$bin_dir    = Join-Path $root_dir "bin"
$sysadmin_dir = Join-Path $root_dir "SysAdmin"
$sysadmin_bin = Join-Path $sysadmin_dir "bin"
$tpl_dir    = Join-Path $root_dir "Templates"
$entry_py   = Join-Path $bin_dir "app.py"
$work_dir   = Join-Path $build_tmp "work"
$spec_dir   = Join-Path $build_tmp "spec"

$hidden_mods = @(
    "customtkinter",
    "hub_regression_llm_matrix",
    "hub_regression_runner",
    "cline",
    "llm",
    "mcp",
    "models",
    "pydantic",
    "storage",
    "ui_views",
    "workspace",
    "sysadmin_backend",
    "sysadmin_installer"
)

$tests_dir = Join-Path $root_dir "tests"
$data_pairs = @(
    "$(Join-Path $bin_dir 'gemini_relay_node.cjs');bin",
    "$(Join-Path $bin_dir 'mcp.py');bin",
    "$(Join-Path $bin_dir 'storage.py');bin",
    "$(Join-Path $bin_dir 'models.py');bin",
    "$(Join-Path $tests_dir 'regression_cases.json');tests",
    "$(Join-Path $root_dir 'Scripts\relocate_suite.ps1');Scripts",
    "$(Join-Path $root_dir 'Scripts\build_child_exe.ps1');Scripts",
    "$(Join-Path $root_dir 'LICENSE');.",
    "$(Join-Path $root_dir 'README.md');.",
    "$(Join-Path $root_dir 'QUICKSTART.txt');.",
    "$(Join-Path $sysadmin_bin 'sysadmin-run.ps1');SysAdmin\bin",
    "$(Join-Path $sysadmin_bin 'sysadmin_backend.py');SysAdmin\bin",
    "$(Join-Path $sysadmin_bin 'sysadmin_installer.py');SysAdmin\bin",
    "$(Join-Path $sysadmin_bin 'ssh-dpapi.ps1');SysAdmin\bin",
    "$(Join-Path $sysadmin_bin 'ssh-askpass.ps1');SysAdmin\bin",
    "$(Join-Path $sysadmin_bin 'ssh-askpass.cmd');SysAdmin\bin",
    "$(Join-Path $sysadmin_bin 'win-ssh.sh');SysAdmin\bin",
    "$(Join-Path $sysadmin_bin 'launch_llm_silent.py');SysAdmin\bin",
    "$(Join-Path $sysadmin_dir 'Windows\connect_rdp.ps1');SysAdmin\Windows",
    "$(Join-Path $sysadmin_dir 'Windows\connect_winrm.ps1');SysAdmin\Windows",
    "$(Join-Path $sysadmin_dir 'Windows\win-rm.ps1');SysAdmin\Windows",
    "$(Join-Path $sysadmin_dir 'MacOS\connect_macos_ssh.ps1');SysAdmin\MacOS",
    "$(Join-Path $sysadmin_dir 'Linux\connect_linux_ssh.ps1');SysAdmin\Linux",
    "$(Join-Path $sysadmin_dir 'OpenInterpreter');SysAdmin\OpenInterpreter",
    "$(Join-Path $root_dir 'Skills');Skills",
    "$tpl_dir;Templates"
)

$targets_to_build = @(
    @{
        Ed      = "Main"
        Name    = "AI_Primer_Agent"
        Entry   = $entry_py
        Hidden  = $hidden_mods
        Exclude = @("pyinstrument", "hub_test_profiler")
        Expect  = "frozen=True"
    }
)

foreach ($tb in $targets_to_build) {
    $pi_args = @(
        "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name", $tb.Name,
        "--version-file", $ver_file,
        "--distpath", $out_dir,
        "--workpath", (Join-Path $work_dir $tb.Ed),
        "--specpath", $spec_dir,
        "--paths", $bin_dir,
        "--paths", $tests_dir,
        "--paths", $sysadmin_dir,
        "--paths", $sysadmin_bin,
        "--collect-data", "customtkinter"
    )

    foreach ($mod in $tb.Hidden) {
        $pi_args += @("--hidden-import", $mod)
    }

    foreach ($exm in $tb.Exclude) {
        $pi_args += @("--exclude-module", $exm)
    }

    foreach ($pair in $data_pairs) {
        $src_file = ($pair -split ";")[0]

        if (Test-Path -LiteralPath $src_file) {
            $pi_args += @("--add-data", $pair)
        }
    }

    $pi_args += $tb.Entry

    Write-Host "[*] Compiling $out_dir\$($tb.Name).exe ($($tb.Ed) Edition) with PyInstaller..." -ForegroundColor Cyan
    & $venv_py @pi_args

    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed for $($tb.Name) (exit $LASTEXITCODE)."
    }

    $exe_path = Join-Path $out_dir "$($tb.Name).exe"

    if (-not (Test-Path -LiteralPath $exe_path)) {
        throw "Expected output executable not found: $exe_path"
    }

    $exe_mb = [math]::Round((Get-Item -LiteralPath $exe_path).Length / 1MB, 2)
    Write-Host "[PASS] Built $exe_path ($exe_mb MB)." -ForegroundColor Green

    if (-not $SkipSmokeTest) {
        $smoke_dir = Join-Path $env:TEMP ("aaa_smoke_" + $tb.Ed + "_" + [guid]::NewGuid().ToString("N").Substring(0, 8))
        $smoke_out = Join-Path $smoke_dir "smoke.txt"

        New-Item -ItemType Directory -Path $smoke_dir -Force | Out-Null

        try {
            $smoke_exe = Join-Path $smoke_dir "$($tb.Name).exe"
            Copy-Item -LiteralPath $exe_path -Destination $smoke_exe -Force

            Write-Host "[*] Smoke-testing $($tb.Name).exe in clean folder ($smoke_dir)..." -ForegroundColor Cyan
            $proc = Start-Process -FilePath $smoke_exe -ArgumentList "--smoke-test --smoke-out `"$smoke_out`"" -PassThru -Wait

            if ($proc.ExitCode -ne 0) {
                throw "$($tb.Name).exe smoke test exited with code $($proc.ExitCode)."
            }

            if (-not (Test-Path -LiteralPath $smoke_out)) {
                throw "$($tb.Name).exe smoke test did not produce output file ($smoke_out)."
            }

            $smoke_txt = (Get-Content -LiteralPath $smoke_out -Raw).Trim()
            Write-Host "[PASS] Smoke test ($($tb.Ed)): $smoke_txt" -ForegroundColor Green

            if ($smoke_txt -notmatch "SMOKE_OK" -or $smoke_txt -notmatch "frozen=True" -or $smoke_txt -notmatch "templates_ok=True") {
                throw "Unexpected smoke test output for $($tb.Name): $smoke_txt"
            }

            # Also verify built-in First-Run Setup Wizard inside the same single AI_Primer_Agent.exe
            $setup_out = Join-Path $smoke_dir "setup_smoke.txt"
            $proc_s = Start-Process -FilePath $smoke_exe -ArgumentList "--setup --smoke-test --smoke-out `"$setup_out`"" -PassThru -Wait

            if ($proc_s.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $setup_out)) {
                throw "$($tb.Name).exe built-in setup smoke test failed (exit $($proc_s.ExitCode))."
            }

            $setup_txt = (Get-Content -LiteralPath $setup_out -Raw).Trim()
            Write-Host "[PASS] Built-in Setup smoke test: $setup_txt" -ForegroundColor Green

            if ($setup_txt -notmatch "SETUP_SMOKE_OK" -or $setup_txt -notmatch "frozen=True") {
                throw "Unexpected built-in setup smoke output: $setup_txt"
            }
        } finally {
            Remove-Item -LiteralPath $smoke_dir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

# Single-binary distribution: remove any retired standalone *_Setup.exe copy and sync AI_Primer_Agent.exe to root
$legacy_setup = Join-Path $out_dir "AI_Primer_Agent_Setup.exe"

if (Test-Path -LiteralPath $legacy_setup) {
    Remove-Item -LiteralPath $legacy_setup -Force -ErrorAction SilentlyContinue
}

$root_exe = Join-Path $root_dir "AI_Primer_Agent.exe"
$built_exe = Join-Path $out_dir "AI_Primer_Agent.exe"

if ((Test-Path -LiteralPath $built_exe) -and ($built_exe -ine $root_exe)) {
    Copy-Item -LiteralPath $built_exe -Destination $root_exe -Force
    Write-Host "[PASS] Synced single unified $built_exe -> $root_exe." -ForegroundColor Green
}

# Create copyable project-folder shortcut alongside AI_Primer_Agent.exe (WorkingDirectory blank -> opens shortcut's folder)
$lnk_dirs = @($out_dir)

if ($root_dir -ine $out_dir) {
    $lnk_dirs += $root_dir
}

foreach ($ld in $lnk_dirs) {
    $ld_exe = Join-Path $ld "AI_Primer_Agent.exe"

    if (Test-Path -LiteralPath $ld_exe) {
        $old_lnk = Join-Path $ld "AI Primer Agent.lnk"

        if (Test-Path -LiteralPath $old_lnk) {
            Remove-Item -LiteralPath $old_lnk -Force -ErrorAction SilentlyContinue
        }

        $ld_lnk = Join-Path $ld "AI_Primer_Agent.lnk"

        try {
            $wsh = New-Object -ComObject WScript.Shell
            $sc = $wsh.CreateShortcut($ld_lnk)
            $sc.TargetPath = $ld_exe
            $sc.WorkingDirectory = ""
            $sc.IconLocation = "$ld_exe,0"
            $sc.Description = "Launch AI Primer Agent in the folder where this shortcut is stored (copy to any project folder)."
            $sc.Save()
            Write-Host "[PASS] Created copyable shortcut $ld_lnk -> $ld_exe." -ForegroundColor Green
        } catch {
            Write-Host "[WARN] Could not create shortcut ${ld_lnk}: $_" -ForegroundColor Yellow
        }
    }
}

if (-not $SkipSuite) {
    Write-Host "[*] Note: First-run setup is now built directly into AI_Primer_Agent.exe (run Scripts\build_full_bundle.ps1 -OfflineBundle only if an air-gapped offline archive is needed)." -ForegroundColor Cyan
}


