$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

$Csc = Get-ChildItem "C:\Windows\Microsoft.NET\Framework64" -Filter "csc.exe" -Recurse -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending | Select-Object -First 1
if (-not $Csc) {
    Write-Error "Could not locate .NET Framework csc.exe"
    exit 1
}

New-Item -ItemType Directory -Force -Path (Join-Path $Root "dist") | Out-Null
$OutExe = Join-Path $Root "dist\MusicFyujon.exe"
$IconPath = Join-Path $Root "web\assets\fyujon-icon.ico"
$SrcCs = Join-Path $Root "windows\MusicFyujonLauncher.cs"

$args = @(
    "/nologo",
    "/target:winexe",
    "/optimize+",
    "/reference:System.Windows.Forms.dll",
    "/out:$OutExe"
)
if (Test-Path $IconPath) {
    $args += "/win32icon:$IconPath"
}
$args += $SrcCs

& $Csc.FullName @args
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$fi = Get-Item $OutExe
Write-Host "BUILT_EXE $($fi.FullName) size=$($fi.Length) bytes" -ForegroundColor Green
