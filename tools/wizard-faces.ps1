# Step-by-step: find the people you name in your photos and move their photos to Images\People\<Name>.
$ErrorActionPreference = 'Stop'
$Here = Split-Path $PSScriptRoot -Parent
$VPy = Join-Path $Here '.venv\Scripts\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
$facesPy = Join-Path $PSScriptRoot 'faces.py'

Write-Host ''
Write-Host '=== 5-Find-People: صور كل شخص في مجلده ===' -ForegroundColor Cyan
Write-Host 'كل شيء يعمل على هذا الجهاز بلا إنترنت. لا تُرسل أي صورة إلى أي مكان.'
Write-Host ''
if (-not (Test-Path $VPy) -or -not (Test-Path (Join-Path $Here '.models\face_recognition_sface_2021dec.onnx'))) {
    Write-Host 'الجهاز غير مجهّز بعد. شغّل 1-Setup.bat أولًا (مرة واحدة، يحتاج إنترنت).' -ForegroundColor Red
    exit 1
}
Write-Host 'أمثلة:  E   (يبحث في E:\Organized\Images\People)   أو   E:\Organized\Images   أو   D:\Photos'
$target = (Read-Host 'اكتب حرف القرص أو مسار المجلد الذي فيه الصور ثم اضغط Enter').Trim().Trim('"')
if ($target -match '^[A-Za-z]:?$') {
    $drive = $target.Substring(0, 1).ToUpper() + ':\'
    $people = Join-Path $drive 'Organized\Images\People'
    $target = if (Test-Path -LiteralPath $people -PathType Container) { $people } else { $drive }
}
if (-not $target -or -not (Test-Path -LiteralPath $target -PathType Container)) {
    Write-Host "لم أجد هذا المكان: $target" -ForegroundColor Red
    exit 1
}
$target = (Resolve-Path -LiteralPath $target).Path
$organized = Join-Path ([System.IO.Path]::GetPathRoot($target)) 'Organized'
if (-not (Test-Path -LiteralPath $organized -PathType Container)) { $organized = Join-Path $target 'Organized' }
Write-Host "سأبحث في: $target"
Write-Host "وصور كل شخص ستذهب إلى: $(Join-Path $organized 'Images\People\<الاسم>')"

# 1) Find faces (resumable; photos checked before are skipped).
Write-Host ''
Write-Host '[1/4] أبحث عن الوجوه في الصور... (لا يُنقل أي ملف)' -ForegroundColor Yellow
& $VPy -W ignore $facesPy --scan --root $target --dest $organized
if ($LASTEXITCODE -ne 0) { throw 'توقف البحث بسبب خطأ. شغّل الأداة مرة أخرى وسيكمل من حيث توقف.' }

# 2) You name the groups in the browser.
Write-Host ''
Write-Host '[2/4] سأفتح صفحة فيها مجموعات الوجوه المتشابهة.' -ForegroundColor Yellow
Write-Host '      اكتب اسم كل شخص تريده، واضغط على أي وجه خاطئ لاستبعاده، ثم اضغط «حفظ الأسماء».'
$opened = Get-Date
& $VPy -W ignore $facesPy --page --dest $organized
if ($LASTEXITCODE -ne 0) { throw 'فشل تجهيز الصفحة.' }
Write-Host '      ما تكتبه يُحفظ تلقائيًا. إذا أغلقت الصفحة فافتحها من جديد من هنا:'
Write-Host "      $(Join-Path $organized '_faces\names.html')"
Read-Host 'بعد الضغط على «حفظ الأسماء» ارجع هنا واضغط Enter'
$downloads = Join-Path $env:USERPROFILE 'Downloads'
$saved = Get-ChildItem -LiteralPath $downloads -Filter 'face-names*.csv' -ErrorAction SilentlyContinue |
         Where-Object LastWriteTime -gt $opened | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$namesPath = if ($saved) { $saved.FullName } else { '' }
if (-not $namesPath) {
    Write-Host 'لم أجد ملف الأسماء في مجلد التنزيلات.'
    $namesPath = (Read-Host 'إذا حفظته في مكان آخر اسحبه إلى هذه النافذة ثم اضغط Enter، أو اضغط Enter لاستعمال الأسماء السابقة فقط').Trim().Trim('"')
}
if ($namesPath) {
    & $VPy -W ignore $facesPy --names $namesPath --dest $organized
    if ($LASTEXITCODE -ne 0) { throw 'فشل حفظ الأسماء.' }
    Remove-Item -LiteralPath $namesPath -ErrorAction SilentlyContinue   # names now live on the drive
}

# 3) Plan: who goes where.
Write-Host ''
Write-Host 'صورة فيها أكثر من شخص مسمّى، أين تذهب؟'
Write-Host '  1) إلى مجلد الشخص صاحب أكبر وجه فيها فقط (لا تكرار)'
Write-Host '  2) الأصل لصاحب أكبر وجه، ونسخة في مجلد كل شخص آخر فيها (تأخذ مساحة إضافية)'
$mode = if ((Read-Host 'اكتب 1 أو 2 (اضغط Enter لاختيار 1)').Trim() -eq '2') { 'copy' } else { 'main' }
Write-Host ''
Write-Host '[3/4] أجهّز الخطة... (لا يُنقل شيء)' -ForegroundColor Yellow
& $VPy -W ignore $facesPy --plan --root $target --dest $organized --group $mode
if ($LASTEXITCODE -ne 0) { throw 'فشل تجهيز الخطة.' }

# 4) Confirm and move.
Write-Host ''
if ((Read-Host 'لبدء النقل اكتب YES بالأحرف الكبيرة. لأي شيء آخر سألغي').Trim() -cne 'YES') {
    Write-Host 'ألغيت. لم يُنقل أي ملف. الأسماء محفوظة للمرة القادمة.' -ForegroundColor Green
    exit 0
}
Write-Host '[4/4] أنقل الصور وأكتب سجل التراجع... لا تفصل القرص!' -ForegroundColor Yellow
& $VPy -W ignore $facesPy --execute --dest $organized
if ($LASTEXITCODE -ne 0) { throw 'توقف النقل بسبب خطأ. سجل التراجع صحيح حتى آخر صورة نُقلت.' }

Write-Host ''
Write-Host 'انتهى! صور كل شخص الآن في:' -ForegroundColor Green
Write-Host (Join-Path $organized 'Images\People')
Write-Host 'إذا لم يعجبك شيء شغّل 3-Undo.bat. ولإضافة أشخاص آخرين شغّل هذه الأداة مرة أخرى.'
