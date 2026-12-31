<#
.SYNOPSIS
    First-run path relocator for the portable AI Primer Agent Suite.
    Refreshes XAMPP & MCP paths when extracted to a new directory and launches AI_Primer_Agent.exe.
#>
param(
    [switch]$NoLaunch
)

$ErrorActionPreference = "Continue"
$script_dir = Split-Path -Parent $MyInvocation.MyCommand.Path

$suite_root = if ((Split-Path -Leaf $script_dir) -ieq "Scripts") {
    Split-Path -Parent $script_dir
} else {
    $script_dir
}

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
        $xampp_dir = Split-Path -Parent $xampp_setup
        if (-not [string]::IsNullOrWhiteSpace($prev_root)) {
            $old_driveless = ($prev_root -replace '^[A-Za-z]:', '')
            $new_driveless = ($suite_root -replace '^[A-Za-z]:', '')
            foreach ($cfg_rel in @("php\php.ini", "apache\conf\httpd.conf", "apache\conf\extra\httpd-xampp.conf", "mysql\bin\my.ini")) {
                $cfg_p = Join-Path $xampp_dir $cfg_rel
                if (Test-Path -LiteralPath $cfg_p) {
                    $raw_c = [System.IO.File]::ReadAllText($cfg_p)
                    $new_c = $raw_c.Replace($old_driveless, $new_driveless).Replace($old_driveless.Replace('\', '/'), $new_driveless.Replace('\', '/'))
                    if ($new_c -ne $raw_c) {
                        [System.IO.File]::WriteAllText($cfg_p, $new_c)
                    }
                }
            }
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

        $mcp_py = Join-Path $suite_root "bin\mcp.py"
        if (-not (Test-Path -LiteralPath $mcp_py)) { $mcp_py = Join-Path $cline_dir "mcp.py" }
        $py_cmd = $py_exe
        if (-not (Test-Path -LiteralPath $py_cmd)) { $py_cmd = Join-Path $sw_root "Python\python.exe" }
        if (-not (Test-Path -LiteralPath $py_cmd)) { $py_cmd = Join-Path $suite_root "Python\python.exe" }
        if ((Test-Path -LiteralPath $mcp_py) -and (Test-Path -LiteralPath $py_cmd)) {
            $doc.mcpServers | Add-Member -NotePropertyName "web-search" -NotePropertyValue ([PSCustomObject]@{
                command     = $py_cmd
                args        = @($mcp_py, "--mode", "web")
                disabled    = $false
                autoApprove = @("web_search", "fetch_url")
            }) -Force
            $doc.mcpServers | Add-Member -NotePropertyName "docs-hub" -NotePropertyValue ([PSCustomObject]@{
                command     = $py_cmd
                args        = @($mcp_py, "--mode", "docs")
                env         = [PSCustomObject]@{ AI_PRIMER_APP_ROOT = $suite_root }
                disabled    = $false
                autoApprove = @("docs_ms_learn", "docs_ietf_rfc", "docs_apple", "docs_context7", "docs_tldr", "docs_cve_intel", "docs_wordpress", "docs_python", "docs_php", "docs_linux_wiki", "docs_mdn")
            }) -Force
            $doc.mcpServers | Add-Member -NotePropertyName "remote-ops" -NotePropertyValue ([PSCustomObject]@{
                command     = $py_cmd
                args        = @("-u", $mcp_py, "--mode", "remote")
                env         = [PSCustomObject]@{ AI_PRIMER_APP_ROOT = $suite_root }
                disabled    = $false
                autoApprove = @("remote_list_workspaces", "remote_test_connection")
            }) -Force
            $doc.mcpServers | Add-Member -NotePropertyName "open-interpreter" -NotePropertyValue ([PSCustomObject]@{
                command     = $py_cmd
                args        = @("-u", $mcp_py, "--mode", "oi")
                env         = [PSCustomObject]@{ AI_PRIMER_APP_ROOT = $suite_root }
                disabled    = $false
                autoApprove = @("oi_list_instances", "oi_probe_instance")
            }) -Force
            $doc.mcpServers | Add-Member -NotePropertyName "self-repair" -NotePropertyValue ([PSCustomObject]@{
                command     = $py_cmd
                args        = @("-u", $mcp_py, "--mode", "self-repair")
                env         = [PSCustomObject]@{ AI_PRIMER_APP_ROOT = $suite_root }
                disabled    = $false
                autoApprove = @("self_repair_list_issues", "self_repair_inspect_issue", "self_repair_diagnose_environment")
            }) -Force
        }

        [System.IO.File]::WriteAllText($mcp_path, ($doc | ConvertTo-Json -Depth 10), $utf8_nobom)
    } catch {
        Write-Host "  [WARN] Portable MCP relocation skipped: $_" -ForegroundColor Yellow
    }

    # Refresh localhost target OS and relocate stored paths in Data\hub.db + Data\state.json
    $db_file = Join-Path $suite_root "Data\hub.db"
    $py_rel  = $py_exe

    if ((Test-Path -LiteralPath $db_file) -and (Test-Path -LiteralPath $py_rel)) {
        $tmp_rel = Join-Path $env:TEMP ("reloc_db_" + [guid]::NewGuid().ToString("N").Substring(0, 8) + ".py")
        $old_roots = @($prev_root, "C:\Development\AI\AI Primer Agent", "C:\Development\IDE_Tools") | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Select-Object -Unique
        $old_lines = ($old_roots | ForEach-Object { "    r'$_'," }) -join "`n"
        $bin_dir_rel = Join-Path $suite_root "bin"
        $py_code = @"
import os, platform, re, sqlite3, sys
from pathlib import Path

sys.path.insert(0, r'$bin_dir_rel')
import storage as v3

v = sys.getwindowsversion() if sys.platform == 'win32' else None
lbl = 'Windows 11' if (v and v.major >= 10 and v.build >= 22000) else ('Windows 10' if (v and v.major >= 10) else platform.system())
olds = [
$old_lines
]
con = sqlite3.connect(r'$db_file')
con.execute('UPDATE workspaces SET os_type=? WHERE short_name=? AND target_type=?', (lbl, 'localhost', 'computer'))
v3.relocate_db_paths(con, olds, r'$suite_root')
con.commit()
con.close()

for st in (
    Path(r'$suite_root') / 'Data' / 'state.json',
    Path(os.environ.get('LOCALAPPDATA') or str(Path.home())) / 'DevHub' / 'state.json',
):
    if not st.is_file():
        continue
    raw = st.read_text(encoding='utf-8', errors='ignore')
    out = raw
    dst = r'$suite_root'
    for o in olds:
        if o.lower() != dst.lower():
            out = re.sub(re.escape(o), lambda _m, d=dst: d, out, flags=re.I)
            out = re.sub(re.escape(o.replace('\\', '\\\\')), lambda _m, d=dst.replace('\\', '\\\\'): d, out, flags=re.I)
    if out != raw:
        st.write_text(out, encoding='utf-8')
"@
        try {
            [System.IO.File]::WriteAllText($tmp_rel, $py_code, $utf8_nobom)
            & $py_rel $tmp_rel | Out-Null
        } catch {
            Write-Host "  [WARN] Database path relocation skipped: $_" -ForegroundColor Yellow
        } finally {
            Remove-Item -LiteralPath $tmp_rel -Force -ErrorAction SilentlyContinue
        }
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

$app_agent = Join-Path $suite_root "AI_Primer_Agent.exe"

if (Test-Path -LiteralPath $app_agent) {
    $old_lnk = Join-Path $suite_root "AI Primer Agent.lnk"

    if (Test-Path -LiteralPath $old_lnk) {
        Remove-Item -LiteralPath $old_lnk -Force -ErrorAction SilentlyContinue
    }

    $suite_lnk = Join-Path $suite_root "AI_Primer_Agent.lnk"

    try {
        $wsh = New-Object -ComObject WScript.Shell
        $sc = $wsh.CreateShortcut($suite_lnk)
        $sc.TargetPath = $app_agent
        $sc.WorkingDirectory = ""
        $sc.IconLocation = "$app_agent,0"
        $sc.Description = "Launch AI Primer Agent in the folder where this shortcut is stored (copy to any project folder)."
        $sc.Save()
    } catch {
        Write-Host "  [WARN] Shortcut refresh skipped: $_" -ForegroundColor Yellow
    }
}

if (-not $NoLaunch) {
    if (Test-Path -LiteralPath $app_agent) {
        Start-Process -FilePath $app_agent -WorkingDirectory $suite_root
    }
}