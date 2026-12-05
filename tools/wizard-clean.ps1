# Remove top-level folders (directly in the chosen place) that hold no file at any depth.
# A folder with even one file (desktop.ini included) is left exactly as it is, empty subfolders
# and all. Files are never touched. Undo recreates folders it needs.
$ErrorActionPreference = 'Stop'

Write-Host ''
Write-Host '=== 4-Clean-Empty-Folders: حذف المجلدات الفارغة فقط ===' -ForegroundColor Cyan
Write-Host ''
$target = (Read-Host 'اكتب حرف القرص أو مسار المجلد').Trim().Trim('"')
if ($target -match '^[A-Za-z]:?$') { $target = $target.Substring(0, 1).ToUpper() + ':\' }
if (-not $target -or -not (Test-Path -LiteralPath $target -PathType Container)) {
    Write-Host "لم أجد هذا المكان: $target" -ForegroundColor Red
    exit 1
}
$target = (Resolve-Path -LiteralPath $target).Path
if (Test-Path (Join-Path $target 'Windows\System32')) {
    Write-Host 'هذا قرص ويندوز. لن ألمسه.' -ForegroundColor Red
    exit 1
}

# The \\?\ form keeps names Windows would otherwise trim, such as a folder ending in a dot or space.
$target = '\\?\' + $target

$skipAtRoot = @('$RECYCLE.BIN', 'System Volume Information', 'Organized', 'FOUND.000')
$empty = New-Object System.Collections.Generic.List[string]
$guard = [System.IO.FileAttributes]::ReparsePoint -bor [System.IO.FileAttributes]::System

# Returns $true when $dir holds no files at any depth; adds its subfolders to $list children-first.
function Find-Empty([string] $dir, $list) {
    try {
        $files = [System.IO.Directory]::GetFiles($dir)
        $subs = [System.IO.Directory]::GetDirectories($dir)
    } catch { return $false }
    if ($files.Count -gt 0) { return $false }
    foreach ($s in $subs) {
        try { $attr = [System.IO.File]::GetAttributes($s) } catch { return $false }   # unreadable: keep
        if ($attr -band $guard) { return $false }
        if (-not (Find-Empty $s $list)) { return $false }
        $list.Add($s)
    }
    return $true
}

Write-Host 'أبحث عن المجلدات الفارغة تمامًا في أول المسار فقط...'
# Only the folders directly in $target are candidates.
$topCount = 0
foreach ($top in [System.IO.Directory]::GetDirectories($target)) {
    if ($skipAtRoot -contains [System.IO.Path]::GetFileName($top)) { continue }
    try { if ([System.IO.File]::GetAttributes($top) -band $guard) { continue } } catch { continue }
    $inner = New-Object System.Collections.Generic.List[string]
    if (Find-Empty $top $inner) {
        $empty.AddRange($inner)
        $empty.Add($top)
        $topCount++
    }
}

if ($empty.Count -eq 0) {
    Write-Host 'لا توجد مجلدات فارغة. كل شيء نظيف!' -ForegroundColor Green
    exit 0
}
Write-Host "وجدت $topCount مجلدًا في أول المسار فارغًا تمامًا (لا يوجد أي ملف داخله ولا داخل مجلداته)."
Write-Host 'المجلدات التي فيها ملف واحد على الأقل لن ألمسها أبدًا، ولا المجلدات الفارغة داخلها.'
$ok = (Read-Host 'اكتب YES لحذف هذه المجلدات الفارغة فقط').Trim()
if ($ok -cne 'YES') {
    Write-Host 'ألغيت. لم أحذف شيئًا.' -ForegroundColor Green
    exit 0
}
$removed = 0; $failed = 0
foreach ($d in $empty) {
    try {
        # Windows refuses to delete a read-only folder even when empty; clear the flag first.
        $attr = [System.IO.File]::GetAttributes($d)
        if ($attr -band [System.IO.FileAttributes]::ReadOnly) {
            [System.IO.File]::SetAttributes($d, $attr -band -bnot [System.IO.FileAttributes]::ReadOnly)
        }
        [System.IO.Directory]::Delete($d, $false); $removed++   # $false: refuses non-empty
    } catch { $failed++ }
}
Write-Host "حذفت $topCount مجلدًا فارغًا (مع $($removed - $topCount) مجلدًا فارغًا داخلها). لم أستطع حذف: $failed" -ForegroundColor Green
