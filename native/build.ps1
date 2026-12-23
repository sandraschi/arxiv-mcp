$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$RepoName = Split-Path -Leaf $Root
$Triple = "x86_64-pc-windows-msvc"
$ResourceDir = "$PSScriptRoot\resources"
$DevDir = "$PSScriptRoot\binaries"
New-Item -ItemType Directory -Force -Path $ResourceDir, $DevDir | Out-Null
# Operator backend port (fleet registry arxiv-mcp-native backend). NEVER the dev
# backend port 10770: the installed app must run side-by-side with start.ps1.
$BackendPort = 11236

Write-Host "=== ${RepoName} Tauri Release Build ===" -ForegroundColor Cyan

# Step 0: Verify API_BASE matches backend port (catches "Failed to fetch" before Tauri build)
$apiFile = Join-Path $Root "web_sota\src\api\client.ts"
if (Test-Path $apiFile) {
    $apiContent = Get-Content $apiFile -Raw
    if ($apiContent -match "127.0.0.1:(\d+)") {
        $apiPort = [int]$Matches[1]
        if ($apiPort -ne $BackendPort) {
            throw "API_BASE in $apiFile points to port $apiPort but backend serves on $BackendPort. Fix before building - dev proxy masks this, prod will FAIL."
        }
        Write-Host "  API_BASE port: $apiPort (matches backend) $([char]0x2713)" -ForegroundColor Green
    }
}

# Step 1: TypeScript lint gate + frontend build
$frontendDirs = @("web_sota", "webapp/frontend", "webapp")
foreach ($dir in $frontendDirs) {
    $frontend = Join-Path $Root $dir
    if (Test-Path "$frontend\package.json") {
        Write-Host "-> [1/5] Building frontend ($dir)..." -ForegroundColor Yellow
        Push-Location $frontend
        npm ci --silent 2>$null
        if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }

        Write-Host "  tsc --noEmit..." -ForegroundColor Gray
        $tscOut = npx tsc --noEmit 2>&1
        $tscExit = $LASTEXITCODE
        if ($tscExit -ne 0) {
            Write-Host "  TypeScript compilation FAILED - fix errors before building NSIS" -ForegroundColor Red
            Write-Host $tscOut
            throw "TypeScript compilation failed - fix all errors before building NSIS installer"
        }

        npm run build
        if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
        Pop-Location
        break
    }
}

# Step 2: PyInstaller backend (onefile)
Write-Host "-> [2/5] PyInstaller backend..." -ForegroundColor Yellow
$specFile = "$Root\${RepoName}-backend.spec"
if (Test-Path $specFile) {
    Push-Location $Root
    # Patch fastmcp to not crash on missing metadata (dist-info stripped below)
    $fm = "$Root\.venv\Lib\site-packages\fastmcp\__init__.py"
    if (Test-Path $fm) {
        $c = Get-Content $fm -Raw
        if ($c -match 'except PackageNotFoundError:\s+    __version__ = _version\("fastmcp"\)') {
            $c = $c -replace 'except PackageNotFoundError:\s+    __version__ = _version\("fastmcp"\)', 'except PackageNotFoundError:
    try:
        __version__ = _version("fastmcp")
    except PackageNotFoundError:
        __version__ = "0.0.0"'
            Set-Content $fm -Value $c -Encoding utf8
            Write-Host "  Patched fastmcp metadata fallback" -ForegroundColor Yellow
        }
    }
    # Ensure pyinstaller runs in the project venv
    $pyiExe = "$Root\.venv\Scripts\pyinstaller.exe"
    if (-not (Test-Path $pyiExe)) {
        Write-Host "  Installing pyinstaller in project venv..." -ForegroundColor Yellow
        uv add --dev pyinstaller
    }
    # Pre-clean stale exe to avoid PermissionError on rebuild
    Remove-Item "$Root\dist\${RepoName}-backend.exe" -Force -ErrorAction SilentlyContinue
    & $pyiExe "$specFile" --clean --noconfirm
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

    # Gate: size check - a real onefile PyInstaller binary is >= 5 MB
    $frozenExe = "$Root\dist\${RepoName}-backend.exe"
    $sizeMB = (Get-Item $frozenExe).Length / 1MB
    if ($sizeMB -lt 5) {
        throw "Backend exe is only $([math]::Round($sizeMB, 1)) MB at $frozenExe - PyInstaller produced an empty/broken binary. Check run_server.py exists and the spec pathex resolves imports."
    }
    Write-Host "  Frozen exe size: $([math]::Round($sizeMB, 1)) MB" -ForegroundColor Green

    # Gate: smoke-test the frozen binary (catches ALL import crashes generically).
    # The frozen backend reads ARXIV_MCP_PORT/HOST (same env the Tauri spawn
    # uses) - MCP_PORT is NOT honored, so set the ARXIV_ vars here.
    Write-Host "  Smoke-testing frozen binary..." -ForegroundColor Yellow
    # A free port: with a fixed one, another repo's build answered in our place.
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start(); $testPort = $listener.LocalEndpoint.Port; $listener.Stop()
    $oldData = $env:ARXIV_MCP_DATA_DIR
    $env:ARXIV_MCP_DATA_DIR = Join-Path $env:TEMP 'arxiv-mcp-build-smoke'
    $oldPort = $env:ARXIV_MCP_PORT
    $oldHost = $env:ARXIV_MCP_HOST
    $env:ARXIV_MCP_PORT = "$testPort"
    $env:ARXIV_MCP_HOST = "127.0.0.1"
    $testProc = Start-Process -FilePath $frozenExe -NoNewWindow -PassThru -RedirectStandardError "$Root\dist\pyi-crash.log"
    # Cold start of a 150MB onefile (unpack + pandas/pyarrow/onnx imports) can
    # take 60s+ - poll /api/health instead of a single shot after N seconds.
    $healthy = $false
    for ($i = 0; $i -lt 24; $i++) {
        Start-Sleep -Seconds 5
        if ($testProc.HasExited) { break }
        try {
            $probe = Invoke-WebRequest "http://127.0.0.1:$testPort/api/health" -UseBasicParsing -TimeoutSec 5
            if ($probe.StatusCode -eq 200) { $healthy = $true; break }
        } catch { }
    }
    $env:ARXIV_MCP_PORT = $oldPort
    $env:ARXIV_MCP_HOST = $oldHost
    if ($testProc.HasExited) {
        $crash = Get-Content "$Root\dist\pyi-crash.log" -Raw
        throw "Frozen binary crashed on launch (exit $($testProc.ExitCode)):`n$crash"
    }
    if (-not $healthy) {
        $crash = Get-Content "$Root\dist\pyi-crash.log" -Raw -ErrorAction SilentlyContinue
        taskkill.exe /F /T /PID $testProc.Id | Out-Null; $testProc.Dispose()
        throw "Frozen binary alive but /api/health unreachable on :$testPort after 120s - $_`n$crash"
    }
    Write-Host "  Frozen backend answers /api/health on :$testPort" -ForegroundColor Gray
    taskkill.exe /F /T /PID $testProc.Id | Out-Null; $testProc.Dispose()
    Remove-Item "$Root\dist\pyi-crash.log" -Force -ErrorAction SilentlyContinue

    # The installer registers this exe in AI apps with MCP_TRANSPORT=stdio and no arguments.
    Write-Host "  Smoke-testing frozen binary (stdio MCP handshake)..." -ForegroundColor Yellow
    $oldTransport = $env:MCP_TRANSPORT; $oldApi = $env:ARXIV_MCP_API_URL
    $env:MCP_TRANSPORT = 'stdio'
    $env:ARXIV_MCP_API_URL = 'http://127.0.0.1:9/mcp'  # do not proxy to a running arxiv-mcp
    & "$Root\.venv\Scripts\python.exe" "$Root\scripts\smoke_stdio.py" $frozenExe
    $stdioExit = $LASTEXITCODE
    $env:MCP_TRANSPORT = $oldTransport; $env:ARXIV_MCP_API_URL = $oldApi; $env:ARXIV_MCP_DATA_DIR = $oldData
    if ($stdioExit -ne 0) { throw "Frozen binary failed the stdio MCP handshake" }
    Write-Host "  Frozen binary smoke test PASSED" -ForegroundColor Green
    Pop-Location
} else {
    Write-Host "  WARNING: spec file not found at $specFile - using existing backend exe if present" -ForegroundColor DarkYellow
}

# Step 3: Embed in Tauri resources (+ dev fallback)
Write-Host "-> [3/5] Embedding backend..." -ForegroundColor Yellow
$src = "$Root\dist\${RepoName}-backend.exe"
if (-not (Test-Path $src)) { throw "Backend exe not found at $src - PyInstaller step failed" }
Copy-Item $src "$ResourceDir\${RepoName}-backend.exe" -Force
Copy-Item $src "$DevDir\${RepoName}-backend-$Triple.exe" -Force
Write-Host "  Backend exe: $((Get-Item $src).Length / 1MB) MB"

# Bundle .env.example (NOT .env - dev .env has personal API keys)
$envExample = "$Root\.env.example"
if (Test-Path $envExample) {
    Copy-Item $envExample "$ResourceDir\.env.example" -Force
    Write-Host "  Bundled .env.example ($((Get-Item $envExample).Length) bytes)" -ForegroundColor Green
} else {
    Write-Host "  WARNING: .env.example not found at repo root" -ForegroundColor DarkYellow
}

Push-Location $PSScriptRoot
$cliVersion = ((npx @tauri-apps/cli --version) -split ' ')[-1]  # the CLI that builds; its template must match
Pop-Location
# Installer template with the "Register in AI tools" page. Without it the installer registers without asking.
& "$(Split-Path -Parent $Root)\mcp-central-docs\scripts\patch-nsis-template.ps1" -OutFile "$PSScriptRoot\windows\installer.nsi" -CliVersion $cliVersion

# Step 4: Single NSIS installer
Write-Host "-> [4/5] Tauri NSIS bundle..." -ForegroundColor Yellow
Push-Location $PSScriptRoot
$env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"
npx @tauri-apps/cli build --bundles nsis
if ($LASTEXITCODE -ne 0) { throw "Tauri build failed with exit code $LASTEXITCODE" }
Pop-Location

# Stage to repo dist/
$distDir = Join-Path $Root "dist"
New-Item -ItemType Directory -Force -Path $distDir | Out-Null
$nsisDir = "$PSScriptRoot\target\release\bundle\nsis"
$version = (Get-Content "$PSScriptRoot\tauri.conf.json" -Raw | ConvertFrom-Json).version
Copy-Item "$nsisDir\*_${version}_x64-setup.exe" "$distDir\${RepoName}-${version}-setup.exe" -Force
$strayExe = "$PSScriptRoot\target\release\${RepoName}-backend.exe"
if (Test-Path $strayExe) { Remove-Item $strayExe -Force; Write-Host "  Cleaned stray: $strayExe" -ForegroundColor DarkGray }
Write-Host "=== Build complete ===" -ForegroundColor Green
Write-Host "Ship: $distDir\${RepoName}-${version}-setup.exe"
