# Step-by-step undo: pick a move log and put every file back where it was.
$ErrorActionPreference = 'Stop'

Write-Host ''
Write-Host '=== 3-Undo: put files back where they were ===' -ForegroundColor Cyan
Write-Host ''
$target = (Read-Host 'Type the drive letter or folder path you sorted before').Trim().Trim('"')
if ($target -match '^[A-Za-z]:?$') { $target = $target.Substring(0, 1).ToUpper() + ':\' }
$undoDir = Join-Path $target 'Organized\_undo'
if (-not (Test-Path -LiteralPath $undoDir)) {
    # A folder whose files were added to the drive's existing Organized: its logs live there.
    $undoDir = Join-Path ([System.IO.Path]::GetPathRoot($target)) 'Organized\_undo'
}
$logs = @(Get-ChildItem -LiteralPath $undoDir -Filter 'move-log-*.csv' -ErrorAction SilentlyContinue |
          Sort-Object LastWriteTime -Descending)
if ($logs.Count -eq 0) {
    Write-Host "No undo log found in: $undoDir" -ForegroundColor Red
    exit 1
}

Write-Host 'Sorting logs found (newest first):'
for ($i = 0; $i -lt $logs.Count; $i++) {
    Write-Host ("  {0}) {1}   ({2:yyyy-MM-dd HH:mm})" -f ($i + 1), $logs[$i].Name, $logs[$i].LastWriteTime)
}
$pick = (Read-Host 'Type the log number (Enter means 1)').Trim()
if (-not $pick) { $pick = '1' }
$n = 0
if (-not [int]::TryParse($pick, [ref]$n) -or $n -lt 1 -or $n -gt $logs.Count) {
    Write-Host 'Wrong number. Nothing was changed.' -ForegroundColor Red
    exit 1
}
$log = $logs[$n - 1].FullName

$ok = (Read-Host 'Every file in this log goes back to its old place. Type YES to start').Trim()
if ($ok -cne 'YES') {
    Write-Host 'Cancelled. Nothing was changed.' -ForegroundColor Green
    exit 0
}
& (Join-Path $PSScriptRoot 'undo.ps1') -Log $log
Write-Host ''
Write-Host 'Undo finished! The files are back in their old places.' -ForegroundColor Green
