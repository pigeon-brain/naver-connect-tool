#Requires -Version 5.1
[CmdletBinding()]
param([string]$StatusFilePath,[switch]$FindGuiPython,[switch]$PythonOnly)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root 'logs'
$statusFile = if ($StatusFilePath) { $StatusFilePath } else { Join-Path $logs 'setup-status.json' }
$venv = Join-Path $root '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'
$vendor = Join-Path $root 'vendor'
$platformTools = Join-Path $vendor 'platform-tools'
$googleRepository = 'https://dl.google.com/android/repository/'
$stage = '초기화'
$scratch = $null
$lock = $null

function Write-Status([string]$Status, [string]$Detail) {
    $data = [ordered]@{
        status = $Status
        stage = $stage
        detail = $Detail
        updated_at = [DateTimeOffset]::Now.ToString('o')
    }
    $json = ConvertTo-Json -InputObject $data
    $temporary = "$statusFile.tmp"
    [IO.File]::WriteAllText($temporary, $json, [Text.UTF8Encoding]::new($false))
    if ([IO.File]::Exists($statusFile)) {
        [IO.File]::Replace($temporary, $statusFile, [NullString]::Value)
    } else {
        [IO.File]::Move($temporary, $statusFile)
    }
    Write-Host $Detail
}

function Invoke-Checked([string]$Executable, [string[]]$Arguments) {
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "실행 실패: $Executable (종료 코드 $LASTEXITCODE)" }
}

function Test-Executable([string]$Executable, [string[]]$Arguments) {
    if (!(Test-Path -LiteralPath $Executable -PathType Leaf)) { return $false }
    $ErrorActionPreference = 'SilentlyContinue'
    $global:LASTEXITCODE = $null
    try {
        & $Executable @Arguments *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Get-Download([string]$Uri, [string]$OutFile) {
    Invoke-WebRequest -UseBasicParsing -Uri $Uri -OutFile $OutFile -TimeoutSec 120
}

function Find-UsablePython {
    $probe = 'import sys, tkinter, venv, ensurepip; assert sys.version_info >= (3, 10); print(sys.executable)'
    if ($env:LOCALAPPDATA) {
        $path = Join-Path $env:LOCALAPPDATA 'Programs\Python\ConnectToolPython314\python.exe'
        if (Test-Executable $path @('-I', '-c', $probe)) { return $path }
    }
    $oldAutoInstall = $env:PYTHON_MANAGER_AUTOMATIC_INSTALL
    $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = 'false'
    $ErrorActionPreference = 'SilentlyContinue'
    try {
        $names = @('py.exe', 'python.exe', 'python3.exe')
        foreach ($name in $names) {
            foreach ($command in @(Get-Command $name -CommandType Application -All)) {
                if ($name -ne 'py.exe' -and $command.Source -match '[\\/]WindowsApps[\\/]') { continue }
                $arguments = @('-I', '-c', $probe)
                if ($name -eq 'py.exe') { $arguments = @('-3') + $arguments }
                $global:LASTEXITCODE = $null
                $path = & $command.Source @arguments 2>$null
                if ($LASTEXITCODE -eq 0 -and $path -is [string] -and
                    (Test-Path -LiteralPath $path -PathType Leaf)) {
                    return $path
                }
            }
        }
        if ($env:LOCALAPPDATA) {
            foreach ($name in @('Python313', 'Python313-arm64', 'Python313-32')) {
                $path = Join-Path $env:LOCALAPPDATA "Programs\Python\$name\python.exe"
                if (Test-Executable $path @('-I', '-c', $probe)) { return $path }
            }
        }
    } finally {
        $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = $oldAutoInstall
    }
}

function Install-Python {
    # https://www.python.org/downloads/release/python-31410/
    $version = '3.14.10'
    $architecture = $env:PROCESSOR_ARCHITEW6432
    if (!$architecture) { $architecture = $env:PROCESSOR_ARCHITECTURE }
    switch ($architecture) {
        'AMD64' {
            $suffix = '-amd64'
            $hash = '92480239264744fe0386a1bd8275786fefa126e3129e56a68e22b52c73329965'
        }
        'ARM64' {
            $suffix = '-arm64'
            $hash = '5b9547e4edae2f6fb2fbfec5e26cf91b4ea191e3b07f7727d5a2c5c2cca93ed3'
        }
        'x86' {
            $suffix = ''
            $hash = 'c8f1a16db9afd76ca74b5f8e28eeaad408bca10894c9d080443bde83def3ed09'
        }
        default { throw "지원하지 않는 Windows 아키텍처: $architecture" }
    }
    $name = "python-$version$suffix.exe"
    $installer = Join-Path $scratch $name
    Write-Status 'running' '공식 Python 설치 파일을 내려받는 중'
    Get-Download "https://www.python.org/ftp/python/$version/$name" $installer
    if ((Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash -ne $hash) {
        throw 'Python 설치 파일의 SHA-256이 일치하지 않습니다.'
    }
    $target = Join-Path $env:LOCALAPPDATA 'Programs\Python\ConnectToolPython314'
    $installerLog = Join-Path $logs 'python-install.log'
    $setupArgs = "/quiet /norestart /log `"$installerLog`" InstallAllUsers=0 Include_launcher=0 Include_tcltk=1 Include_pip=1 Include_test=0 Include_doc=0 Shortcuts=0 PrependPath=0 TargetDir=`"$target`""
    Write-Status 'running' '검증한 Python 설치 파일을 실행하는 중'
    $process = Start-Process -FilePath $installer -ArgumentList $setupArgs -WindowStyle Hidden -Wait -PassThru
    if ($process.ExitCode -in @(1641, 3010)) { throw 'Python 설치를 마치려면 Windows를 다시 시작한 후 설치를 다시 실행하세요.' }
    if ($process.ExitCode -ne 0) {
        throw "Python 설치가 취소되었거나 실패했습니다 (종료 코드 $($process.ExitCode)). $installerLog"
    }
    $path = Join-Path $target 'python.exe'
    $probe = 'import tkinter, venv, ensurepip'
    if (!(Test-Executable $path @('-I', '-c', $probe))) {
        # Windows Installer can reuse an already registered installation of this version.
        $path = Find-UsablePython
        if (!$path) { throw '설치된 Python을 실행할 수 없습니다.' }
    }
    return $path
}

function Test-PlatformTools([string]$Adb, [string]$Fastboot) {
    return ((Test-Executable $Adb @('version')) -and (Test-Executable $Fastboot @('--version')))
}

function Install-PlatformTools {
    $adb = Join-Path $platformTools 'adb.exe'
    $fastboot = Join-Path $platformTools 'fastboot.exe'
    if (Test-PlatformTools $adb $fastboot) { return }
    $localSdk = Join-Path $root '.android_sdk\platform-tools'
    if (!(Test-Path -LiteralPath $platformTools)) {
        if (Test-PlatformTools (Join-Path $localSdk 'adb.exe') (Join-Path $localSdk 'fastboot.exe')) { return }
        if (!(Test-Path -LiteralPath $localSdk)) {
            $pathAdb = Get-Command adb.exe -CommandType Application -ErrorAction SilentlyContinue
            $pathFastboot = Get-Command fastboot.exe -CommandType Application -ErrorAction SilentlyContinue
            if ($pathAdb -and $pathFastboot -and (Test-PlatformTools $pathAdb.Source $pathFastboot.Source)) { return }
        }
    }

    $manifestFile = Join-Path $scratch 'android-repository.xml'
    Get-Download "${googleRepository}repository2-4.xml" $manifestFile
    $manifest = [Xml.XmlDocument]::new()
    $manifest.XmlResolver = $null
    $manifest.Load($manifestFile)
    $selection = '/*/*[local-name()="remotePackage" and @path="platform-tools"]'
    $windows = '/*[local-name()="archives"]/*[local-name()="archive" and *[local-name()="host-os"]="windows"]/*[local-name()="complete"]'
    $archive = $null
    foreach ($package in $manifest.SelectNodes($selection)) {
        $channel = $package.SelectSingleNode('*[local-name()="channelRef"]')
        if ($channel -and $channel.GetAttribute('ref') -ne 'channel-0') { continue }
        $archive = $package.SelectSingleNode(".$windows")
        if ($archive) { break }
    }
    if (!$archive) { throw 'Google 저장소에서 Windows용 안정 버전의 Platform-Tools를 찾지 못했습니다.' }
    $fileName = $archive.SelectSingleNode('*[local-name()="url"]').InnerText.Trim()
    $checksum = $archive.SelectSingleNode('*[local-name()="checksum"]').InnerText.Trim()
    $size = [long]$archive.SelectSingleNode('*[local-name()="size"]').InnerText
    if ($fileName -notmatch '^platform-tools_r[\d.]+-(win|windows)\.zip$') {
        throw 'Google 저장소가 예상과 다른 Platform-Tools 파일명을 반환했습니다.'
    }
    $algorithm = if ($checksum -match '^[a-f0-9]{64}$') { 'SHA256' }
        elseif ($checksum -match '^[a-f0-9]{40}$') { 'SHA1' }
        else { throw 'Google 저장소의 Platform-Tools 체크섬 형식이 올바르지 않습니다.' }
    $zip = Join-Path $scratch $fileName
    Write-Status 'running' 'Google에서 ADB와 Fastboot를 내려받는 중'
    Get-Download "$googleRepository$fileName" $zip
    if ((Get-Item -LiteralPath $zip).Length -ne $size -or
        (Get-FileHash -LiteralPath $zip -Algorithm $algorithm).Hash -ne $checksum) {
        throw 'Platform-Tools 파일의 크기 또는 체크섬이 일치하지 않습니다.'
    }
    Write-Status 'running' 'ADB와 Fastboot 압축을 푸는 중'
    $unpacked = Join-Path $scratch 'unpacked'
    Expand-Archive -LiteralPath $zip -DestinationPath $unpacked
    $candidate = Join-Path $unpacked 'platform-tools'
    if (!(Test-PlatformTools (Join-Path $candidate 'adb.exe') (Join-Path $candidate 'fastboot.exe'))) {
        throw '다운로드한 adb 또는 Fastboot를 실행할 수 없습니다.'
    }
    if (Test-Path -LiteralPath $platformTools) {
        $backup = "platform-tools.previous-$([Guid]::NewGuid().ToString('N'))"
        Rename-Item -LiteralPath $platformTools -NewName $backup
        Write-Host "이전 Platform-Tools 보관: vendor\$backup"
    }
    Move-Item -LiteralPath $candidate -Destination $platformTools
}

if ($FindGuiPython) {
    $probe = 'import sys, tkinter, pip; assert sys.version_info >= (3, 10)'
    if (Test-Executable $venvPython @('-I', '-c', $probe)) { Write-Output $venvPython; exit 0 }
    $python = Find-UsablePython
    if ($python) { Write-Output $python; exit 0 }
    exit 2
}

try {
    [void][IO.Directory]::CreateDirectory($logs)
    try {
        $lock = [IO.File]::Open((Join-Path $logs 'setup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [IO.IOException] {
        throw '다른 설치가 진행 중이거나 설치 잠금 파일을 열 수 없습니다.'
    }

    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    [void][IO.Directory]::CreateDirectory($vendor)
    $scratch = Join-Path $vendor (".setup-" + [Guid]::NewGuid().ToString('N').Substring(0, 12))
    [void][IO.Directory]::CreateDirectory($scratch)
    $stage = 'Python'
    Write-Status 'running' 'Python 환경 확인 중'
    $venvProbe = 'import sys, tkinter, pip; assert sys.version_info >= (3, 10) and sys.prefix != sys.base_prefix'
    if (!(Test-Executable $venvPython @('-I', '-c', $venvProbe))) {
        $base = Find-UsablePython
        if (!$base) {
            Write-Status 'running' 'Python 설치 중'
            $base = Install-Python
        }
        if (Test-Path -LiteralPath $venv) {
            $backup = ".venv.previous-$([Guid]::NewGuid().ToString('N'))"
            Rename-Item -LiteralPath $venv -NewName $backup
            Write-Host "이전 Python 환경 보관: $backup"
        }
        Invoke-Checked $base @('-I', '-m', 'venv', $venv)
        if (!(Test-Executable $venvPython @('-I', '-c', $venvProbe))) {
            throw '새 Python 가상 환경을 실행할 수 없습니다.'
        }
    }

    if ($PythonOnly) {
        Write-Status 'ready' 'Python 환경 준비 완료'
        return
    }

    $stage = 'Python 패키지'
    Write-Status 'running' 'Python 패키지 확인 중'
    $requirements = Get-Content -LiteralPath (Join-Path $root 'requirements.txt') -Raw
    $probe = "import importlib.metadata as m, sys; lines=[x.partition('#')[0].strip() for x in sys.argv[1].split(';')]; pins=[x.split('==', 1) for x in lines if x]; assert all(len(p) == 2 and m.version(p[0].strip()) == p[1].strip() for p in pins); import usb"
    $probe += '; import py7zr, libusb_package; assert libusb_package.get_libusb1_backend() is not None'
    $pinLines = $requirements -replace '\r?\n', ';'
    if (!(Test-Executable $venvPython @('-I', '-c', $probe, $pinLines))) {
        Write-Status 'running' 'PyUSB, libusb, py7zr 설치 중'
        $pipArgs = @('-I', '-m', 'pip', '--isolated', '--disable-pip-version-check', 'install', '--no-input', '--retries', '4', '--timeout', '45', '--index-url', 'https://pypi.org/simple', '--only-binary=:all:', '-r', (Join-Path $root 'requirements.txt'))
        try {
            Invoke-Checked $venvPython $pipArgs
            if (!(Test-Executable $venvPython @('-I', '-c', $probe, $pinLines))) {
                Write-Status 'running' 'Python 패키지 복구 중'
                Invoke-Checked $venvPython ($pipArgs + @('--force-reinstall','--no-cache-dir'))
            }
        } catch {
            throw 'Python 패키지 설치 실패. 인터넷 연결과 logs 폴더의 tools 로그를 확인하세요.'
        }
        if (!(Test-Executable $venvPython @('-I', '-c', $probe, $pinLines))) {
            throw 'PyUSB, libusb 또는 py7zr 로드 실패. Windows와 Python의 아키텍처를 확인하세요.'
        }
    }

    $stage = 'Platform-Tools'
    Write-Status 'running' 'ADB와 Fastboot 확인 중'
    Install-PlatformTools
    $stage = '완료'
    Write-Status 'ready' 'Python, ADB, Fastboot 준비 완료'
} catch {
    $message = "${stage}: $($_.Exception.Message)"
    if ($lock) {
        try { Write-Status 'failed' $message } catch { Write-Host $message }
    } else {
        Write-Host $message
    }
    exit 1
} finally {
    if ($scratch -and [IO.Directory]::Exists($scratch)) {
        $scratchFull = [IO.Path]::GetFullPath($scratch)
        $vendorFull = [IO.Path]::GetFullPath($vendor)
        if ([IO.Path]::GetDirectoryName($scratchFull) -eq $vendorFull -and
            [IO.Path]::GetFileName($scratchFull) -match '^\.setup-[0-9a-f]{12}$') {
            try { [IO.Directory]::Delete($scratchFull, $true) } catch { Write-Host "임시 파일 삭제 실패: $scratchFull" }
        }
    }
    if ($lock) { $lock.Dispose() }
}
