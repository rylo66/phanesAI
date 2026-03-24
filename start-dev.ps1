# start-dev.ps1
# Run from project root:
#   .\start-dev.ps1

Set-Location $PSScriptRoot
$ErrorActionPreference = "Stop"

function Fail($msg) {
    Write-Host ""
    Write-Host "ERROR: $msg" -ForegroundColor Red
    Write-Host ""
    exit 1
}

function Info($msg) {
    Write-Host ">> $msg" -ForegroundColor Cyan
}

function Good($msg) {
    Write-Host "OK: $msg" -ForegroundColor Green
}

function WarnMsg($msg) {
    Write-Host "WARN: $msg" -ForegroundColor Yellow
}

function Require-Command($name, $hint) {
    if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
        Fail "'$name' not found. $hint"
    }
}

function Test-OllamaServer {
    try {
        Invoke-RestMethod -Method Get -Uri "http://localhost:11434/api/tags" -TimeoutSec 2 | Out-Null
        return $true
    } catch {
        return $false
    }
}

function Ensure-OllamaModel($modelName) {
    try {
        $modelsOutput = & ollama list 2>&1

        if ($LASTEXITCODE -ne 0) {
            WarnMsg "Could not check Ollama models right now."
            return
        }

        if ($modelsOutput -match [regex]::Escape($modelName)) {
            Good "Ollama model found: $modelName"
            return
        }

        Info "Ollama model '$modelName' not found locally. Downloading..."
        & ollama pull $modelName

        if ($LASTEXITCODE -eq 0) {
            Good "Ollama model ready: $modelName"
        } else {
            WarnMsg "Failed to download Ollama model: $modelName"
        }
    } catch {
        WarnMsg "Could not verify or download Ollama model: $modelName"
    }
}

function Get-PythonCommand {
    if (Get-Command "python" -ErrorAction SilentlyContinue) {
        try {
            $versionText = & python --version 2>&1
            if ($LASTEXITCODE -eq 0 -and $versionText -match "^Python (\d+)\.(\d+)\.(\d+)") {
                return @{
                    Command = "python"
                    VersionText = $versionText
                    Major = [int]$Matches[1]
                    Minor = [int]$Matches[2]
                    Patch = [int]$Matches[3]
                }
            }
        } catch {}
    }

    if (Get-Command "py" -ErrorAction SilentlyContinue) {
        try {
            $versionText = & py --version 2>&1
            if ($LASTEXITCODE -eq 0 -and $versionText -match "^Python (\d+)\.(\d+)\.(\d+)") {
                return @{
                    Command = "py"
                    VersionText = $versionText
                    Major = [int]$Matches[1]
                    Minor = [int]$Matches[2]
                    Patch = [int]$Matches[3]
                }
            }
        } catch {}
    }

    return $null
}

function Test-PythonVersionSupported($major, $minor) {
    return ($major -gt 3) -or ($major -eq 3 -and $minor -ge 13)
}

Write-Host ""
Write-Host "===================================" -ForegroundColor Cyan
Write-Host " Starting Phanes Dev Environment" -ForegroundColor Cyan
Write-Host "===================================" -ForegroundColor Cyan
Write-Host ""

# -----------------------------
# Basic checks
# -----------------------------
Require-Command "npm" "Install Node.js and npm and add them to PATH."

$pythonInfo = Get-PythonCommand
if (-not $pythonInfo) {
    Fail "Python 3.13 or newer is required. Install Python and make sure either 'python' or 'py' works in this terminal."
}

Write-Host "Python version: $($pythonInfo.VersionText)" -ForegroundColor White
Write-Host "Python command: $($pythonInfo.Command)" -ForegroundColor White

if (-not (Test-PythonVersionSupported $pythonInfo.Major $pythonInfo.Minor)) {
    Fail "Python 3.13 or newer is required. Current version: $($pythonInfo.VersionText)"
}

$pythonCmd = $pythonInfo.Command

Good "Python 3.13+ found"
Good "npm found"

# -----------------------------
# Ollama install check only
# -----------------------------
if (-not (Get-Command "ollama" -ErrorAction SilentlyContinue)) {
    Info "Ollama not found. Installing with winget..."

    if (-not (Get-Command "winget" -ErrorAction SilentlyContinue)) {
        Fail "Ollama is missing and winget is not available. Install Ollama manually, then rerun this script."
    }

    winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements

    $ollamaInstallDir = Join-Path $env:LOCALAPPDATA "Programs\Ollama"
    if (Test-Path $ollamaInstallDir) {
        $env:Path += ";$ollamaInstallDir"
    }

    if (-not (Get-Command "ollama" -ErrorAction SilentlyContinue)) {
        Fail "Ollama installed, but this terminal cannot see it yet. Open a new terminal and rerun the script."
    }
}

Good "Ollama installed"

if (Test-OllamaServer) {
    Good "Ollama server is running"
    Ensure-OllamaModel "llama3.1:latest"
    Ensure-OllamaModel "qwen3:8b"
} else {
    WarnMsg "Ollama server is NOT running right now."
    WarnMsg "The app will open, but AI requests will fail until Ollama is running."
    WarnMsg "Start Ollama manually in another terminal with:"
    WarnMsg "  ollama run llama3.1:latest"
}

# -----------------------------
# Backend setup
# -----------------------------
$backendDir = Join-Path $PSScriptRoot "backend"
if (-not (Test-Path $backendDir)) {
    Fail "Backend folder not found: $backendDir"
}

Info "Setting up backend..."
Set-Location $backendDir

$venvDir = Join-Path $backendDir ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

$rebuildVenv = $false

if (-not (Test-Path $venvPython)) {
    $rebuildVenv = $true
} else {
    try {
        $venvVersion = & $venvPython --version 2>&1
        Write-Host "Existing backend venv python: $venvVersion" -ForegroundColor White

        if ($venvVersion -match "^Python (\d+)\.(\d+)\.(\d+)") {
            $venvMajor = [int]$Matches[1]
            $venvMinor = [int]$Matches[2]

            if (-not (Test-PythonVersionSupported $venvMajor $venvMinor)) {
                WarnMsg "Existing .venv is older than Python 3.13. Rebuilding it..."
                $rebuildVenv = $true
            }
        } else {
            WarnMsg "Could not determine existing .venv Python version. Rebuilding it..."
            $rebuildVenv = $true
        }
    } catch {
        $rebuildVenv = $true
    }
}

if ($rebuildVenv) {
    if (Test-Path $venvDir) {
        Info "Removing old backend .venv..."
        Remove-Item -Recurse -Force $venvDir
    }

    Info "Creating backend virtual environment with Python 3.13+..."

    if ($pythonCmd -eq "py") {
        & py -m venv .venv
    } else {
        & python -m venv .venv
    }

    if ($LASTEXITCODE -ne 0) {
        Fail "Failed to create backend virtual environment."
    }
}

if (-not (Test-Path $venvPython)) {
    Fail "Backend virtual environment was not created successfully."
}

Good "Backend virtual environment ready"

Info "Upgrading pip..."
& $venvPython -m pip install --upgrade pip

if (Test-Path (Join-Path $backendDir "requirements.txt")) {
    Info "Installing backend requirements..."
    & $venvPython -m pip install -r requirements.txt
} else {
    WarnMsg "backend\requirements.txt not found. Skipping requirements install."
}

Info "Ensuring backend core packages..."
& $venvPython -m pip install fastapi uvicorn httpx pydantic

try {
    & $venvPython -m uvicorn --version | Out-Null
    Good "uvicorn available in backend .venv"
} catch {
    Fail "uvicorn is not available in backend .venv."
}

# -----------------------------
# Frontend setup
# -----------------------------
$frontendDir = Join-Path $PSScriptRoot "frontend"
if (-not (Test-Path $frontendDir)) {
    Fail "Frontend folder not found: $frontendDir"
}

Info "Setting up frontend..."
Set-Location $frontendDir

if (-not (Test-Path (Join-Path $frontendDir "package.json"))) {
    Fail "frontend\package.json not found."
}

Info "Installing frontend dependencies..."
npm install

if (-not (Test-Path (Join-Path $frontendDir "node_modules"))) {
    Fail "frontend node_modules was not created successfully."
}

Good "Frontend dependencies installed"

# -----------------------------
# Start backend
# -----------------------------
Info "Starting backend..."
$backendCmd = "cd `"$backendDir`"; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload --reload-dir app"
Start-Process powershell.exe -ArgumentList "-NoExit", "-Command", $backendCmd

Start-Sleep -Seconds 4

# -----------------------------
# Start frontend
# -----------------------------
Info "Starting frontend..."
$frontendCmd = "cd `"$frontendDir`"; npm run dev"
Start-Process powershell.exe -ArgumentList "-NoExit", "-Command", $frontendCmd

Start-Sleep -Seconds 6

# -----------------------------
# Open browser
# -----------------------------
Info "Opening browser..."
Start-Process "http://localhost:3000"

Write-Host ""
Write-Host "===================================" -ForegroundColor Green
Write-Host " Phanes started" -ForegroundColor Green
Write-Host "===================================" -ForegroundColor Green
Write-Host ""
Write-Host "Frontend: http://localhost:3000" -ForegroundColor White
Write-Host "Backend:  http://localhost:8001/health" -ForegroundColor White
Write-Host ""
Write-Host "If AI requests fail, start Ollama manually in a separate terminal:" -ForegroundColor Yellow