param(
    [switch]$Uninstall,
    [int]$IntervalSeconds = 10
)

$ErrorActionPreference = "Stop"

$TaskName = "Kelompok5AutoSync"
$RepoDir = Split-Path -Parent $PSScriptRoot
$ScriptPath = Join-Path $PSScriptRoot "auto_sync_github.py"

$VenvPythonW = Join-Path $RepoDir ".venv\Scripts\pythonw.exe"
if (Test-Path $VenvPythonW) {
    $PythonExe = $VenvPythonW
} else {
    $Cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if (-not $Cmd) {
        $Cmd = Get-Command python.exe -ErrorAction Stop
    }
    $PythonExe = $Cmd.Source
}

function Stop-RunningAutoSync {
    $procs = Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -like "*auto_sync_github.py*" }
    foreach ($p in $procs) {
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

if ($Uninstall) {
    Stop-RunningAutoSync
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Task '$TaskName' berhasil dihapus dan proses background dihentikan."
    } else {
        Write-Host "Task '$TaskName' tidak ditemukan."
    }
    exit 0
}

if (-not (Test-Path $ScriptPath)) {
    throw "Script tidak ditemukan: $ScriptPath"
}

Stop-RunningAutoSync

$Arguments = "`"$ScriptPath`" $IntervalSeconds"
$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument $Arguments -WorkingDirectory $RepoDir
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Auto-sync repositori kelompok5_Tugas-Kelompok ke GitHub setiap ada perubahan." `
    -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName
Start-Sleep -Seconds 2

$TaskInfo = Get-ScheduledTask -TaskName $TaskName
Write-Host "Task '$TaskName' berhasil dipasang dan dijalankan! Status: $($TaskInfo.State)"
Write-Host "Executable : $PythonExe"
Write-Host "Script     : $ScriptPath"
Write-Host "Log file   : $(Join-Path $RepoDir 'debug_dumps\auto_sync.log')"
