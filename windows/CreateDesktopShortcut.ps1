$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ExePath = Join-Path $Root "MusicFyujon.exe"
if (-not (Test-Path $ExePath)) {
    $ExePath = Join-Path $Root "dist\MusicFyujon.exe"
}
if (-not (Test-Path $ExePath)) {
    Write-Error "MusicFyujon.exe not found in $Root or $Root\dist"
    exit 1
}

$IconPath = Join-Path $Root "web\assets\fyujon-icon.ico"
$WshShell = New-Object -ComObject WScript.Shell

$targets = @(
    [Environment]::GetFolderPath("Desktop"),
    (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs")
)

foreach ($dir in $targets) {
    if (-not (Test-Path $dir)) { continue }
    $lnkPath = Join-Path $dir "Music Fyujon.lnk"
    $sc = $WshShell.CreateShortcut($lnkPath)
    $sc.TargetPath = $ExePath
    $sc.WorkingDirectory = Split-Path -Parent $ExePath
    $sc.Description = "Music Fyujon Standalone Mashup Studio"
    if (Test-Path $IconPath) {
        $sc.IconLocation = "$IconPath,0"
    }
    $sc.Save()
    Write-Host "Created shortcut: $lnkPath" -ForegroundColor Green
}
