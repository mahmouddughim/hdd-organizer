# Step-by-step: find the people you name in your photos and move their photos to Images\People\<Name>.
$ErrorActionPreference = 'Stop'
$Here = Split-Path $PSScriptRoot -Parent
$VPy = Join-Path $Here '.venv\Scripts\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
$facesPy = Join-Path $PSScriptRoot 'faces.py'

Write-Host ''
Write-Host '=== 5-Find-People: a folder of photos for each person ===' -ForegroundColor Cyan
Write-Host 'Everything runs on this computer without internet. No photo is sent anywhere.'
Write-Host ''
if (-not (Test-Path $VPy) -or -not (Test-Path (Join-Path $Here '.models\face_recognition_sface_2021dec.onnx'))) {
    Write-Host 'This computer is not set up yet. Run 1-Setup.bat first (once, needs internet).' -ForegroundColor Red
    exit 1
}
Write-Host 'Examples:  E   (searches E:\Organized\Images\People)   or   E:\Organized\Images   or   D:\Photos'
$target = (Read-Host 'Type the drive letter or the photo folder path, then press Enter').Trim().Trim('"')
if ($target -match '^[A-Za-z]:?$') {
    $drive = $target.Substring(0, 1).ToUpper() + ':\'
    $people = Join-Path $drive 'Organized\Images\People'
    $target = if (Test-Path -LiteralPath $people -PathType Container) { $people } else { $drive }
}
if (-not $target -or -not (Test-Path -LiteralPath $target -PathType Container)) {
    Write-Host "I can't find this location: $target" -ForegroundColor Red
    exit 1
}
$target = (Resolve-Path -LiteralPath $target).Path
$organized = Join-Path ([System.IO.Path]::GetPathRoot($target)) 'Organized'
if (-not (Test-Path -LiteralPath $organized -PathType Container)) { $organized = Join-Path $target 'Organized' }
Write-Host "I will search in: $target"
Write-Host "Each person's photos will go to: $(Join-Path $organized 'Images\People\<name>')"

# 1) Find faces (resumable; photos checked before are skipped).
Write-Host ''
Write-Host '[1/4] Looking for faces in the photos... (no file is moved)' -ForegroundColor Yellow
& $VPy -W ignore $facesPy --scan --root $target --dest $organized
if ($LASTEXITCODE -ne 0) { throw 'The search stopped with an error. Run the tool again and it continues where it stopped.' }

# 2) You name the groups in the browser.
Write-Host ''
Write-Host '[2/4] Opening a page with groups of similar faces.' -ForegroundColor Yellow
Write-Host '      Type a name for each person you want, click any wrong face to exclude it, then press the blue save button.'
$opened = Get-Date
& $VPy -W ignore $facesPy --page --dest $organized
if ($LASTEXITCODE -ne 0) { throw 'Could not build the page.' }
Write-Host '      What you type is saved automatically. If you close the page, open it again from here:'
Write-Host "      $(Join-Path $organized '_faces\names.html')"
Read-Host 'After pressing the save button on the page, come back here and press Enter'
$downloads = Join-Path $env:USERPROFILE 'Downloads'
$saved = Get-ChildItem -LiteralPath $downloads -Filter 'face-names*.csv' -ErrorAction SilentlyContinue |
         Where-Object LastWriteTime -gt $opened | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$namesPath = if ($saved) { $saved.FullName } else { '' }
if (-not $namesPath) {
    Write-Host 'I did not find the names file in your Downloads folder.'
    $namesPath = (Read-Host 'If you saved it elsewhere, drag it into this window and press Enter. Or just press Enter to use the earlier names only').Trim().Trim('"')
}
if ($namesPath) {
    & $VPy -W ignore $facesPy --names $namesPath --dest $organized
    if ($LASTEXITCODE -ne 0) { throw 'Could not save the names.' }
    Remove-Item -LiteralPath $namesPath -ErrorAction SilentlyContinue   # names now live on the drive
}

# 3) Plan: who goes where.
Write-Host ''
Write-Host 'Where should a photo with more than one named person go?'
Write-Host '  1) Only to the folder of the person with the biggest face (no duplicates)'
Write-Host '  2) Original to the biggest face, plus a copy in every other person''s folder (uses more space)'
$mode = if ((Read-Host 'Type 1 or 2 (Enter means 1)').Trim() -eq '2') { 'copy' } else { 'main' }
Write-Host ''
Write-Host 'Also set aside the people you did NOT name, in Images\People\_Unknown (one folder per person)?'
Write-Host 'Photos without a face are not touched.'
$unknown = (Read-Host 'Type Y for yes or N for no').Trim().ToUpper() -eq 'Y'
Write-Host ''
Write-Host '[3/4] Preparing the plan... (nothing is moved)' -ForegroundColor Yellow
$planArgs = @('--plan', '--root', $target, '--dest', $organized, '--group', $mode)
if ($unknown) { $planArgs += '--unknown' }
& $VPy -W ignore $facesPy @planArgs
if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the plan.' }

# 4) Confirm and move.
Write-Host ''
if ((Read-Host 'Type YES (capital letters) to start moving. Anything else cancels').Trim() -cne 'YES') {
    Write-Host 'Cancelled. No file was moved. The names are kept for next time.' -ForegroundColor Green
    exit 0
}
Write-Host '[4/4] Moving photos and writing the undo log... Do not unplug the drive!' -ForegroundColor Yellow
& $VPy -W ignore $facesPy --execute --dest $organized
if ($LASTEXITCODE -ne 0) { throw 'Moving stopped with an error. The undo log is correct up to the last photo moved.' }

Write-Host ''
Write-Host 'Done! Each person''s photos are now in:' -ForegroundColor Green
Write-Host (Join-Path $organized 'Images\People')
Write-Host 'If you do not like something, run 3-Undo.bat. To add more people, run this tool again.'
