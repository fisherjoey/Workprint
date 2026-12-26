<#
.SYNOPSIS
  Builds out\ControlProbe.exe: one file, nothing to install on the PC of the tester.
.DESCRIPTION
  Needs Windows and Python 3.11 or later. Everything goes into out\ (a Python environment of its own included),
  which git ignores. Checks that the file holds what it needs, and prints its SHA-256 for whoever receives it.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File probe\build.ps1
#>
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$out = Join-Path $root "out"
$venv = Join-Path $out "venv-build"

# PyInstaller writes its journal to the error stream: only the exit code counts
function Invoke-Native([string] $What, [scriptblock] $Command) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $Command } finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE) { throw "$What failed (code $LASTEXITCODE)." }
}

if (-not (Test-Path $venv)) { Invoke-Native "Making the Python environment" { python -m venv $venv } }
$py = Join-Path $venv "Scripts\python.exe"
Invoke-Native "Installing the build tools" {
    & $py -m pip install -q --disable-pip-version-check -r (Join-Path $PSScriptRoot "requirements-build.txt") -r (Join-Path $PSScriptRoot "requirements.txt")
}
# Writes the UI Automation module now, so that it is inside the file and not made on the PC of the tester
Invoke-Native "Preparing UI Automation" { & $py -c "import comtypes.client as c; c.GetModule('UIAutomationCore.dll')" }

$exe = Join-Path $out "ControlProbe.exe"
Push-Location $root
try {
    Invoke-Native "Building ControlProbe.exe" {
        & $py -m PyInstaller --noconfirm --clean --onefile --noconsole --name ControlProbe --paths . `
            --collect-submodules comtypes.gen --exclude-module comtypes.test --exclude-module setuptools `
            --distpath $out --workpath (Join-Path $out "build") --specpath (Join-Path $out "build") `
            probe\__main__.py
    }
} finally { Pop-Location }

$listing = & $py -m PyInstaller.utils.cliutils.archive_viewer -l -r -b $exe
if ($LASTEXITCODE) { throw "Could not read the content of ControlProbe.exe." }
foreach ($need in "comtypes.gen.UIAutomationClient", "probe.window", "probe.reader", "_tkinter") {
    if (-not ($listing -match [regex]::Escape($need))) { throw "ControlProbe.exe does not hold ${need}: do not use it." }
}
Write-Host "Built $exe ($([math]::Round((Get-Item $exe).Length / 1MB, 1)) MB)"
Write-Host "SHA-256: $((Get-FileHash $exe -Algorithm SHA256).Hash)"
