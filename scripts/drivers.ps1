#Requires -Version 5.1
[CmdletBinding()]
param([switch]$PrepareOnly,[switch]$CheckOnly,[switch]$Elevated,[string]$RequestId,[string]$DeviceSerial='',
 [ValidatePattern('^(?:0E8D:(?:2000|0003|201C)|18D1:4EE0)(?:,(?:0E8D:(?:2000|0003|201C)|18D1:4EE0))*$')]
 [string]$ModeList='0E8D:2000,0E8D:0003,0E8D:201C,18D1:4EE0')
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$root=Split-Path -Parent $PSScriptRoot
$package=Join-Path $root 'drivers\libwdi-helper'
$exe=Join-Path $package 'wdi-simple.exe'
$python=Join-Path $root '.venv\Scripts\python.exe'
$pythonArgs=@()
if(!(Test-Path -LiteralPath $python)){$python='py.exe';$pythonArgs=@('-3')}
$requested=$ModeList.Split(',') | Select-Object -Unique
function Read-State {
 $json=& $python @pythonArgs -X utf8 (Join-Path $root 'driver_status.py')
 if($LASTEXITCODE -ne 0){throw 'Driver state could not be checked.'}
 return ($json | ConvertFrom-Json)
}
function All-Ready($State){
 foreach($mode in $requested){if(!$State.$mode.ok){return $false}}
 return $true
}
function Test-Admin {
 $identity=[Security.Principal.WindowsIdentity]::GetCurrent()
 return ([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}
function Validate-Targets($State){
 if(@($State.PSObject.Properties | Where-Object {$_.Value.count -gt 1}).Count){throw 'Connect only one terminal before installing drivers.'}
 if($State.'18D1:4EE0'.present){
  $devices=@(Get-PnpDevice -PresentOnly | Where-Object InstanceId -Match '^USB\\VID_18D1&PID_4EE0\\')
  if(!$DeviceSerial -or @($devices | Where-Object {$_.InstanceId.Split('\')[-1] -ne $DeviceSerial}).Count){throw 'A Fastbootd device is connected. Select its serial before installing drivers.'}
 }
}
try {
 if($DeviceSerial -and $DeviceSerial -notmatch '^[A-Za-z0-9_.:-]{1,128}$'){throw 'Invalid device serial'}
 $arch=$env:PROCESSOR_ARCHITEW6432;if(!$arch){$arch=$env:PROCESSOR_ARCHITECTURE}
 if($arch -ne 'AMD64' -or [Environment]::OSVersion.Version.Major -lt 10){throw 'This driver package requires 64-bit Windows 10 or 11.'}
 $manifest=Get-Content -Raw -LiteralPath (Join-Path $package 'manifest.json') | ConvertFrom-Json
 $expected='B5470EF391C6340999F0F627E907476C336D705F586385487629626277EA932F'
 if($manifest.sha256 -ne $expected -or (Get-FileHash -LiteralPath $exe).Hash -ne $expected){throw 'Driver helper checksum mismatch.'}
 $state=Read-State
 if($CheckOnly){$state|ConvertTo-Json -Depth 5;if(!(All-Ready $state)){exit 2};exit 0}
 if(All-Ready $state){Write-Host 'DRIVER_READY';exit 0}
 Validate-Targets $state
 if(!$RequestId){$RequestId=[guid]::NewGuid().ToString('N')}
 if($RequestId -notmatch '^[a-f0-9]{32}$'){throw 'Invalid installation request'}
 $job=Join-Path $root ('logs\driver-install-'+$RequestId)
 [void][IO.Directory]::CreateDirectory($job)
 $resultFile=Join-Path $job 'result.json'
 if($PrepareOnly){Write-Host 'Driver helper verified. No driver installation performed.';exit 0}
 if(!$Elevated){
  $script=$PSCommandPath.Replace("'","''")
  $command="& '$script' -Elevated -RequestId '$RequestId' -DeviceSerial '$DeviceSerial' -ModeList '$ModeList'; exit `$LASTEXITCODE"
  $encoded=[Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
  Write-Host 'DRIVER_APPROVAL'
  try {$p=Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-EncodedCommand',$encoded) -PassThru}
  catch {throw 'Administrator approval was cancelled or could not be opened. No further installation was started.'}
  $lastMode=''
  while(!$p.HasExited){
   $progressFile=Join-Path $job 'progress.json'
   if(Test-Path -LiteralPath $progressFile){
    try {$progress=Get-Content -Raw -LiteralPath $progressFile|ConvertFrom-Json;if($progress.mode -and $progress.mode -ne $lastMode){$lastMode=$progress.mode;Write-Host "DRIVER_INSTALL $lastMode"}} catch {}
   }
   Start-Sleep -Milliseconds 300
  }
  $p.WaitForExit()
  if(Test-Path -LiteralPath $resultFile){$result=Get-Content -Raw -LiteralPath $resultFile|ConvertFrom-Json;Write-Host $result.message}
  if($p.ExitCode -ne 0){throw "Driver installation did not complete. See $job"}
  if(!(All-Ready (Read-State))){throw 'Driver verification failed after installation.'}
  Write-Host 'DRIVER_READY';exit 0
 }
 if(!(Test-Admin)){throw 'Administrator approval is required.'}
 $lock=[IO.File]::Open((Join-Path $root 'logs\driver-install.lock'),'OpenOrCreate','ReadWrite','None')
 try {
  foreach($mode in $requested){
   $current=Read-State
   Validate-Targets $current
   $entry=$current.PSObject.Properties[$mode]
   if(!$entry){throw "USB mode $mode could not be checked."}
   if($entry.Value.ok){continue}
   $ids=$entry.Name.Split(':');$name=$entry.Value.name.ToLowerInvariant()
   @{mode=$entry.Value.name}|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $job 'progress.json') -Encoding UTF8
   $dest=Join-Path $job $name;[void][IO.Directory]::CreateDirectory($dest)
   $inf=Join-Path $job ('connect-'+$name+'.inf')
   $guid=if($name -like 'fastboot*'){'{F72FE0D4-CBCB-407D-8814-9ED673D0DD6B}'}else{'{'+[guid]::NewGuid().ToString().ToUpperInvariant()+'}'}
   $text=Get-Content -Raw -LiteralPath (Join-Path $root 'drivers\connect-winusb.inf.in')
   $text=$text.Replace('@NAME@',$name).Replace('@VID@',$ids[0]).Replace('@PID@',$ids[1]).Replace('@GUID@',$guid)
   [IO.File]::WriteAllText($inf,$text,[Text.Encoding]::ASCII)
   $arguments='--type 0 --vid 0x'+$ids[0]+' --pid 0x'+$ids[1]+' --name NpayConnect'+$entry.Value.name+' --manufacturer MediaTek --external "'+$inf+'" --dest "'+$dest+'" --log 0'
   $p=Start-Process -FilePath $exe -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput (Join-Path $dest 'stdout.log') -RedirectStandardError (Join-Path $dest 'stderr.log')
   if($p.ExitCode -ne 0){throw "WinUSB setup failed for $($entry.Name), code $($p.ExitCode)."}
   if(!(Read-State).($entry.Name).ok){throw "WinUSB verification failed for $($entry.Name)."}
  }
  @{ok=$true;message='Requested USB drivers verified.'}|ConvertTo-Json|Set-Content -LiteralPath $resultFile -Encoding UTF8
 } finally {$lock.Dispose()}
} catch {
 $message=$_.Exception.Message
 if($Elevated -and $resultFile){@{ok=$false;message=$message}|ConvertTo-Json|Set-Content -LiteralPath $resultFile -Encoding UTF8}
 Write-Host $message;exit 1
}
