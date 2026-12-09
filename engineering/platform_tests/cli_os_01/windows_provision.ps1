# Windows provisioning primitives for fresh hosted VM only.
# Dot-source from the future Windows pilot bootstrap; no side effects on import.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:ConfigRoot = 'C:\ProgramData\MTA'
$script:StandRoot = 'C:\MTA-CLI-OS-01'
$script:TargetSha = '4664f8512d853e970362dfa155462648889009b2'
$script:Actors = [ordered]@{
    mtaoseng = 'ENGINEER'
    mtaosdev = 'DEVELOPER'
    mtaosop = 'OPERATOR'
    mtaosoff = 'ENGINEER'
    mtaosnone = $null
}
$script:Credentials = @{}
$script:ActorSids = @{}
$script:AdminSid = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
$script:SystemSid = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-18')
$script:UsersSid = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-32-545')

function Assert-FreshStand([string]$Target) {
    if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
        $Target -ne $script:TargetSha -or $env:OS -ne 'Windows_NT') {
        throw 'Only the pinned disposable Windows hosted stand is permitted'
    }
    $principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Elevated provisioning token required'
    }
    foreach ($path in @($script:ConfigRoot, $script:StandRoot)) {
        if (Test-Path -LiteralPath $path) { throw "Preexisting installation: $path" }
    }
    foreach ($name in $script:Actors.Keys) {
        if (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) { throw 'Preexisting test account' }
    }
    $drive = [IO.DriveInfo]::new('C:\')
    if ($drive.DriveType -ne 'Fixed' -or $drive.DriveFormat -ne 'NTFS') { throw 'NTFS fixed drive required' }
}

function Set-FixtureAcl([string]$Path, [bool]$Directory, [string[]]$Readers, [string[]]$Writers) {
    # Never call this on C:\ or ProgramData itself.
    $full = [IO.Path]::GetFullPath($Path)
    if ($full -ne $script:ConfigRoot -and $full -ne $script:StandRoot -and
        -not $full.StartsWith($script:ConfigRoot + '\', [StringComparison]::OrdinalIgnoreCase) -and
        -not $full.StartsWith($script:StandRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'ACL target outside fixture'
    }
    if ($Directory) {
        $acl = [Security.AccessControl.DirectorySecurity]::new()
        $inherit = [Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit'
    } else {
        $acl = [Security.AccessControl.FileSecurity]::new()
        $inherit = [Security.AccessControl.InheritanceFlags]::None
    }
    $acl.SetAccessRuleProtection($true, $false)
    $acl.SetOwner($script:AdminSid)
    foreach ($sid in @($script:AdminSid, $script:SystemSid)) {
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
            $sid, 'FullControl', $inherit, 'None', 'Allow'))
    }
    foreach ($name in $Readers) {
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
            $script:ActorSids[$name], 'ReadAndExecute', $inherit, 'None', 'Allow'))
    }
    foreach ($name in $Writers) {
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
            $script:ActorSids[$name], 'Modify', $inherit, 'None', 'Allow'))
    }
    Set-Acl -LiteralPath $Path -AclObject $acl
}

function New-StandActors {
    foreach ($name in $script:Actors.Keys) {
        # Ephemeral random password, never emit or persist it in evidence.
        $bytes = [byte[]]::new(32)
        [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
        $password = ConvertTo-SecureString (([Convert]::ToBase64String($bytes)) + 'aA9!') -AsPlainText -Force
        [Array]::Clear($bytes, 0, $bytes.Length)
        $user = New-LocalUser -Name $name -Password $password -AccountNeverExpires -PasswordNeverExpires
        Add-LocalGroupMember -SID $script:UsersSid -Member $user
        $script:ActorSids[$name] = $user.SID
        $script:Credentials[$name] = [PSCredential]::new("$env:COMPUTERNAME\$name", $password)
    }
}

function Write-Registry([bool]$DisableEngineer = $false) {
    $rows = @(
        foreach ($name in $script:Actors.Keys) {
            if ($null -eq $script:Actors[$name]) { continue }
            @{
                operator_id = $name; display_name = $name
                enabled = ($name -ne 'mtaosoff' -and -not ($DisableEngineer -and $name -eq 'mtaoseng'))
                role = $script:Actors[$name]
                os_identities = @(@{platform='windows'; sid=$script:ActorSids[$name].Value})
                allowed_environments = @('DEV','TEST')
            }
        }
    )
    Write-ProtectedJson 'mta_authorization.json' @{schema_version=1; users=$rows}
}

function Write-ProtectedJson([string]$Name, $Value) {
    if ($Name -notin @('mta_authorization.json','mta_environments.json')) { throw 'Invalid config name' }
    $path = Join-Path $script:ConfigRoot $Name
    $temp = "$path.new"
    if (Test-Path -LiteralPath $temp) { throw 'Temporary config already exists' }
    [IO.File]::WriteAllText($temp, ($Value | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
    Set-FixtureAcl $temp $false @($script:Actors.Keys) @()
    [IO.File]::Move($temp, $path, $true)
}

function Get-AclEvidence([string]$Path) {
    $acl = Get-Acl -LiteralPath $Path
    [ordered]@{
        path=$Path
        owner=$acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
        sddl=$acl.Sddl
        attributes=(Get-Item -LiteralPath $Path -Force).Attributes.ToString()
    }
}
