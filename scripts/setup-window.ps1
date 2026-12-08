#Requires -Version 5.1
param([switch]$Cli,[switch]$SmokeTest)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$bootstrap=Join-Path $PSScriptRoot 'bootstrap.ps1'
$venv=Join-Path $root '.venv\Scripts\python.exe'
function Open-Workbench {
 $python=Join-Path $root '.venv\Scripts\pythonw.exe'
 $entry=Join-Path $root 'workbench.py'
 Start-Process -FilePath $python -ArgumentList @('-X','utf8',('"'+$entry+'"')) -WorkingDirectory $root
}

if(!$SmokeTest -and !$Cli){
 $available=& powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $bootstrap -FindGuiPython
 if($LASTEXITCODE -eq 0 -and $available){
  if($available -ne $venv){
   & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $bootstrap -PythonOnly
  }
  if($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath (Join-Path $root '.venv\Scripts\pythonw.exe'))){
   Open-Workbench
   exit 0
  }
 }
}

Add-Type -AssemblyName System.Windows.Forms,System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$logs=Join-Path $root 'logs'
$script:pending=$null
$script:runStatus=$null
$script:prepared=$false
$script:reported=$false

$form=[Windows.Forms.Form]::new()
$form.Text='네이버 커넥트 도구 설치'
$form.StartPosition='CenterScreen'
$form.AutoScaleMode='Dpi'
$form.ClientSize=[Drawing.Size]::new(576,376)
$form.FormBorderStyle='FixedDialog'
$form.MaximizeBox=$false
$form.Font=[Drawing.Font]::new('Segoe UI',10)
$heading=[Windows.Forms.Label]::new()
$heading.Text='필수 도구 준비'
$heading.Font=[Drawing.Font]::new('Segoe UI',17,[Drawing.FontStyle]::Bold)
$heading.SetBounds(24,20,528,38)
$form.Controls.Add($heading)

$list=[Windows.Forms.ListView]::new()
$list.View='Details'
$list.FullRowSelect=$true
$list.MultiSelect=$false
$list.HeaderStyle='Nonclickable'
$list.SetBounds(24,76,528,145)
[void]$list.Columns.Add('도구',330)
[void]$list.Columns.Add('상태',170)
foreach($name in @('Python','Python 패키지','ADB · Fastboot','WinUSB 드라이버')){
 $item=$list.Items.Add($name)
 [void]$item.SubItems.Add('대기')
}
$list.Items[3].SubItems[1].Text='기기 작업 시 확인'
$form.Controls.Add($list)

$status=[Windows.Forms.Label]::new()
$status.Text='한 번에 준비를 누르면 필요한 도구를 확인하고 설치합니다.'
$status.SetBounds(24,232,528,51)
$form.Controls.Add($status)
$progress=[Windows.Forms.ProgressBar]::new()
$progress.SetBounds(24,286,528,8)
$form.Controls.Add($progress)
$primary=[Windows.Forms.Button]::new()
$primary.Text='한 번에 준비'
$primary.SetBounds(404,318,148,36)
$form.AcceptButton=$primary
$form.Controls.Add($primary)
$logsButton=[Windows.Forms.Button]::new()
$logsButton.Text='설치 로그'
$logsButton.SetBounds(24,318,104,36)
$logsButton.Enabled=$false
$form.Controls.Add($logsButton)
$logsButton.Add_Click({Start-Process explorer.exe -ArgumentList ('"'+$logs+'"')})

function Set-Stage([string]$Name,[string]$Message) {
 $status.Text=$Message
 $names=@('Python','Python 패키지','Platform-Tools')
 $index=[Array]::IndexOf($names,$Name)
 if($index -lt 0){return}
 for($row=0;$row -lt [Math]::Min($names.Count,$list.Items.Count);$row++){
  $list.Items[$row].SubItems[1].Text=if($row -lt $index){'준비됨'}elseif($row -eq $index){'준비 중'}else{'대기'}
 }
}
$timer=[Windows.Forms.Timer]::new()
$timer.Interval=250
$timer.Add_Tick({
 if(Test-Path -LiteralPath $script:runStatus){
  try {
   $update=Get-Content -LiteralPath $script:runStatus -Raw -Encoding UTF8 | ConvertFrom-Json
   Set-Stage $update.stage $update.detail
   $script:reported=$true
  } catch {
   # Retry on the next refresh if the installer is replacing the status file.
  }
 }
 if(!$script:pending.HasExited){return}
 $timer.Stop()
 $script:pending.WaitForExit()
 $exitCode=$script:pending.ExitCode
 $script:pending.Dispose()
 $script:pending=$null
 $progress.Style='Continuous'
 $primary.Enabled=$true
 if($exitCode -eq 0){
  if(!$Cli){
   try {
    Open-Workbench
    $form.Close()
   } catch {
    $status.Text=$_.Exception.Message
    $primary.Text='다시 시도'
   }
   return
  }
  $script:prepared=$true
  foreach($row in 0..2){$list.Items[$row].SubItems[1].Text='준비됨'}
  $progress.Value=100
  $status.Text='필수 도구가 준비됐습니다.'
  $primary.Text='딸깍툴 열기'
 } else {
  if(!$script:reported){$status.Text='설치를 시작하지 못했습니다. 설치 로그를 확인하세요.'}
  for($row=0;$row -lt [Math]::Min(3,$list.Items.Count);$row++){
   if($list.Items[$row].SubItems[1].Text -eq '준비 중'){$list.Items[$row].SubItems[1].Text='실패'}
  }
  $primary.Text='다시 시도'
 }
})
$primary.Add_Click({
 try {
  if($script:prepared){
   $entry=if($Cli){Join-Path $root 'connect.py'}else{Join-Path $root 'workbench.py'}
   $python=if($Cli){Join-Path $root '.venv\Scripts\python.exe'}else{Join-Path $root '.venv\Scripts\pythonw.exe'}
   $arguments=@('-X','utf8',('"'+$entry+'"'))
   if($Cli){$arguments+='menu'}
   Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory $root -ErrorAction Stop
   $form.Close()
   return
  }
  [void][IO.Directory]::CreateDirectory($logs)
  $runId='tools-'+[Guid]::NewGuid().ToString('N')
  $script:runStatus=Join-Path $logs ($runId+'.json')
  $script:reported=$false
  $errorLog=Join-Path $logs ($runId+'-error.log')
  $outputLog=Join-Path $logs ($runId+'.log')
  $arguments=@('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',('"'+$bootstrap+'"'),
               '-StatusFilePath',('"'+$script:runStatus+'"'))
  if(!$Cli){$arguments+='-PythonOnly'}
  $processOptions=@{FilePath='powershell.exe';ArgumentList=$arguments;WindowStyle='Hidden';
                    WorkingDirectory=$root;RedirectStandardOutput=$outputLog;RedirectStandardError=$errorLog;PassThru=$true}
  $script:pending=Start-Process @processOptions
  $primary.Enabled=$false
  $logsButton.Enabled=$true
  $progress.Value=0
  $progress.Style='Marquee'
  $status.Text='필수 도구를 확인하는 중입니다.'
  $timer.Start()
 } catch {
  $status.Text=$_.Exception.Message
 }
})
$form.Add_FormClosing({
 if($script:pending -and !$script:pending.HasExited){
  $_.Cancel=$true
  $status.Text='설치 중입니다. 완료 후 창을 닫을 수 있습니다.'
 }
})
try {
 if($SmokeTest){
  if($list.Items.Count -ne 4 -or $primary.Text -ne '한 번에 준비'){throw 'Installer window controls failed.'}
  Set-Stage 'Platform-Tools' 'ADB와 Fastboot 내려받는 중'
  if($list.Items[1].SubItems[1].Text -ne '준비됨' -or $list.Items[2].SubItems[1].Text -ne '준비 중'){throw 'Installer progress display failed.'}
  Write-Host 'Installer window controls and progress passed.'
 }else{
  if(!$Cli){
   while($list.Items.Count -gt 1){$list.Items.RemoveAt(1)}
   $status.Text='프로그램 실행에 필요한 Python을 준비합니다.'
   $form.Add_Shown({$primary.PerformClick()})
  }
  [void]$form.ShowDialog()
 }
} finally {
 $timer.Dispose()
 $form.Dispose()
}
