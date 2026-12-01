$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$AppUrl = "http://127.0.0.1:8000"
$AppPort = 8000

function Get-ChromePath {
    $candidates = @()
    if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles "Google\Chrome\Application\chrome.exe") }
    if (${env:ProgramFiles(x86)}) { $candidates += (Join-Path ${env:ProgramFiles(x86)} "Google\Chrome\Application\chrome.exe") }
    if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA "Google\Chrome\Application\chrome.exe") }
    foreach ($Key in @(
            "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
            "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
        )) {
        try {
            $Entry = (Get-ItemProperty -Path $Key -ErrorAction Stop).'(default)'
            if ($Entry) { $candidates += $Entry }
        }
        catch { }
    }
    foreach ($Candidate in $candidates) {
        if ($Candidate -and (Test-Path $Candidate)) { return $Candidate }
    }
    return $null
}

function Test-PortInUse {
    param([int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $client.Connect("127.0.0.1", $Port)
        $client.Close()
        return $true
    }
    catch {
        $client.Dispose()
        return $false
    }
}

$ChromePath = Get-ChromePath

# Stop any previously running instance so updated code always takes effect.
$existing = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*uvicorn*app.main:app*" }
if ($existing) {
    Write-Host "Stopping previous server instance..." -ForegroundColor Yellow
    foreach ($proc in $existing) { Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue }
    for ($i = 0; $i -lt 20 -and (Test-PortInUse -Port $AppPort); $i++) { Start-Sleep -Milliseconds 250 }
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "Running first-time setup..."
    python -m venv (Join-Path $ProjectRoot ".venv")
}

& $VenvPython -m pip install --disable-pip-version-check -r (Join-Path $ProjectRoot "requirements.txt")

$JsRuntime = $null
foreach ($Exe in @("deno", "node", "bun", "qjs")) {
    if (Get-Command $Exe -ErrorAction SilentlyContinue) { $JsRuntime = $Exe; break }
}
if (-not $JsRuntime) {
    Write-Host "Warning: A JavaScript runtime (Node.js or Deno) is recommended for YouTube downloads." -ForegroundColor Yellow
    Write-Host "Without one, some streams may return HTTP 403. Node.js: https://nodejs.org" -ForegroundColor Yellow
}
else {
    Write-Host "JavaScript runtime detected: $JsRuntime" -ForegroundColor Green
}

# Automatically open the app in the browser (preferring Chrome) once ready.
Start-Job -ScriptBlock {
    param($Url, $Port, $Chrome)
    for ($i = 0; $i -lt 240; $i++) {
        $client = New-Object System.Net.Sockets.TcpClient
        try {
            $client.Connect("127.0.0.1", $Port)
            $client.Close()
            break
        }
        catch {
            $client.Dispose()
            Start-Sleep -Milliseconds 500
        }
    }
    if ($Chrome) {
        Start-Process -FilePath $Chrome -ArgumentList $Url
    }
    else {
        Start-Process $Url
    }
} -ArgumentList $AppUrl, $AppPort, $ChromePath | Out-Null

& $VenvPython -m uvicorn app.main:app --host 127.0.0.1 --port $AppPort



