# One-time setup on a computer: Python environment, libraries, the photo model and the face models.
$ErrorActionPreference = 'Stop'
$Here = Split-Path $PSScriptRoot -Parent
$Venv = Join-Path $Here '.venv'
$VPy = Join-Path $Venv 'Scripts\python.exe'

Write-Host ''
Write-Host '=== 1-Setup: prepare this computer (only once) ===' -ForegroundColor Cyan
Write-Host ''

# Find a real Python (the Microsoft Store alias in WindowsApps is only a shortcut, not Python).
$python = $null
foreach ($name in 'py', 'python') {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike '*WindowsApps*') { $python = $cmd.Source; break }
}
if (-not $python) {
    Write-Host 'Python was not found on this computer.' -ForegroundColor Red
    Write-Host 'I will open the download page. Install it and tick the option: Add python.exe to PATH'
    Write-Host 'Then run 1-Setup.bat again.'
    Start-Process 'https://www.python.org/downloads/'
    exit 1
}
Write-Host "[1/6] Found Python: $(& $python --version)"

# A .venv copied from another computer or folder points at the wrong Python: rebuild it.
if ((Test-Path $VPy) -and -not (& $VPy -c "print(1)" 2>$null)) {
    Write-Host '      The existing environment was copied from another place and does not work here. Rebuilding it.'
    Remove-Item $Venv -Recurse -Force
}
if (-not (Test-Path $VPy)) {
    Write-Host '[2/6] Creating the private environment (.venv)...'
    & $python -m venv $Venv
} else {
    Write-Host '[2/6] The private environment (.venv) already exists.'
}
& $VPy -m pip install --upgrade pip -q

if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    Write-Host '[3/6] NVIDIA graphics card found. Downloading PyTorch for it (about 3GB, can take a while)...'
    $index = 'https://download.pytorch.org/whl/cu126'
} else {
    Write-Host '[3/6] No NVIDIA card. Downloading PyTorch for the processor (slower, but works)...'
    $index = 'https://download.pytorch.org/whl/cpu'
}
& $VPy -m pip install torch torchvision --index-url $index
if ($LASTEXITCODE -ne 0) { throw 'PyTorch install failed. Check the internet and try again.' }

Write-Host '[4/6] Installing the other libraries...'
& $VPy -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Library install failed. Check the internet and try again.' }

Write-Host '[5/6] Downloading the photo-sorting model (about 600MB, only once)...'
& $VPy (Join-Path $PSScriptRoot 'classify.py') --download
if ($LASTEXITCODE -ne 0) { throw 'Model download failed. Check the internet and try again.' }

Write-Host '[6/6] Downloading the face-recognition models (about 40MB, only once)...'
& $VPy (Join-Path $PSScriptRoot 'faces.py') --download
if ($LASTEXITCODE -ne 0) { throw 'Face model download failed. Check the internet and try again.' }

$gpu = & $VPy -c "import torch; print('NVIDIA: ' + torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')"
(Get-Item $Venv -Force).Attributes = 'Directory, Hidden'

Write-Host ''
Write-Host "Setup finished! Photo sorting will run on: $gpu" -ForegroundColor Green
Write-Host 'No internet needed from now on. Next step: 2-Organize.bat'
