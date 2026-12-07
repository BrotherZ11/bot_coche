$ErrorActionPreference = "Stop"
$RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
if (-not $PythonExe) {
    $PythonExe = (Get-Command python).Source
}

$TaskName = "BotCocheBuscadorContinuo"
$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$RepoDir\run.py`"" -WorkingDirectory $RepoDir
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description "Buscador continuo de coches automaticos y dashboard web en http://127.0.0.1:8765" -Force | Out-Null
Write-Host "Tarea programada '$TaskName' instalada correctamente."
Write-Host "Para iniciarla ahora: Start-ScheduledTask -TaskName $TaskName"
Write-Host "Dashboard disponible en: http://127.0.0.1:8765"
