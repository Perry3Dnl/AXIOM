# Real Windows smoke/persistence check. Requires the two locally built probe PEs.
# This script has not been executed by GPT on Windows.
param(
  [Parameter(Mandatory=$true)][string]$ContractExe,
  [Parameter(Mandatory=$true)][string]$RestartExe
)
$ErrorActionPreference = 'Stop'
$ContractExe = (Resolve-Path -LiteralPath $ContractExe).Path
$RestartExe = (Resolve-Path -LiteralPath $RestartExe).Path
$root = Join-Path ([System.IO.Path]::GetTempPath()) ('axiom-storage-' + [Guid]::NewGuid().ToString('N'))
try {
  [void][System.IO.Directory]::CreateDirectory($root)
  # The launcher accepts a trusted pre-provisioned root; set a private ACL here.
  $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
  $acl = New-Object System.Security.AccessControl.DirectorySecurity
  $acl.SetOwner($user)
  $acl.SetAccessRuleProtection($true, $false)
  $rule = [System.Security.AccessControl.FileSystemAccessRule]::new($user,
    [System.Security.AccessControl.FileSystemRights]::FullControl,
    ([System.Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [System.Security.AccessControl.InheritanceFlags]::ObjectInherit),
    [System.Security.AccessControl.PropagationFlags]::None,
    [System.Security.AccessControl.AccessControlType]::Allow)
  $acl.AddAccessRule($rule)
  Set-Acl -LiteralPath $root -AclObject $acl
  $process = Start-Process -FilePath $ContractExe -ArgumentList ('"' + $root + '"') -Wait -PassThru
  if ($process.ExitCode -ne 0) { throw "AXIOM storage fixture failed: $($process.ExitCode)" }
  $bytes = [System.IO.File]::ReadAllBytes((Join-Path $root '42.axw'))
  if ($bytes.Length -ne 32) { throw 'Incorrect byte length' }
  $expected = @([long]::MinValue, [long]0, [long]0, [long]::MaxValue)
  for ($i=0; $i -lt 4; $i++) {
    if ([BitConverter]::ToInt64($bytes, $i*8) -ne $expected[$i]) { throw "Incorrect word $i" }
  }
  $process = Start-Process -FilePath $RestartExe -ArgumentList ('"' + $root + '"') -Wait -PassThru
  if ($process.ExitCode -ne 0) { throw "AXIOM restart fixture failed: $($process.ExitCode)" }
  Write-Output 'PASS Windows common fixture, independent bytes and restart persistence'
  Write-Output 'Reparse points, ACL denial, partial I/O, NTFS races and UI integration require separate target validation.'
} finally {
  if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
}
