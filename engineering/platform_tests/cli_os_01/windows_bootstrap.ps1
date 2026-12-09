param(
    [Parameter(Mandatory)][string]$BasePython,
    [Parameter(Mandatory)][string]$Wheel,
    [Parameter(Mandatory)][string]$Report,
    [Parameter(Mandatory)][string]$RunnerSha,
    [Parameter(Mandatory)][string]$TargetSha
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_provision.ps1')
. (Join-Path $PSScriptRoot 'windows_launch.ps1')

function Invoke-Checked([string]$Exe,[string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Child command failed: $LASTEXITCODE" }
}

Assert-FreshStand $TargetSha
if ($RunnerSha -cnotmatch '^[0-9a-f]{40}$') { throw 'Invalid runner SHA' }
if (Test-Path -LiteralPath $Report) { throw 'Report already exists' }
$version = & $BasePython -I -c 'import sys; print(sys.version.split()[0])'
if ($LASTEXITCODE -ne 0 -or $version -ne '3.14.10') { throw 'Pinned Python required' }
$source = & $BasePython -I -c 'import sys; print(sys.base_prefix)'
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $source -PathType Container)) {
    throw 'Base runtime unavailable'
}
$reportData = [ordered]@{
    version=1; kind='WINDOWS_BOOTSTRAP_PILOT'; status='ERROR'
    runner_commit=$RunnerSha; target_commit=$TargetSha
    run_id=$env:GITHUB_RUN_ID; run_attempt=$env:GITHUB_RUN_ATTEMPT
    python=$version; os=[Environment]::OSVersion.VersionString
    wheel_sha256=(Get-FileHash -LiteralPath $Wheel -Algorithm SHA256).Hash.ToLowerInvariant()
    actors=[ordered]@{}; acl=@(); cases=@(); phase='provisioning'
}
try {
    # Never modify shared ancestor ACLs. Capture the actual stock descriptors.
    $reportData.acl += Get-AclEvidence 'C:\'
    $reportData.acl += Get-AclEvidence 'C:\ProgramData'
    New-StandActors
    $all = @($script:Actors.Keys)
    $engineers = @('mtaoseng','mtaosdev')
    New-Item -ItemType Directory -Path $script:StandRoot,$script:ConfigRoot | Out-Null
    Set-FixtureAcl $script:StandRoot $true $all @()
    Set-FixtureAcl $script:ConfigRoot $true $all @()
    $runtime = Join-Path $script:StandRoot 'python'
    New-Item -ItemType Directory -Path $runtime | Out-Null
    # Copy file data, not source ACL or owner.
    & robocopy $source $runtime /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /XJ /NFL /NDL /NJH /NJS
    if ($LASTEXITCODE -ge 8) { throw 'Base runtime copy failed' }
    $python = Join-Path $runtime 'python.exe'
    $prefix = & $python -I -c 'import sys,encodings,sqlite3; print(sys.base_prefix)'
    if ($LASTEXITCODE -ne 0 -or [IO.Path]::GetFullPath($prefix) -ne $runtime) {
        throw 'Relocated base runtime probe failed'
    }
    $venv = Join-Path $script:StandRoot 'venv'
    Invoke-Checked $python @('-I','-m','venv','--copies',$venv)
    $installed = Join-Path $venv 'Scripts\python.exe'
    Invoke-Checked $installed @('-I','-m','pip','install','--no-index','--no-deps','--disable-pip-version-check',$Wheel)
    $scripts = Join-Path $script:StandRoot 'scripts'
    $data = Join-Path $script:StandRoot 'data'
    New-Item -ItemType Directory -Path $scripts,$data | Out-Null
    foreach ($name in @('windows_token_probe.py','windows_console_entry.py','windows_fixtures.py')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $scripts
    }
    Set-FixtureAcl $data $true @() $engineers
    Invoke-Checked $installed @('-I',(Join-Path $scripts 'windows_fixtures.py'),'seed')
    # Explicitly set DB and sidecar owner and ACL; backups remain fixture data.
    foreach ($name in @('test.db','dev.db','test.db.maintenance.lock','dev.db.maintenance.lock')) {
        Set-FixtureAcl (Join-Path $data $name) $false @() $engineers
    }
    Write-Registry
    Write-ProtectedJson 'mta_environments.json' @{
        schema_version=1; environments=@{
            TEST=@{database_path=(Join-Path $data 'test.db')}
            DEV=@{database_path=(Join-Path $data 'dev.db')}
        }
    }
    foreach ($path in @($script:ConfigRoot,(Join-Path $script:ConfigRoot 'mta_authorization.json'),
        (Join-Path $script:ConfigRoot 'mta_environments.json'),$script:StandRoot,$data)) {
        $reportData.acl += Get-AclEvidence $path
    }
    $reportData.phase='identity'
    foreach ($actor in $all) {
        $reportData.actors[$actor] = Assert-ActorToken $actor
    }
    $reportData.phase='preview_smoke'
    $argsPreview = @('preview','--environment','TEST','--format','json','--device-id','MTA-001','--product-id','COLA')
    $fixture = Join-Path $scripts 'windows_fixtures.py'
    $before = & $installed -I $fixture snapshot
    if ($LASTEXITCODE -ne 0) { throw 'Before snapshot failed' }
    foreach ($actor in $all) {
        $run = Invoke-ActorCli $actor $argsPreview
        $expected = if ($actor -in $engineers) { 'preview' } else { 'access_denied' }
        $code = if ($actor -in $engineers) { 0 } else { 3 }
        $row = [ordered]@{actor=$actor; expected=$expected; expected_exit=$code; result=$run; status='FAILED'}
        try {
            $actual = $run.stdout | ConvertFrom-Json
            if ($actual.status -eq $expected -and $run.exit_code -eq $code) {
                if ($expected -ne 'preview' -or ($actual.quantity -eq 7 -and $actual.revision -eq 0)) {
                    $row.status='PASSED'
                }
            }
        } catch { $row.issue='Invalid CLI output' }
        $reportData.cases += $row
    }
    $after = & $installed -I $fixture snapshot
    if ($LASTEXITCODE -ne 0) { throw 'After snapshot failed' }
    $reportData.before = $before | ConvertFrom-Json -AsHashtable
    $reportData.after = $after | ConvertFrom-Json -AsHashtable
    $reportData.unchanged = ($before -ceq $after)
    $failed = @($reportData.cases | Where-Object {$_.status -ne 'PASSED'})
    $reportData.status = if ($failed.Count -eq 0 -and $reportData.unchanged -and $reportData.cases.Count -eq 5) {'PASSED'} else {'FAILED'}
    $reportData.phase='completed'
} catch {
    $reportData.issue=$_.Exception.Message
    $reportData.status='ERROR'
} finally {
    # No secret/PSCredential objects serialized.
    [IO.File]::WriteAllText($Report, ($reportData | ConvertTo-Json -Depth 40), [Text.UTF8Encoding]::new($false))
    foreach ($cred in $script:Credentials.Values) { $cred.Password.Dispose() }
    $script:Credentials.Clear()
}
if ($reportData.status -ne 'PASSED') { exit 1 }
