<#
.SYNOPSIS
    Builds the lightweight Online Portable Setup executable (Releases\AI_Primer_Agent_Setup.exe,
    ~16-18 MB) which downloads the latest upstream version of each selected component at runtime.
    Pass -OfflineBundle to additionally build a full air-gapped 7-Zip SFX bundle
    (Releases\AI_Primer_Agent_Offline_Setup.exe).
#>
param(
    [string]$WorkspaceRoot = "",
    [string]$OutputDir = "",
    [switch]$RebuildExe,
    [switch]$OfflineBundle,
    [switch]$IncludeModels,
    [switch]$SkipMissingInstall
)

$ErrorActionPreference = "Stop"

function Resolve-7Zip {
    $candidates = @(
        "C:\Program Files\7-Zip\7z.exe",
        "C:\Program Files (x86)\7-Zip\7z.exe"
    )

    foreach ($cand in $candidates) {
        if (Test-Path -LiteralPath $cand) {
            $sfx = Join-Path (Split-Path -Parent $cand) "7z.sfx"

            if (Test-Path -LiteralPath $sfx) {
                return @{ Exe = $cand; Sfx = $sfx }
            }
        }
    }

    $cmd = Get-Command "7z.exe" -ErrorAction SilentlyContinue

    if ($cmd) {
        $sfx = Join-Path (Split-Path -Parent $cmd.Source) "7z.sfx"

        if (Test-Path -LiteralPath $sfx) {
            return @{ Exe = $cmd.Source; Sfx = $sfx }
        }
    }

    throw "7-Zip (7z.exe + 7z.sfx) is required to build AI_Primer_Agent_Setup.exe."
}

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

    throw "No Python interpreter found to stage missing portable components."
}

function Copy-FolderFast {
    param(
        [string]$SourceDir,
        [string]$DestDir,
        [string[]]$ExcludeDirs = @(),
        [string[]]$ExcludeFiles = @()
    )

    New-Item -ItemType Directory -Path $DestDir -Force | Out-Null

    $robo_args = @($SourceDir, $DestDir, "/E", "/XJ", "/R:1", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP")

    if ($ExcludeDirs.Count -gt 0) {
        $robo_args += "/XD"
        $robo_args += $ExcludeDirs
    }

    if ($ExcludeFiles.Count -gt 0) {
        $robo_args += "/XF"
        $robo_args += $ExcludeFiles
    }

    & robocopy.exe @robo_args | Out-Null

    if ($LASTEXITCODE -ge 8) {
        throw "robocopy failed copying $SourceDir -> $DestDir (exit $LASTEXITCODE)."
    }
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

if (-not (Test-Path -LiteralPath $out_dir)) {
    New-Item -ItemType Directory -Path $out_dir -Force | Out-Null
}

$app_exe = Join-Path $out_dir "AI_Primer_Agent.exe"

if ($RebuildExe -or (-not (Test-Path -LiteralPath $app_exe))) {
    Write-Host "[*] Building core standalone EXE (AI_Primer_Agent.exe) first..." -ForegroundColor Cyan
    $build_exe_ps1 = Join-Path $root_dir "Scripts\build_exe.ps1"

    if (-not (Test-Path -LiteralPath $build_exe_ps1)) {
        $build_exe_ps1 = Join-Path $root_dir "build_exe.ps1"
    }

    & $build_exe_ps1 -WorkspaceRoot $root_dir -OutputDir $out_dir -SkipSuite

    if ($LASTEXITCODE -ne 0) {
        throw "build_exe.ps1 failed (exit $LASTEXITCODE)."
    }
}

$utf8_nobom = New-Object System.Text.UTF8Encoding($false)
$launch_bat_online = @'
@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0relocate_suite.ps1"
exit /b 0
'@

if (-not $OfflineBundle) {
    $setup_exe = Join-Path $out_dir "AI_Primer_Agent_Setup.exe"
    Write-Host "[*] Building lightweight Online Portable Setup ($setup_exe)..." -ForegroundColor Cyan
    Copy-Item -LiteralPath $app_exe -Destination $setup_exe -Force

    $out_scripts = Join-Path $out_dir "Scripts"
    New-Item -ItemType Directory -Path $out_scripts -Force | Out-Null

    $root_reloc = Join-Path $root_dir "Scripts\relocate_suite.ps1"
    if (-not (Test-Path -LiteralPath $root_reloc)) {
        $root_reloc = Join-Path $root_dir "relocate_suite.ps1"
    }
    if ((Test-Path -LiteralPath $root_reloc) -and ($root_reloc -ine (Join-Path $out_scripts "relocate_suite.ps1"))) {
        Copy-Item -LiteralPath $root_reloc -Destination (Join-Path $out_scripts "relocate_suite.ps1") -Force
    }

    $root_lic = Join-Path $root_dir "LICENSE"
    if ((Test-Path -LiteralPath $root_lic) -and ($root_lic -ine (Join-Path $out_dir "LICENSE"))) {
        Copy-Item -LiteralPath $root_lic -Destination (Join-Path $out_dir "LICENSE") -Force
    }

    [System.IO.File]::WriteAllText((Join-Path $out_scripts "AI_Primer_Agent.bat"), $launch_bat_online, [System.Text.Encoding]::ASCII)

    # Verify Online Setup EXE in a clean temp folder (--smoke-test)
    $smoke_dir = Join-Path $env:TEMP ("aaa_setup_smoke_" + [guid]::NewGuid().ToString("N").Substring(0, 8))
    New-Item -ItemType Directory -Path $smoke_dir -Force | Out-Null
    $smoke_out = Join-Path $smoke_dir "setup_smoke.txt"

    try {
        $smoke_exe = Join-Path $smoke_dir "AI_Primer_Agent_Setup.exe"
        Copy-Item -LiteralPath $setup_exe -Destination $smoke_exe -Force
        $sp = Start-Process -FilePath $smoke_exe -ArgumentList "--smoke-test --smoke-out `"$smoke_out`"" -WorkingDirectory $smoke_dir -PassThru -Wait -NoNewWindow

        if (($sp.ExitCode -ne 0) -or (-not (Test-Path -LiteralPath $smoke_out))) {
            throw "AI_Primer_Agent_Setup.exe --smoke-test failed (exit $($sp.ExitCode))."
        }

        $stxt = (Get-Content -LiteralPath $smoke_out -Raw).Trim()

        if ($stxt -notmatch "SETUP_SMOKE_OK" -or $stxt -notmatch "frozen=True") {
            throw "Unexpected AI_Primer_Agent_Setup.exe smoke output: $stxt"
        }

        Write-Host "[PASS] Online Setup smoke test: $stxt" -ForegroundColor Green
    } finally {
        Remove-Item -LiteralPath $smoke_dir -Recurse -Force -ErrorAction SilentlyContinue
    }

    $app_mb = [math]::Round((Get-Item -LiteralPath $app_exe).Length / 1MB, 2)
    $set_mb = [math]::Round((Get-Item -LiteralPath $setup_exe).Length / 1MB, 2)
    Write-Host "[PASS] Built lightweight Online Setup $setup_exe ($set_mb MB)." -ForegroundColor Green

    $readme_txt = @"
AI Primer Agent - Portable Releases
===================================

- AI_Primer_Agent.exe ($app_mb MB): Standalone portable executable (tabless Core Console + Project Explorer
  with unified Tasks/Errors/Enhancements, GitHub repository management, clean 6-table SQLite Core DB,
  Multi-LLM Auto-Router, LocalLLM multi-model preset router, 11-repo docs-hub MCP, Show Thinking & Plan/Act
  sliders, all 8 Project Types including IT Services & PowerShell, Web Search ON/OFF).
- AI_Primer_Agent_Setup.exe ($set_mb MB): Lightweight Online Portable Setup Wizard. Extracts core app files,
  Projects\Templates\, Skills\, SysAdmin scripts, LICENSE & clean empty Data\hub.db, then downloads the latest upstream
  version of each selected component (Core, LocalLLM, optional WordPress/PHP, Debugging, Excel VBA) at runtime.
  (Pass -OfflineBundle to build_full_bundle.ps1 if you specifically need a full air-gapped offline bundle.)

License & Disclaimer
--------------------
Free and open-source software licensed under the MIT License (see LICENSE).
Provided "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, and with ZERO LIABILITY to the
fullest extent permitted by applicable law. Users bear sole responsibility for reviewing AI-generated
code/commands and maintaining backups before executing any actions.
"@

    [System.IO.File]::WriteAllText((Join-Path $out_dir "QUICKSTART.txt"), $readme_txt, $utf8_nobom)

    if ($out_dir -ine $root_dir) {
        Write-Host "[*] Syncing latest AI_Primer_Agent.exe & QUICKSTART.txt to $root_dir..." -ForegroundColor Cyan

        foreach ($sync_item in (Get-ChildItem -LiteralPath $out_dir -File -ErrorAction SilentlyContinue | Where-Object {
            ($_.Name -ieq "AI_Primer_Agent.exe") -or
            ($_.Name -ieq "QUICKSTART.txt")
        })) {
            $dst_sync = Join-Path $root_dir $sync_item.Name

            try {
                Copy-Item -LiteralPath $sync_item.FullName -Destination $dst_sync -Force -ErrorAction Stop
            } catch {
                Write-Host "[WARN] Could not overwrite '$dst_sync': $($_.Exception.Message)" -ForegroundColor Yellow
            }
        }

        Write-Host "[PASS] Synced latest executable & QUICKSTART.txt to $root_dir." -ForegroundColor Green
    }

    return
}

$seven_zip = Resolve-7Zip
$host_py   = Resolve-BuilderPython -RootDir $root_dir

$stage_dir = Join-Path $env:LOCALAPPDATA "DevHub\suite_stage"

if (Test-Path -LiteralPath $stage_dir) {
    Remove-Item -LiteralPath $stage_dir -Recurse -Force
}

New-Item -ItemType Directory -Path $stage_dir -Force | Out-Null

Write-Host "[*] Staging portable components in $stage_dir..." -ForegroundColor Cyan

$relocate_ps1 = @'
<#
.SYNOPSIS
    First-run path relocator for the portable AI Primer Agent Suite.
    Refreshes XAMPP & MCP paths when extracted to a new directory and launches AI_Primer_Agent.exe.
#>
param(
    [switch]$NoLaunch
)

$ErrorActionPreference = "Continue"
$suite_root = Split-Path -Parent $MyInvocation.MyCommand.Path
$stamp_file = Join-Path $suite_root ".suite_root.txt"

$prev_root = if (Test-Path -LiteralPath $stamp_file) {
    (Get-Content -LiteralPath $stamp_file -Raw).Trim()
} else {
    ""
}

if ($prev_root -ine $suite_root) {
    $sw_root = Join-Path $suite_root "Software"
    $xampp_setup = Join-Path $sw_root "XAMPP\setup_xampp.bat"
    if (-not (Test-Path -LiteralPath $xampp_setup)) { $xampp_setup = Join-Path $suite_root "XAMPP\setup_xampp.bat" }

    if (Test-Path -LiteralPath $xampp_setup) {
        Write-Host "[*] Refreshing portable XAMPP paths for $suite_root..." -ForegroundColor Cyan
        Push-Location (Split-Path -Parent $xampp_setup)

        try {
            "" | & cmd.exe /c "`"$xampp_setup`" -refresh" | Out-Null
        } finally {
            Pop-Location
        }
    }

    $utf8_nobom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($stamp_file, $suite_root, $utf8_nobom)

    # Re-wire portable Cline MCP servers into isolated $suite_root\Software\Cline\data\settings\cline_mcp_settings.json
    $cline_dir = if (Test-Path -LiteralPath (Join-Path $sw_root "Cline")) { Join-Path $sw_root "Cline" } elseif (Test-Path -LiteralPath (Join-Path $suite_root "Cline")) { Join-Path $suite_root "Cline" } else { Join-Path $sw_root "Cline" }
    $mcp_path = Join-Path $cline_dir "data\settings\cline_mcp_settings.json"
    $mcp_dir  = Split-Path -Parent $mcp_path

    if (-not (Test-Path -LiteralPath $mcp_dir)) {
        New-Item -ItemType Directory -Path $mcp_dir -Force | Out-Null
    }

    $node_exe = Join-Path $sw_root "NodeJS\node.exe"
    if (-not (Test-Path -LiteralPath $node_exe)) { $node_exe = Join-Path $suite_root "NodeJS\node.exe" }
    $node_cmd = if (Test-Path -LiteralPath $node_exe) { $node_exe } else { "node" }

    $dbg_root = if (Test-Path -LiteralPath (Join-Path $sw_root "DebugTools")) { Join-Path $sw_root "DebugTools" } else { Join-Path $suite_root "DebugTools" }
    $py_exe   = Join-Path $sw_root "Thonny\python.exe"
    if (-not (Test-Path -LiteralPath $py_exe)) { $py_exe = Join-Path $suite_root "Thonny\python.exe" }

    try {
        $doc = if (Test-Path -LiteralPath $mcp_path) {
            Get-Content -LiteralPath $mcp_path -Raw | ConvertFrom-Json
        } else {
            [PSCustomObject]@{ mcpServers = [PSCustomObject]@{} }
        }

        if (-not $doc.mcpServers) {
            $doc | Add-Member -NotePropertyName "mcpServers" -NotePropertyValue ([PSCustomObject]@{}) -Force
        }

        $dbg_noext = Join-Path $dbg_root "mcp-debugger\node_modules\@debugmcp\mcp-debugger\dist\cli"
        $dbg_js    = Join-Path $dbg_root "mcp-debugger\node_modules\@debugmcp\mcp-debugger\dist\cli.js"
        $dbg_mjs   = Join-Path $dbg_root "mcp-debugger\node_modules\@debugmcp\mcp-debugger\dist\cli.mjs"
        $dbg_entry = if (Test-Path -LiteralPath $dbg_noext) { $dbg_noext } elseif (Test-Path -LiteralPath $dbg_js) { $dbg_js } elseif (Test-Path -LiteralPath $dbg_mjs) { $dbg_mjs } else { "" }

        if ($dbg_entry) {
            $env_obj = if (Test-Path -LiteralPath $py_exe) { [PSCustomObject]@{ PYTHON = $py_exe } } else { [PSCustomObject]@{} }
            $doc.mcpServers | Add-Member -NotePropertyName "mcp-debugger" -NotePropertyValue ([PSCustomObject]@{
                command     = $node_cmd
                args        = @($dbg_entry)
                env         = $env_obj
                disabled    = $false
                autoApprove = @()
            }) -Force
        }

        $xd_entry = Join-Path $dbg_root "xdebug-mcp\node_modules\xdebug-mcp\dist\index.js"

        if (Test-Path -LiteralPath $xd_entry) {
            $doc.mcpServers | Add-Member -NotePropertyName "xdebug" -NotePropertyValue ([PSCustomObject]@{
                command     = $node_cmd
                args        = @($xd_entry)
                env         = [PSCustomObject]@{ XDEBUG_PORT = "9003"; LOG_LEVEL = "info" }
                disabled    = $false
                autoApprove = @()
            }) -Force
        }

        $cd_entry = Join-Path $dbg_root "chrome-devtools-mcp\node_modules\chrome-devtools-mcp\out\Default\gen\src\bin\chrome-devtools-mcp.js"

        if (Test-Path -LiteralPath $cd_entry) {
            $cd_args = @($cd_entry, "--slim", "--headless", "--no-usage-statistics")
            $edge_exe = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

            if (Test-Path -LiteralPath $edge_exe) {
                $cd_args += @("--executablePath", $edge_exe)
            }

            $doc.mcpServers | Add-Member -NotePropertyName "chrome-devtools" -NotePropertyValue ([PSCustomObject]@{
                command     = $node_cmd
                args        = $cd_args
                disabled    = $true
                autoApprove = @()
            }) -Force
        }

        $ws_py = Join-Path $cline_dir "hub_web_search.py"
        $py_cmd = $py_exe
        if (-not (Test-Path -LiteralPath $py_cmd)) { $py_cmd = Join-Path $sw_root "Python\python.exe" }
        if (-not (Test-Path -LiteralPath $py_cmd)) { $py_cmd = Join-Path $suite_root "Python\python.exe" }
        if ((Test-Path -LiteralPath $ws_py) -and (Test-Path -LiteralPath $py_cmd)) {
            $doc.mcpServers | Add-Member -NotePropertyName "web-search" -NotePropertyValue ([PSCustomObject]@{
                command     = $py_cmd
                args        = @($ws_py, "--mcp")
                disabled    = $true
                autoApprove = @("web_search", "fetch_url")
            }) -Force
        }

        [System.IO.File]::WriteAllText($mcp_path, ($doc | ConvertTo-Json -Depth 10), $utf8_nobom)
    } catch {
        Write-Host "  [WARN] Portable MCP relocation skipped: $_" -ForegroundColor Yellow
    }

    # Refresh localhost target OS in self-contained Data\hub.db for this host machine
    $db_file = Join-Path $suite_root "Data\hub.db"
    $py_rel  = $py_exe
    if ((Test-Path -LiteralPath $db_file) -and (Test-Path -LiteralPath $py_rel)) {
        try {
            $os_fix = "import platform, sqlite3, sys; " +
                "v=sys.getwindowsversion() if sys.platform=='win32' else None; " +
                "lbl=('Windows 11' if (v and v.major>=10 and v.build>=22000) else ('Windows 10' if (v and v.major>=10) else platform.system())); " +
                "con=sqlite3.connect(r'$db_file'); " +
                "con.execute('UPDATE workspaces SET os_type=? WHERE short_name=? AND target_type=?', (lbl, 'localhost', 'computer')); " +
                "con.commit(); con.close()"
            & $py_rel -c $os_fix | Out-Null
        } catch { }
    }

    # Non-destructively sync bundled open-standard Agent Skills into isolated $cline_dir\skills and %USERPROFILE%\.agents\skills
    $skills_src = Join-Path $suite_root "Skills"
    $skills_dsts = @(
        (Join-Path $cline_dir "skills"),
        (Join-Path $env:USERPROFILE ".agents\skills")
    )

    if (Test-Path -LiteralPath $skills_src) {
        try {
            foreach ($skills_dst in $skills_dsts) {
                if (-not (Test-Path -LiteralPath $skills_dst)) {
                    New-Item -ItemType Directory -Path $skills_dst -Force | Out-Null
                }

                foreach ($skill_dir in (Get-ChildItem -LiteralPath $skills_src -Directory -ErrorAction SilentlyContinue)) {
                    $skill_md = Join-Path $skill_dir.FullName "SKILL.md"

                    if (-not (Test-Path -LiteralPath $skill_md)) {
                        continue
                    }

                    $target_dir = Join-Path $skills_dst $skill_dir.Name

                    if (-not (Test-Path -LiteralPath $target_dir)) {
                        Copy-Item -LiteralPath $skill_dir.FullName -Destination $target_dir -Recurse -Force
                    }
                }
            }
        } catch {
            Write-Host "  [WARN] Portable Agent Skills sync skipped: $_" -ForegroundColor Yellow
        }
    }
}

if (-not $NoLaunch) {
    $app_agent = Join-Path $suite_root "AI_Primer_Agent.exe"

    if (Test-Path -LiteralPath $app_agent) {
        Start-Process -FilePath $app_agent -WorkingDirectory $suite_root
    }
}
'@

$launch_bat = @'
@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0relocate_suite.ps1"
exit /b 0
'@

$utf8_nobom = New-Object System.Text.UTF8Encoding($false)
$stage_scripts = Join-Path $stage_dir "Scripts"
New-Item -ItemType Directory -Path $stage_scripts -Force | Out-Null
$root_relocate = Join-Path $root_dir "Scripts\relocate_suite.ps1"
if (-not (Test-Path -LiteralPath $root_relocate)) {
    $root_relocate = Join-Path $root_dir "relocate_suite.ps1"
}
if (Test-Path -LiteralPath $root_relocate) {
    Copy-Item -LiteralPath $root_relocate -Destination (Join-Path $stage_scripts "relocate_suite.ps1") -Force
} else {
    [System.IO.File]::WriteAllText((Join-Path $stage_scripts "relocate_suite.ps1"), $relocate_ps1, $utf8_nobom)
}
[System.IO.File]::WriteAllText((Join-Path $stage_scripts "AI_Primer_Agent.bat"), $launch_bat, [System.Text.Encoding]::ASCII)

$components = @(
    @{ Id = "git";                 Dir = "Git";        InSoftware = $true  },
    @{ Id = "github_cli";          Dir = "GitHubCLI";  InSoftware = $true  },
    @{ Id = "nodejs";              Dir = "NodeJS";     InSoftware = $true  },
    @{ Id = "openssh";             Dir = "OpenSSH";    InSoftware = $true  },
    @{ Id = "python";              Dir = "Python";     InSoftware = $true  },
    @{ Id = "cline";               Dir = "Cline";      InSoftware = $true  },
    @{ Id = "portable_llm";        Dir = "LocalLLM";   InSoftware = $false },
    @{ Id = "thonny";              Dir = "Thonny";     InSoftware = $true  },
    @{ Id = "xampp";               Dir = "XAMPP";      InSoftware = $true  },
    @{ Id = "mcp_debugger";        Dir = "DebugTools"; InSoftware = $true  },
    @{ Id = "wp_cli";              Dir = "WP-CLI";     InSoftware = $true  },
    @{ Id = "excel_cli";           Dir = "ExcelCLI";   InSoftware = $true  },
    @{ Id = "agent_skills";        Dir = "Skills";     InSoftware = $false }
)

$missing_ids = @()

foreach ($comp in $components) {
    $rel_dst = if ($comp.InSoftware) { Join-Path "Software" $comp.Dir } else { $comp.Dir }
    $src_sw  = Join-Path $root_dir $rel_dst
    $src_leg = Join-Path $root_dir $comp.Dir
    $src     = if (Test-Path -LiteralPath $src_sw) { $src_sw } else { $src_leg }
    $dst     = Join-Path $stage_dir $rel_dst

    if (Test-Path -LiteralPath $src) {
        Write-Host "  [+] Copying portable $rel_dst..." -ForegroundColor Cyan

        if ($comp.Dir -eq "LocalLLM") {
            $ex_files = @("server.pid", "llama-server.log")

            if (-not $IncludeModels) {
                $ex_files += "*.gguf"
                $ex_files += "*.gguf.part"
            }

            Copy-FolderFast -SourceDir $src -DestDir $dst -ExcludeDirs @("__pycache__") -ExcludeFiles $ex_files
        } elseif ($comp.Dir -eq "XAMPP") {
            Copy-FolderFast -SourceDir $src -DestDir $dst -ExcludeDirs @("tmp") -ExcludeFiles @("*.log")
        } elseif ($comp.Dir -eq "Cline") {
            Copy-FolderFast -SourceDir $src -DestDir $dst -ExcludeDirs @("__pycache__", "data", "tasks", "worktrees") -ExcludeFiles @("cli-node-extra-ca-certs.pem", "*.log")
        } else {
            Copy-FolderFast -SourceDir $src -DestDir $dst -ExcludeDirs @("__pycache__")
        }
    } else {
        if ($comp.Dir -eq "DebugTools") {
            $missing_ids += @("mcp_debugger", "xdebug_mcp", "chrome_devtools_mcp")
        } elseif ($comp.Dir -eq "Skills") {
            Write-Host "  [INFO] Optional Skills mirror not found; skipping." -ForegroundColor Yellow
        } else {
            $missing_ids += $comp.Id
        }
    }
}

if (($missing_ids.Count -gt 0) -and (-not $SkipMissingInstall)) {
    $id_csv = $missing_ids -join ","
    Write-Host "[*] Installing missing portable component(s) into staging ($id_csv)..." -ForegroundColor Cyan

    $stage_py = @"
import sys
from pathlib import Path
sys.path.insert(0, r'$root_dir\bin')
import hub_installer as inst

stage = Path(r'$stage_dir')
wanted = set('$id_csv'.split(','))
for item in inst.CATALOG:
    if item['id'] in wanted:
        inst.install_item(item, 'portable', stage, print)
"@

    & $host_py -c $stage_py

    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install missing portable components into staging (exit $LASTEXITCODE)."
    }
}

Write-Host "[*] Staging self-contained empty Data\hub.db, Projects\Templates, Cline\hub_web_search.py & marker..." -ForegroundColor Cyan
[System.IO.File]::WriteAllText((Join-Path $stage_dir ".portable_install"), "self-contained-setup", $utf8_nobom)

$ws_src = Join-Path $root_dir "bin\hub_web_search.py"
$docs_src = Join-Path $root_dir "bin\hub_docs_mcp.py"
$cline_st = Join-Path $stage_dir "Software\Cline"
New-Item -ItemType Directory -Path $cline_st -Force | Out-Null
if (Test-Path -LiteralPath $ws_src) {
    Copy-Item -LiteralPath $ws_src -Destination (Join-Path $cline_st "hub_web_search.py") -Force
}
if (Test-Path -LiteralPath $docs_src) {
    Copy-Item -LiteralPath $docs_src -Destination (Join-Path $cline_st "hub_docs_mcp.py") -Force
}

$tpl_src = Join-Path $root_dir "Projects\Templates"
if (Test-Path -LiteralPath $tpl_src) {
    Copy-FolderFast -SourceDir $tpl_src -DestDir (Join-Path $stage_dir "Projects\Templates")
}

$stage_db_dir = Join-Path $stage_dir "Data"
New-Item -ItemType Directory -Path $stage_db_dir -Force | Out-Null
$stage_db = Join-Path $stage_db_dir "hub.db"
$seed_py = @"
import sqlite3, sys
from pathlib import Path
sys.path.insert(0, r'$root_dir\bin')
import hub_db as hdb
import hub_db_v3 as v3

dbp = Path(r'$stage_db')
hdb.init_db(db_path=dbp)
con = sqlite3.connect(str(dbp))
tbls = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
vt = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('view', 'trigger')").fetchall()]
p_cnt = con.execute('SELECT COUNT(*) FROM projects').fetchone()[0]
t_cnt = con.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]
e_cnt = con.execute('SELECT COUNT(*) FROM enhancements').fetchone()[0]
loc = con.execute("SELECT short_name, host, os_type FROM workspaces WHERE short_name='localhost' AND target_type='computer'").fetchone()
con.close()
assert set(tbls) == set(v3.SCHEMA_V3_TABLES) and not vt, (tbls, vt)
assert p_cnt == 0 and t_cnt == 0 and e_cnt == 0, f'Expected empty projects/tasks/enhancements: {p_cnt}/{t_cnt}/{e_cnt}'
assert loc, f'Missing default localhost workspace: {loc}'
print(f'[PASS] Seeded clean empty Core Data\\hub.db ({len(tbls)} tables, 0 views/triggers): localhost={loc}')
"@
$seed_file = Join-Path $stage_dir "_seed_v3_db.py"
[System.IO.File]::WriteAllText($seed_file, $seed_py, $utf8_nobom)
try {
    & $host_py $seed_file
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to build clean empty Data\hub.db (exit $LASTEXITCODE)."
    }
} finally {
    Remove-Item -LiteralPath $seed_file -Force -ErrorAction SilentlyContinue
}

Write-Host "[*] Refreshing unpacked 3rd-party portable sub-folders, Data\hub.db & launcher in $out_dir..." -ForegroundColor Cyan
$out_scripts = Join-Path $out_dir "Scripts"
New-Item -ItemType Directory -Path $out_scripts -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $stage_scripts "relocate_suite.ps1") -Destination (Join-Path $out_scripts "relocate_suite.ps1") -Force
Copy-Item -LiteralPath (Join-Path $stage_scripts "AI_Primer_Agent.bat") -Destination (Join-Path $out_scripts "AI_Primer_Agent.bat") -Force
Copy-Item -LiteralPath (Join-Path $stage_dir ".portable_install") -Destination (Join-Path $out_dir ".portable_install") -Force
New-Item -ItemType Directory -Path (Join-Path $out_dir "Data") -Force | Out-Null
Copy-Item -LiteralPath $stage_db -Destination (Join-Path $out_dir "Data\hub.db") -Force
if (Test-Path -LiteralPath (Join-Path $stage_dir "Projects\Templates")) {
    New-Item -ItemType Directory -Path (Join-Path $out_dir "Projects\Templates") -Force | Out-Null
    & robocopy.exe (Join-Path $stage_dir "Projects\Templates") (Join-Path $out_dir "Projects\Templates") /MIR /R:1 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
}

foreach ($old_name in @("Ai_Agent_Assistant.bat", "Ai_Agent_Assistant.exe", "Ai_Agent_Assistant_Setup.exe", "Launch_Ai_Agent_Assistant.bat", "Ai_Agent_Assistant_Suite.exe", "Ai_Agent_Assistant_Pro.bat", "Ai_Agent_Assistant_Pro.exe", "Ai_Agent_Assistant_Pro_Setup.exe")) {
    $legacy_f = Join-Path $out_dir $old_name
    if (Test-Path -LiteralPath $legacy_f) {
        Remove-Item -LiteralPath $legacy_f -Force -ErrorAction SilentlyContinue
    }
}

foreach ($comp in $components) {
    $rel_dst = if ($comp.InSoftware) { Join-Path "Software" $comp.Dir } else { $comp.Dir }
    $st_sub  = Join-Path $stage_dir $rel_dst
    $out_sub = Join-Path $out_dir $rel_dst

    if (Test-Path -LiteralPath $st_sub) {
        New-Item -ItemType Directory -Path $out_sub -Force | Out-Null
        & robocopy.exe $st_sub $out_sub /MIR /R:1 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null

        if ($LASTEXITCODE -ge 8) {
            throw "robocopy /MIR failed syncing $st_sub -> $out_sub (exit $LASTEXITCODE)."
        }
    }
    if ($comp.InSoftware) {
        $old_out = Join-Path $out_dir $comp.Dir
        if (Test-Path -LiteralPath $old_out) {
            Remove-Item -LiteralPath $old_out -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

$setup_exe = Join-Path $out_dir "AI_Primer_Agent_Offline_Setup.exe"
$set_mb = 0
try {
    foreach ($rm_f in @("AI_Primer_Agent.exe", "AI_Primer_Agent.bat", "Ai_Agent_Assistant.exe", "Ai_Agent_Assistant_Pro.exe", "Ai_Agent_Assistant.bat", "Ai_Agent_Assistant_Pro.bat")) {
        $rp = Join-Path $stage_dir $rm_f
        if (Test-Path -LiteralPath $rp) { Remove-Item -LiteralPath $rp -Force }
    }
    $st_data = Join-Path $stage_dir "Data"
    if (Test-Path -LiteralPath $st_data) { Remove-Item -LiteralPath $st_data -Recurse -Force }
    New-Item -ItemType Directory -Path $st_data -Force | Out-Null

    Copy-Item -LiteralPath $app_exe -Destination (Join-Path $stage_dir "AI_Primer_Agent.exe") -Force
    if (Test-Path -LiteralPath (Join-Path $root_dir "LICENSE")) {
        Copy-Item -LiteralPath (Join-Path $root_dir "LICENSE") -Destination (Join-Path $stage_dir "LICENSE") -Force
        if ((Join-Path $root_dir "LICENSE") -ine (Join-Path $out_dir "LICENSE")) {
            Copy-Item -LiteralPath (Join-Path $root_dir "LICENSE") -Destination (Join-Path $out_dir "LICENSE") -Force
        }
    }
    [System.IO.File]::WriteAllText((Join-Path $stage_scripts "AI_Primer_Agent.bat"), $launch_bat, [System.Text.Encoding]::ASCII)
    Copy-Item -LiteralPath (Join-Path $out_dir "Data\hub.db") -Destination (Join-Path $st_data "hub.db") -Force

    if (Test-Path -LiteralPath $setup_exe) { Remove-Item -LiteralPath $setup_exe -Force }
    Write-Host "[*] Creating self-extracting setup $setup_exe (7-Zip LZMA2)..." -ForegroundColor Cyan

    Push-Location $stage_dir
    try {
        & $seven_zip.Exe "a" "-t7z" "-mx=5" "-md=16m" "-mmt=4" "-sfx$($seven_zip.Sfx)" $setup_exe "*"
        if ($LASTEXITCODE -ne 0) { throw "7-Zip SFX build failed for $setup_exe (exit $LASTEXITCODE)." }
    } finally {
        Pop-Location
    }
    $set_mb = [math]::Round((Get-Item -LiteralPath $setup_exe).Length / 1MB, 1)
    Write-Host "[PASS] Built $setup_exe ($set_mb MB)." -ForegroundColor Green
} finally {
    Remove-Item -LiteralPath $stage_dir -Recurse -Force -ErrorAction SilentlyContinue
}

$app_mb = if (Test-Path -LiteralPath $app_exe) { [math]::Round((Get-Item -LiteralPath $app_exe).Length / 1MB, 2) } else { 0 }

$readme_txt = @"
AI Primer Agent - Portable Releases
===================================

- AI_Primer_Agent.exe ($app_mb MB): Standalone portable executable (tabless Core Console + Project Explorer
  with unified Tasks/Errors/Enhancements, GitHub repository management, clean 6-table SQLite Core DB,
  Multi-LLM Auto-Router, LocalLLM multi-model preset router, 11-repo docs-hub MCP, Show Thinking & Plan/Act
  sliders, all 8 Project Types including IT Services & PowerShell, Web Search ON/OFF).
- AI_Primer_Agent_Offline_Setup.exe ($set_mb MB): Full self-contained offline setup with clean empty
  Data\hub.db (6 Core tables, 0 projects/tasks/enhancements, auto-detected localhost OS),
  Projects\Templates\, Skills\ (including cross-os-target-admin & github-repo-ops), LICENSE, and all bundled portable tools.

License & Disclaimer
--------------------
Free and open-source software licensed under the MIT License (see LICENSE).
Provided "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, and with ZERO LIABILITY to the
fullest extent permitted by applicable law. Users bear sole responsibility for reviewing AI-generated
code/commands and maintaining backups before executing any actions.
"@

[System.IO.File]::WriteAllText((Join-Path $out_dir "QUICKSTART.txt"), $readme_txt, $utf8_nobom)

if ($out_dir -ine $root_dir) {
    Write-Host "[*] Syncing latest AI_Primer_Agent.exe & QUICKSTART.txt to $root_dir..." -ForegroundColor Cyan

    foreach ($sync_item in (Get-ChildItem -LiteralPath $out_dir -File -ErrorAction SilentlyContinue | Where-Object {
        ($_.Name -ieq "AI_Primer_Agent.exe") -or
        ($_.Name -ieq "QUICKSTART.txt")
    })) {
        $dst_sync = Join-Path $root_dir $sync_item.Name

        try {
            Copy-Item -LiteralPath $sync_item.FullName -Destination $dst_sync -Force -ErrorAction Stop
        } catch {
            Write-Host "[WARN] Could not overwrite '$dst_sync': $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }

    Write-Host "[PASS] Synced latest executable & QUICKSTART.txt to $root_dir." -ForegroundColor Green
}


