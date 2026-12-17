<#
.SYNOPSIS
    Internal SSH_ASKPASS helper for ssh-dpapi.ps1.
    Decrypts the current user's temporary Windows DPAPI session file and prints the
    password to stdout for OpenSSH (never outputs a password for host-key prompts).
#>

$ErrorActionPreference = "Stop"

$prompt_text  = ($args -join " ")
$session_file = $env:SYSADMIN_SSH_SESSION_FILE

if ($prompt_text -match 'continue connecting|fingerprint|\(yes/no') {
    exit 1
}

if ([string]::IsNullOrWhiteSpace($session_file) -or (-not (Test-Path -LiteralPath $session_file))) {
    exit 1
}

try {
    $session_obj = Import-Clixml -Path $session_file

    if ([DateTime]::UtcNow -gt [DateTime]$session_obj.ExpiresUtc) {
        Remove-Item -LiteralPath $session_file -Force -ErrorAction SilentlyContinue
        exit 1
    }

    $password = $session_obj.Credential.GetNetworkCredential().Password

    [Console]::Out.WriteLine($password)
    exit 0
} catch {
    exit 1
}
