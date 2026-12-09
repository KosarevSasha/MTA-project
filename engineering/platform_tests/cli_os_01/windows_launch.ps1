# Windows standard-user process launch for the disposable CLI test stand.
# Dot-source after windows_provision.ps1 in the same privileged process.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Invoke-ActorPython([string]$Actor, [string[]]$Arguments, [bool]$Spoof = $false) {
    if (-not $script:Credentials.ContainsKey($Actor)) { throw 'Unknown test actor' }
    $python = Join-Path $script:StandRoot 'venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Installed Python missing' }
    $credential = $script:Credentials[$Actor]
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $python
    $start.WorkingDirectory = $script:StandRoot
    $start.UseShellExecute = $false
    $start.UserName = $Actor
    $start.Domain = $env:COMPUTERNAME
    $start.Password = $credential.Password
    $start.LoadUserProfile = $false
    $start.RedirectStandardInput = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.CreateNoWindow = $true
    $start.Environment.Clear()
    $start.Environment['SystemRoot'] = $env:SystemRoot
    $start.Environment['WINDIR'] = $env:WINDIR
    $start.Environment['PATH'] = "$env:SystemRoot\System32"
    $start.Environment['PYTHONUTF8'] = '1'
    $start.Environment['PYTHONDONTWRITEBYTECODE'] = '1'
    $start.StandardOutputEncoding = [Text.UTF8Encoding]::new($false)
    $start.StandardErrorEncoding = [Text.UTF8Encoding]::new($false)
    if ($Spoof) {
        $start.Environment['USERNAME'] = 'mtaoseng'
        $start.Environment['USER'] = 'mtaoseng'
        $start.Environment['USERDOMAIN'] = $env:COMPUTERNAME
    }
    $start.ArgumentList.Add('-I')
    foreach ($arg in $Arguments) { $start.ArgumentList.Add($arg) }
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = $start
    $clock = [Diagnostics.Stopwatch]::StartNew()
    try {
        if (-not $process.Start()) { throw 'Native actor process did not start' }
        $process.StandardInput.Close()
        $outTask = $process.StandardOutput.ReadToEndAsync()
        $errTask = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(30000)) {
            $process.Kill($true)
            if (-not $process.WaitForExit(5000)) { throw 'Actor process cleanup timeout' }
            throw 'Actor process timed out'
        }
        if (-not [Threading.Tasks.Task]::WaitAll(
            [Threading.Tasks.Task[]]@($outTask, $errTask), 5000)) {
            throw 'Actor output drain timeout'
        }
        [ordered]@{
            exit_code = $process.ExitCode
            stdout = $outTask.GetAwaiter().GetResult()
            stderr = $errTask.GetAwaiter().GetResult()
            duration_seconds = $clock.Elapsed.TotalSeconds
        }
    } finally {
        $process.Dispose()
        $start.Password = $null
    }
}

function Assert-ActorToken([string]$Actor) {
    $probe = Join-Path $script:StandRoot 'scripts\windows_token_probe.py'
    $run = Invoke-ActorPython $Actor @($probe)
    if ($run.exit_code -ne 0) { throw "Token probe failed for $Actor : $($run.stderr)" }
    $data = $run.stdout | ConvertFrom-Json
    if ($data.sid -ne $script:ActorSids[$Actor].Value -or
        $data.elevated -or $data.admin_group_present -or
        $data.integrity_rid -gt 8192 -or $data.integrity_rid -lt 4096) {
        throw "Unexpected or privileged token for $Actor"
    }
    if ($data.identity_provider_sid -ne $data.sid) { throw 'CLI identity provider mismatch' }
    return $data
}

function Invoke-ActorCli([string]$Actor, [string[]]$Arguments, [bool]$Spoof = $false) {
    Invoke-ActorPython $Actor (@('-m','mta_project.cli','stock-correction') + $Arguments) $Spoof
}
