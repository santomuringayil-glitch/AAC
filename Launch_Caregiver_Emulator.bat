@echo off
title ET AAC Caregiver Emulator Launcher
set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
set "EMU=%LOCALAPPDATA%\Android\Sdk\emulator\emulator.exe"
set "APK=%~dp0ET_AAC_Caregiver\app\build\outputs\apk\debug\app-debug.apk"

echo Starting Android Emulator PocketPad_Virtual_Phone...
start "" "%EMU%" -avd PocketPad_Virtual_Phone -no-snapshot-save -gpu auto
echo Waiting for Android to finish booting...
"%ADB%" wait-for-device
:waitboot
for /f "delims=" %%i in ('"%ADB%" shell getprop sys.boot_completed 2^>nul') do set "BOOTED=%%i"
if not "%BOOTED%"=="1" (
    timeout /t 2 /nobreak >nul
    goto waitboot
)
echo Installing & opening ET AAC Caregiver APK...
"%ADB%" install -r -g "%APK%"
"%ADB%" shell am start -n com.etaac.caregiver/.MainActivity
echo Done!
