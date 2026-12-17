<#
.SYNOPSIS
    Verify Remote Desktop Protocol (RDP) reachability and optionally launch mstsc.exe.
.DESCRIPTION
    ASCII-safe PowerShell 5.1 IT Services helper for Windows remote desktop checks.
    Tests TCP connectivity on the configured RDP port (default 3389), reports actionable
    diagnostic hints if unreachable (TermService, NLA, firewall), and launches mstsc.exe
    unless -TestOnly is specified.
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$ComputerName,

    [int]$Port = 3389,

    [switch]$TestOnly
)

$ErrorActionPreference = 'Stop'

$target_host = $ComputerName.Trim()

if (-not $target_host) {
    throw "ComputerName must not be empty."
}

$tcp_ok = $false
$tcp_err = ""

try {
    $client = New-Object System.Net.Sockets.TcpClient
    $async_res = $client.BeginConnect($target_host, $Port, $null, $null)
    $wait_ok = $async_res.AsyncWaitHandle.WaitOne(3000, $false)

    if ($wait_ok -and $client.Connected) {
        $client.EndConnect($async_res)
        $tcp_ok = $true
    } else {
        $tcp_err = "TCP timeout after 3s on ${target_host}:${Port}"
    }

    $client.Close()
} catch {
    $tcp_err = $_.Exception.Message
}

if (-not $tcp_ok) {
    Write-Host "[FAIL] RDP port ${Port} is NOT reachable on ${target_host}: $tcp_err" -ForegroundColor Red
    Write-Host "[HINT] Verify on target (via WinRM/local PowerShell):" -ForegroundColor Yellow
    Write-Host "  1) Get-Service TermService, UmRdpService"
    Write-Host "  2) Get-ItemProperty 'HKLM:\System\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections"
    Write-Host "  3) Get-NetFirewallRule -DisplayGroup 'Remote Desktop' | Select-Object Name, Enabled, Profile"
    exit 1
}

Write-Host "[PASS] RDP port ${Port} is reachable on ${target_host}." -ForegroundColor Green

if ($TestOnly) {
    exit 0
}

$mstsc_exe = Join-Path $env:SystemRoot 'System32\mstsc.exe'

if (-not (Test-Path -LiteralPath $mstsc_exe)) {
    throw "mstsc.exe was not found at $mstsc_exe"
}

$arg_str = "/v:${target_host}:${Port}"
Start-Process -FilePath $mstsc_exe -ArgumentList $arg_str
Write-Host "[OK] Launched Remote Desktop (mstsc.exe $arg_str)." -ForegroundColor Cyan
