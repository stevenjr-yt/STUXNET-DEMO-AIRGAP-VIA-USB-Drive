param([string]$Dir = $PSScriptRoot)
$ErrorActionPreference = "SilentlyContinue"
if ([string]::IsNullOrWhiteSpace($Dir)) { $Dir = Split-Path -Parent $MyInvocation.MyCommand.Path }
$Dir = $Dir.TrimEnd('\')
$flag = Join-Path $Dir "stop.flag"
$demo = Join-Path $Dir "stuxnet_demo.py"
$core = Join-Path $Dir "python_runtime\STUXNET_CORE.exe"
$viewExe = Join-Path $Dir "python_runtime\STUXNET_VIEW.exe"
$viewPy = Join-Path $Dir "python_runtime\python.exe"
$viewScript = Join-Path $Dir "stuxnet_demo_view.py"

# Closed Connection menulis stop.flag: watchdog berhenti & tidak respawn.
if (Test-Path $flag) { exit }
if (-not (Test-Path $demo)) { exit }

$created = $false
$mutex = New-Object System.Threading.Mutex($true, "Local\STUXNET_BAT_WATCHDOG", [ref]$created)
if (-not $created) { exit }

if (-not (Test-Path $core)) { $core = Join-Path $Dir "python_runtime\pythonw.exe" }

while ($true) {
    if (Test-Path $flag) { break }
    if (-not (Test-Path $demo)) { break }
    $p = Get-Process -Name "STUXNET_CORE" -ErrorAction SilentlyContinue
    if (-not $p) {
        Start-Process -FilePath $core -ArgumentList @("`"$demo`"", "--headless") -WorkingDirectory $Dir -WindowStyle Hidden
        Start-Sleep -Milliseconds 1500
        if ((Test-Path $viewScript) -and (Test-Path $flag) -eq $false) {
            $v = Get-Process -Name "STUXNET_VIEW" -ErrorAction SilentlyContinue
            if (-not $v) {
                $ve = $viewExe
                if (-not (Test-Path $ve)) { $ve = $viewPy }
                if (Test-Path $ve) {
                    Start-Process -FilePath $ve -ArgumentList @("`"$viewScript`"") -WorkingDirectory $Dir -WindowStyle Normal
                }
            }
        }
    }
    Start-Sleep -Milliseconds 1200
}
$mutex.ReleaseMutex()
