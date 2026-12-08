#Requires -Version 5.1
# Isolated process tests. Every UAC, driver query and process launch is mocked.
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$source=Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'drivers.ps1')
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseInput($source,[ref]$tokens,[ref]$errors)
if($errors.Count){throw 'Driver script parse error'}
$topTry=$ast.EndBlock.Statements | Where-Object {$_ -is [Management.Automation.Language.TryStatementAst]} | Select-Object -First 1
if(!$topTry){throw 'No installation entry point found'}
$scratch=Join-Path $root ('vendor\driver-mock-'+[guid]::NewGuid().ToString('N'))
foreach($scenario in @('success','failed-second','cancelled','already-ready','selected-only')){
 $fixture=Join-Path $scratch $scenario
 [void][IO.Directory]::CreateDirectory((Join-Path $fixture 'scripts'))
 [void][IO.Directory]::CreateDirectory((Join-Path $fixture 'drivers\libwdi-helper'))
 Copy-Item -LiteralPath (Join-Path $root 'drivers\libwdi-helper\wdi-simple.exe') -Destination (Join-Path $fixture 'drivers\libwdi-helper\wdi-simple.exe')
 Copy-Item -LiteralPath (Join-Path $root 'drivers\libwdi-helper\manifest.json') -Destination (Join-Path $fixture 'drivers\libwdi-helper\manifest.json')
 Copy-Item -LiteralPath (Join-Path $root 'drivers\connect-winusb.inf.in') -Destination (Join-Path $fixture 'drivers\connect-winusb.inf.in')
 $mocks=@'
$script:Scenario='@SCENARIO@'
$script:Calls=0
$script:MockState=[ordered]@{}
$modes=[ordered]@{'0E8D:2000'='Preloader';'0E8D:0003'='BROM';'0E8D:201C'='Fastboot';'18D1:4EE0'='Fastbootd'}
foreach($key in $modes.Keys){$script:MockState[$key]=[pscustomobject]@{name=$modes[$key];ok=($script:Scenario -eq 'already-ready');present=$false;count=0}}
function Read-State {return [pscustomobject]$script:MockState}
function Test-Admin {return $true}
function Start-Process {
 param($FilePath,$Verb,$WindowStyle,$ArgumentList,[switch]$Wait,[switch]$PassThru,$RedirectStandardOutput,$RedirectStandardError)
 if($Verb -eq 'RunAs'){throw 'Mock UAC cancellation'}
 if($FilePath -notlike '*wdi-simple.exe'){throw 'Unexpected process launch'}
 $script:Calls++
 [IO.File]::WriteAllText((Join-Path $root 'calls.txt'),[string]$script:Calls)
 if($script:Scenario -eq 'failed-second' -and $script:Calls -eq 2){return [pscustomobject]@{ExitCode=17}}
 if($ArgumentList -notmatch '--name NpayConnect(Preloader|BROM|Fastbootd|Fastboot) '){throw 'Unexpected helper arguments'}
 $modeName=$Matches[1]
 foreach($key in $script:MockState.Keys){if($script:MockState[$key].name -eq $modeName){$script:MockState[$key].ok=$true}}
 return [pscustomobject]@{ExitCode=0}
}
'@
 $mocks=$mocks.Replace('@SCENARIO@',$scenario)
 $testScript=$source.Insert($topTry.Extent.StartOffset,$mocks+"`n")
 $path=Join-Path $fixture 'scripts\drivers.ps1'
 [IO.File]::WriteAllText($path,$testScript,[Text.UTF8Encoding]::new($false))
 $arguments=@('-NoProfile','-ExecutionPolicy','Bypass','-File',$path)
 if($scenario -ne 'cancelled'){$arguments+='-Elevated'}
 if($scenario -eq 'selected-only'){$arguments+=@('-ModeList','0E8D:201C')}
 & powershell.exe @arguments
 $code=$LASTEXITCODE
 $calls=if(Test-Path -LiteralPath (Join-Path $fixture 'calls.txt')){[int](Get-Content (Join-Path $fixture 'calls.txt'))}else{0}
 if($scenario -eq 'success' -and ($code -ne 0 -or $calls -ne 4)){throw 'Four-mode installation mock failed'}
 if($scenario -eq 'failed-second' -and ($code -eq 0 -or $calls -ne 2)){throw 'Failure must stop subsequent modes'}
 if($scenario -eq 'cancelled' -and ($code -eq 0 -or $calls -ne 0)){throw 'Cancelled approval must not install'}
 if($scenario -eq 'selected-only' -and ($code -ne 0 -or $calls -ne 1 -or !(Test-Path -Path (Join-Path $fixture 'logs\driver-install-*\connect-fastboot.inf')))){throw '201C-only installation mock failed'}
 if($scenario -eq 'already-ready' -and ($code -ne 0 -or $calls -ne 0)){throw 'Ready drivers must be reused'}
}
Write-Host 'Driver approval/install mocks passed (four modes, failure, cancellation, reuse).'
