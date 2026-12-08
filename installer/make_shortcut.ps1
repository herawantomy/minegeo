# MineGeo setup - "MineGeo" shortcut on the user's desktop pointing to the local launcher.
param([Parameter(Mandatory = $true)][string]$Launcher)
$ErrorActionPreference = 'Stop'
try {
    $desk = [Environment]::GetFolderPath('Desktop')      # also correct when the desktop folder is redirected
    $lnk = Join-Path $desk 'MineGeo.lnk'
    if (Test-Path $lnk) { Remove-Item $lnk -Force }
    $w = New-Object -ComObject WScript.Shell
    $l = $w.CreateShortcut($lnk)
    $l.TargetPath = $Launcher
    $l.WorkingDirectory = Split-Path $Launcher
    $l.Description = 'MineGeo - daily mine geology (opens in the browser, works offline)'
    $l.Save()
    Write-Host "  [OK] Desktop shortcut 'MineGeo': $lnk"
} catch {
    Write-Host "  [! ] Desktop shortcut could not be created: $($_.Exception.Message)"
    Write-Host "       Start MineGeo with $Launcher instead."
}
