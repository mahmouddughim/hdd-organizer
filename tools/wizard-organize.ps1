# Step-by-step organize: classify photos, plan, review in the browser, confirm, move, program pages.
$ErrorActionPreference = 'Stop'
$Here = Split-Path $PSScriptRoot -Parent
$VPy = Join-Path $Here '.venv\Scripts\python.exe'
$env:PYTHONIOENCODING = 'utf-8'

Write-Host ''
Write-Host '=== 2-Organize: sort a drive or a folder ===' -ForegroundColor Cyan
Write-Host ''
if (-not (Test-Path $VPy)) {
    Write-Host 'This computer is not set up yet. Run 1-Setup.bat first.' -ForegroundColor Red
    exit 1
}
Write-Host 'Examples:  E   or   E:\   or   D:\Photos'
$target = (Read-Host 'Type a drive letter or a folder path, then press Enter').Trim().Trim('"')
if ($target -match '^[A-Za-z]:?$') { $target = $target.Substring(0, 1).ToUpper() + ':\' }
if (-not $target -or -not (Test-Path -LiteralPath $target -PathType Container)) {
    Write-Host "I can't find this location: $target" -ForegroundColor Red
    exit 1
}
$target = (Resolve-Path -LiteralPath $target).Path
$profileDir = $env:USERPROFILE.TrimEnd('\') + '\'
if ((Test-Path (Join-Path $target 'Windows\System32')) -or $profileDir.StartsWith($target.TrimEnd('\') + '\', 'OrdinalIgnoreCase')) {
    Write-Host 'This location holds Windows or your whole user folder. Sorting it would break programs, so I will not touch it.' -ForegroundColor Red
    Write-Host 'Choose a data drive (like E) or a specific folder (like Downloads).'
    exit 1
}
$organized = Join-Path $target 'Organized'
# Sorting one folder of a drive that was organized before: offer to add to the drive's existing Organized.
$driveOrganized = Join-Path ([System.IO.Path]::GetPathRoot($target)) 'Organized'
if ($target.TrimEnd('\') -ne ([System.IO.Path]::GetPathRoot($target)).TrimEnd('\') -and (Test-Path -LiteralPath $driveOrganized -PathType Container)) {
    Write-Host ''
    Write-Host "This drive already has a sorted folder: $driveOrganized"
    Write-Host 'Add this folder''s files to it (into the same Images, Videos, Documents... folders)?'
    Write-Host "If you choose N, the result goes into a new Organized folder inside $target"
    if ((Read-Host 'Type Y to add to it, or N for a new folder').Trim().ToUpper() -eq 'Y') { $organized = $driveOrganized }
}
$planPy = Join-Path $PSScriptRoot 'plan.py'

# 1) Photos by content (optional, offline, resumable).
Write-Host ''
Write-Host 'Sort photos by what is in them (people, nature, food, edited...)?'
Write-Host 'If you choose N, photos are sorted by year only.'
if ((Read-Host 'Type Y for yes or N for no').Trim().ToUpper() -eq 'Y') {
    Write-Host ''
    Write-Host '[1/5] Classifying photos... (no file is moved, no internet needed)' -ForegroundColor Yellow
    & $VPy -W ignore (Join-Path $PSScriptRoot 'classify.py') --root $target --dest $organized
    if ($LASTEXITCODE -ne 0) { throw 'Classification stopped with an error. Run the tool again and it continues where it stopped.' }
}

# 2) Plan: which folders stay whole, where every file goes.
Write-Host ''
Write-Host '[2/5] Planning: which folders stay whole and where every file goes... (nothing is moved)' -ForegroundColor Yellow
& $VPy $planPy --root $target --dest $organized
if ($LASTEXITCODE -ne 0) { throw 'Planning failed.' }

# 3) You review the folders that will move whole, in the browser.
Write-Host ''
Write-Host '[3/5] Opening the review page in your browser.' -ForegroundColor Yellow
Write-Host '      Change the choice for any folder you disagree with, then press the save button at the bottom.'
$opened = Get-Date
& $VPy (Join-Path $PSScriptRoot 'review_page.py') --root $target --dest $organized
Read-Host 'After saving (or if you changed nothing), come back here and press Enter'

$downloads = Join-Path $env:USERPROFILE 'Downloads'
$choices = Get-ChildItem -LiteralPath $downloads -Filter 'review-choices*.csv' -ErrorAction SilentlyContinue |
           Where-Object LastWriteTime -gt $opened | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$choicesPath = if ($choices) { $choices.FullName } else { '' }
if (-not $choicesPath) {
    Write-Host 'I did not find the choices file in your Downloads folder.'
    $choicesPath = (Read-Host 'If you saved it elsewhere, drag it into this window and press Enter. Or press Enter if you changed nothing').Trim().Trim('"')
}
$reviewArgs = @('--root', $target, '--dest', $organized, '--review')
if ($choicesPath) { $reviewArgs += @('--choices', $choicesPath) }
& $VPy $planPy @reviewArgs
if ($LASTEXITCODE -ne 0) { throw 'Could not update the plan.' }

# 4) Confirm and move.
Write-Host ''
Write-Host 'This is the final plan. No file has been moved yet.' -ForegroundColor Cyan
if ((Read-Host 'Type YES (capital letters) to start moving. Anything else cancels').Trim() -cne 'YES') {
    Write-Host 'Cancelled. No file was moved.' -ForegroundColor Green
    exit 0
}
$inventory = Join-Path $organized '_programs\inventory.csv'
New-Item -ItemType Directory -Force (Split-Path $inventory) | Out-Null
& $VPy (Join-Path $PSScriptRoot 'programs.py') --root $target --dest $organized --inventory $inventory   # before the move: needs the old paths
Write-Host ''
Write-Host '[4/5] Moving files and writing the undo log... Do not unplug the drive!' -ForegroundColor Yellow
& $VPy $planPy --root $target --dest $organized --execute
if ($LASTEXITCODE -ne 0) { throw 'Moving stopped with an error. The undo log is correct up to the last file moved.' }

# 5) Info page next to every program.
Write-Host ''
Write-Host '[5/5] Writing an info page next to every program...' -ForegroundColor Yellow
$desc = Join-Path $organized '_programs\descriptions.json'
& $VPy (Join-Path $PSScriptRoot 'programs.py') --root $target --dest $organized --write $desc --inv $inventory

Write-Host ''
Write-Host 'Sorting finished! Your files are now in:' -ForegroundColor Green
Write-Host $organized
Write-Host 'If you do not like the result, run 3-Undo.bat'
