# WinUSB installation helper

`wdi-simple.exe` is built from libwdi v1.5.1 for Windows 10/11 x64. It installs device-specific INF bindings to the Windows in-box WinUSB driver. It does not include a custom kernel driver or Microsoft WDK coinstallers.

The complete upstream source is in `libwdi-1.5.1-source.zip`. All local changes and build commands are in `scripts/build-driver-helper.ps1`: WinUSB in-box configuration, removal of coinstaller resources and catalog entries, x64 installer only, VS 2022 toolset selection, removal of debug information, relative source names through line directives, and an as-invoker helper manifest. Run that script with Visual Studio C++ build tools and a Windows SDK to rebuild. Review and update `manifest.json` and the public artifact hash allowlist when distributing a new build.

The helper executable has no Authenticode publisher signature. The application verifies its packaged SHA-256 before requesting administrator approval. Libwdi creates and signs the device-specific catalog during installation using its normal local certificate workflow. Windows signature enforcement and Secure Boot settings are left intact.

Upstream project: https://github.com/pbatard/libwdi/tree/v1.5.1 . The upstream LGPL/GPL license texts and source notices are included. The helper example and libwdi carry LGPL-3.0-or-later notices; consult the corresponding source for the linked getopt license notices.
