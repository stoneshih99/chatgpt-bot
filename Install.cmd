@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || goto failed
echo Doremi - Preparing the graphical installer. Please keep this window open.
if exist ".doremi-tools\uv.exe" set "PATH=%CD%\.doremi-tools;%PATH%"
where uv.exe >nul 2>&1 && goto start
echo Installing uv 0.13.13 from Astral...
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $arch=$env:PROCESSOR_ARCHITECTURE; if ($arch -eq 'ARM64') {$cpu='aarch64'; $sha='c01879cbb34ff21add63abe9a3ff44ce164eebf630b559b9a0fc3776604a86b9'} elseif ($arch -eq 'AMD64') {$cpu='x86_64'; $sha='b656d0fee47bfac6d2656743c74131b248aaadcfa7359fa0b0c05b07d8ed576a'} else {throw 'Use the manual uv installer for this architecture'}; $p=Join-Path $env:TEMP (([guid]::NewGuid().ToString())+'.zip'); try { Invoke-WebRequest -UseBasicParsing ('https://github.com/astral-sh/uv/releases/download/0.13.13/uv-'+$cpu+'-pc-windows-msvc.zip') -OutFile $p; if ((Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash -ne $sha) {throw 'uv checksum mismatch'}; Expand-Archive -LiteralPath $p -DestinationPath .doremi-tools -Force } finally {Remove-Item -LiteralPath $p -ErrorAction SilentlyContinue}"
if errorlevel 1 goto failed
set "PATH=%CD%\.doremi-tools;%PATH%"
:start
uv.exe run --no-project --python 3.13 --with PySide6-Essentials==6.10.2 python -m tools.gui
if errorlevel 1 goto failed
exit /b 0
:failed
echo Setup stopped. See docs\INSTALL_LOCAL.md or docs\INSTALL_VM.md.
pause
exit /b 1
