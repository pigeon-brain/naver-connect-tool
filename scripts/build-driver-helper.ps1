#Requires -Version 5.1
[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$package=Join-Path $root 'drivers\libwdi-helper'
$archive=Join-Path $package 'libwdi-1.5.1-source.zip'
if((Get-FileHash -LiteralPath $archive).Hash -ne '746547AAF927CAE44C75512D763941805928427F4BA4DF3DBB40C3F7F561821E'){throw 'Unexpected libwdi source archive'}
$build=Join-Path $root ('vendor\driver-build-'+[guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath $archive -DestinationPath $build
$src=Join-Path $build 'libwdi-1.5.1'
# Windows 10/11 use in-box WinUSB. No WDK coinstaller is distributed.
$config=@'
#define WDK_DIR ""
#define WDF_VER 1011
#define COINSTALLER_DIR "wdf"
#define X64_DIR "x64"
#define OPT_M64
#define INCLUDE_DEBUG_LOGGING
#define ENABLE_LOGGING 1
'@
[IO.File]::WriteAllText((Join-Path $src 'msvc\config.h'),$config,[Text.Encoding]::ASCII)
$emb=Join-Path $src 'libwdi\embedder_files.h'
$text=Get-Content -Raw -LiteralPath $emb
$text=[regex]::Replace($text,'(?s)// WinUSB\r?\n.*?// libusb0','// WinUSB uses the Windows in-box driver.'+"`n"+'// libusb0')
[IO.File]::WriteAllText($emb,$text,[Text.Encoding]::ASCII)
[IO.File]::WriteAllText((Join-Path $src 'libwdi\winusb.cat.in'),"# Only the generated INF is included in the catalog.`n",[Text.Encoding]::ASCII)
foreach($file in Get-ChildItem -LiteralPath $src -Filter '*.c' -Recurse){
 $text=Get-Content -Raw -LiteralPath $file.FullName
 [IO.File]::WriteAllText($file.FullName,('#line 1 "'+$file.Name+'"'+"`n"+$text),[Text.Encoding]::UTF8)
}
foreach($project in Get-ChildItem -LiteralPath $src -Filter '*.vcxproj' -Recurse){
 $text=Get-Content -Raw -LiteralPath $project.FullName
 $text=[regex]::Replace($text,'<PlatformToolset>.*?</PlatformToolset>','<PlatformToolset>v143</PlatformToolset>')
 $text=$text.Replace('<GenerateDebugInformation>true</GenerateDebugInformation>','<GenerateDebugInformation>false</GenerateDebugInformation>')
 # Helper runs inside the one elevated parent process; --help remains harmless.
 $text=$text.Replace('<UACExecutionLevel>RequireAdministrator</UACExecutionLevel>','<UACExecutionLevel>AsInvoker</UACExecutionLevel>')
 $text=$text.Replace('cd $(ProjectDir)\..','cd /d "$(ProjectDir)\.."')
 $text=[regex]::Replace($text,'(?s)<ProjectReference Include="(?:embedder|installer_x86|installer_arm64)\.vcxproj">.*?</ProjectReference>','')
 [IO.File]::WriteAllText($project.FullName,$text,[Text.Encoding]::UTF8)
}
$vswhere=Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$msbuild= & $vswhere -latest -products '*' -requires Microsoft.Component.MSBuild -find 'MSBuild\**\Bin\MSBuild.exe' | Select-Object -First 1
if(!$msbuild){throw 'Visual Studio C++ build tools and Windows SDK are required to rebuild the helper.'}
foreach($item in @(@('libwdi\.msvc\detect_64build.vcxproj','x64'),@('libwdi\.msvc\installer_x64.vcxproj','x64'),@('libwdi\.msvc\embedder.vcxproj','Win32'),@('libwdi\.msvc\libwdi_static.vcxproj','x64'),@('examples\getopt\.msvc\getopt.vcxproj','x64'),@('examples\.msvc\wdi-simple.vcxproj','x64'))){
 & $msbuild (Join-Path $src $item[0]) '/t:Build' '/p:Configuration=Release' "/p:Platform=$($item[1])" "/p:SolutionDir=$src\" '/p:BuildProjectReferences=false' '/p:WindowsTargetPlatformVersion=10.0' '/p:PlatformToolset=v143' '/m:1' '/v:minimal'
 if($LASTEXITCODE -ne 0){throw "Driver helper build failed: $($item[0])"}
}
$binary=Join-Path $src 'x64\Release\examples\wdi-simple.exe'
Copy-Item -LiteralPath $binary -Destination (Join-Path $package 'wdi-simple.exe')
Get-FileHash -LiteralPath (Join-Path $package 'wdi-simple.exe')
