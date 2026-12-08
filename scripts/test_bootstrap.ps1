#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$tokens = $null
$errors = $null
$scriptPath = Join-Path $PSScriptRoot 'bootstrap.ps1'
$ast = [Management.Automation.Language.Parser]::ParseFile($scriptPath, [ref]$tokens, [ref]$errors)
if ($errors) { throw ($errors -join [Environment]::NewLine) }
foreach ($name in @('Install-PlatformTools', 'Test-PlatformTools', 'Write-Status')) {
    $definition = $ast.Find({
        param($node)
        $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name
    }, $true)
    if (!$definition) { throw "Missing bootstrap function: $name" }
    . ([scriptblock]::Create($definition.Extent.Text))
}

function Test-Executable([string]$Executable, [string[]]$Arguments) {
    # Dummy archive entries are never executed.
    return (Test-Path -LiteralPath $Executable -PathType Leaf)
}
function Get-Command { return }
function Get-Download([string]$Uri, [string]$OutFile) {
    $script:DownloadCount++
    $name = ([uri]$Uri).Segments[-1]
    if ($name -notin @('repository2-4.xml', 'platform-tools_r37.0.0-win.zip')) {
        throw "Unexpected archive request: $Uri"
    }
    Copy-Item -LiteralPath (Join-Path $downloads $name) -Destination $OutFile
}

$tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
$fixture = Join-Path $tempRoot ("ct-" + [Guid]::NewGuid().ToString('N').Substring(0, 12))
try {
    $root = Join-Path $fixture 'nested\app'
    $legacy = Join-Path $fixture '.android_sdk\platform-tools'
    $vendor = Join-Path $root 'vendor'
    $platformTools = Join-Path $vendor 'platform-tools'
    $scratch = Join-Path $vendor 'scratch'
    $statusFile = Join-Path $fixture 'setup-status.json'
    $stage = 'test'
    $downloads = Join-Path $fixture 'downloads'
    $files = Join-Path $fixture 'input\platform-tools'
    foreach ($dir in @($scratch, $downloads, $files)) {
        [void][IO.Directory]::CreateDirectory($dir)
    }
    if (Test-Path -LiteralPath $legacy) { throw 'Fixture would reuse an external SDK.' }
    foreach ($file in @('adb.exe', 'fastboot.exe')) {
        [IO.File]::WriteAllText((Join-Path $files $file), 'test fixture')
    }
    $zip = Join-Path $downloads 'platform-tools_r37.0.0-win.zip'
    Compress-Archive -LiteralPath $files -DestinationPath $zip
    $actualHash = (Get-FileHash -LiteralPath $zip -Algorithm SHA1).Hash
    $size = (Get-Item -LiteralPath $zip).Length
    $manifest = Join-Path $downloads 'repository2-4.xml'
    $xml = @"
<r:sdk-repository xmlns:r="http://schemas.android.com/sdk/android/repo/repository2/04">
  <remotePackage path="platform-tools">
    <channelRef ref="channel-3"/>
    <archives><archive><host-os>windows</host-os><complete>
      <size>$size</size><checksum>$actualHash</checksum><url>unexpected-preview.zip</url>
    </complete></archive></archives>
  </remotePackage>
  <remotePackage path="platform-tools">
    <channelRef ref="channel-0"/>
    <archives><archive><host-os>windows</host-os><complete>
      <size>$size</size><checksum>$actualHash</checksum><url>platform-tools_r37.0.0-win.zip</url>
    </complete></archive></archives>
  </remotePackage>
</r:sdk-repository>
"@
    $googleRepository = 'https://example.invalid/'
    $script:DownloadCount = 0
    [IO.File]::WriteAllText($manifest, $xml.Replace($actualHash, ('a' * 40)))
    $rejected = $false
    try {
        Install-PlatformTools
    } catch {
        if ($_.Exception.Message -notlike '*체크섬*') { throw }
        $rejected = $true
    }
    if (!$rejected -or (Test-Path -LiteralPath $platformTools)) { throw 'Invalid archive was published.' }

    [IO.File]::WriteAllText($manifest, $xml)
    Install-PlatformTools
    if (!(Test-Path -LiteralPath (Join-Path $platformTools 'fastboot.exe'))) { throw 'Verified archive was not published.' }
    $afterInstall = $script:DownloadCount
    Install-PlatformTools
    if ($script:DownloadCount -ne $afterInstall) { throw 'Existing platform tools were not reused.' }

    $statusFile = Join-Path $fixture 'setup-status.json'
    $stage = 'test'
    Write-Status 'running' '테스트'
    Write-Status 'ready' '테스트 완료'
    $status = Get-Content -LiteralPath $statusFile -Encoding UTF8 -Raw | ConvertFrom-Json
    if ($status.status -ne 'ready' -or $status.detail -ne '테스트 완료') { throw 'Status JSON was not updated in UTF-8.' }
    Write-Host 'Bootstrap mock checks passed.'
} finally {
    if ([IO.Path]::GetDirectoryName($fixture) -eq $tempRoot -and
        [IO.Path]::GetFileName($fixture) -match '^ct-[0-9a-f]{12}$' -and
        [IO.Directory]::Exists($fixture)) {
        [IO.Directory]::Delete($fixture, $true)
    }
}
