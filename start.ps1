$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Ilk kurulum yapiliyor..."
    python -m venv (Join-Path $ProjectRoot ".venv")
}

& $VenvPython -m pip install --disable-pip-version-check -r (Join-Path $ProjectRoot "requirements.txt")

$JsRuntime = $null
foreach ($Exe in @("deno", "node", "bun", "qjs")) {
    if (Get-Command $Exe -ErrorAction SilentlyContinue) { $JsRuntime = $Exe; break }
}
if (-not $JsRuntime) {
    Write-Host "Uyari: YouTube indirmeleri icin bir JavaScript calisma zamani (Node.js veya Deno) gerekir." -ForegroundColor Yellow
    Write-Host "Aksi halde bazi videolar 403 hatasi verebilir. Node.js: https://nodejs.org" -ForegroundColor Yellow
}
else {
    Write-Host "JavaScript calisma zamani bulundu: $JsRuntime" -ForegroundColor Green
}

& $VenvPython -m uvicorn app.main:app --host 127.0.0.1 --port 8000

