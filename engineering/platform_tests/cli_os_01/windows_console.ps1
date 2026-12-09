# Load after windows_provision.ps1 and windows_launch.ps1.
# ConPTY has a combined output stream: preserve raw transcript; do not claim
# independent stdout/stderr for this interactive scenario.
function Invoke-RevokeInteractive([string[]]$Arguments) {
    Add-Type -Path (Join-Path $PSScriptRoot 'windows_console.cs')
    $python = Join-Path $script:StandRoot 'venv\Scripts\python.exe'
    $entry = Join-Path $script:StandRoot 'scripts\windows_console_entry.py'
    $argv = @('-I', '-u', $entry, 'stock-correction') + $Arguments
    $session = $null
    $revoked = $false
    try {
        $session = [MtaPlatformTests.ConsoleSession]::new(
            'mtaoseng', $env:COMPUTERNAME, $script:Credentials['mtaoseng'].Password,
            $python, [string[]]$argv, $script:StandRoot, $env:SystemRoot)
        $session.WaitForText('Confirm correction [y/N]:', 20000)
        $raw = $session.Transcript
        # The token line is emitted before CLI, with no identity substitution.
        $clean = [regex]::Replace($raw, '\x1B\[[0-?]*[ -/]*[@-~]', '')
        $match = [regex]::Match($clean, 'MTA_TOKEN (\{[^\r\n]*\})')
        if (-not $match.Success) { throw 'Console token evidence missing' }
        $token = $match.Groups[1].Value | ConvertFrom-Json
        if ($token.sid -ne $script:ActorSids['mtaoseng'].Value -or
            $token.identity_provider_sid -ne $token.sid -or -not $token.stdin_tty -or
            $token.elevated -or $token.admin_group_present -or $token.integrity_rid -ne 8192) {
            throw 'Unexpected console token'
        }
        Write-Registry $true
        $revoked = $true
        $session.Send("y"+[char]13)
        $code = $session.Finish(20000)
        $raw = $session.Transcript
        $clean = [regex]::Replace($raw, '\x1B\[[0-?]*[ -/]*[@-~]', '')
        $matches = [regex]::Matches($clean, '\{"status":\s*"access_denied"[^\r\n]*\}')
        if ($matches.Count -ne 1) { throw 'Expected unique CLI denial JSON missing' }
        $result = $matches[0].Value | ConvertFrom-Json
        if ($code -ne 3 -or $result.status -ne 'access_denied') { throw 'Unexpected OS-09 outcome' }
        return [ordered]@{
            exit_code=$code; result=$result; token=$token; transcript=$raw
            revoke_before_confirmation=$true
        }
    } finally {
        if ($null -ne $session) { $session.Dispose() }
        if ($revoked) { Write-Registry $false }
    }
}
