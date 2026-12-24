# BUILD_LOG.md — arxiv-mcp NSIS Build Records

## Build 2026-12-23 (v0.7.1, release build)

**Status:** installer built. Packaged backend and all pages of the built app checked; CUA smoke result: see below.

### Failures on the way, and their fixes
- The first build used the fixed test port 11999, where gazebo-mcp's build was already listening. The check now
  takes a free port, uses a throwaway data folder and ends the whole process tree.
- NSIS could not find `mcp-clients.nsh`: the include now uses `${__FILEDIR__}`.
- "Target expects 1 parameters": the installer template was fetched for Tauri 2.13.1, but the build uses CLI 2.11.2.
  `build.ps1` passes the version of the CLI that builds.
- **The app window opened, but the backend never started.** `executable_dir()` returns nothing on Windows, so the
  start folder was empty and Windows refused to start the process. `backend-spawn.log` shows this for every earlier
  build. The backend now starts in the data folder, and start errors are written to the log.
- After the Fleet apps page every page looked offline: 217 health checks were queued in front of them. They stop now
  when the page is left.

### Checks
- 191 tests, ruff, Biome, tsc.
- Packaged backend (HTTP and stdio): 50 tools, 9 of them called for real, all help pages present, listens on
  127.0.0.1 only.
- Bundle: 50 tools from a clean unpack without the repo's environment.
- CUA smoke, first run: 11 of 12. The bridge check read the dark dashboard in colour and missed its text, although all
  screenshots show LIVE. The script reads greyscale now and looks for "Pipeline Healthy".
- CUA smoke, second run (2026-12-24): stopped in phase 3. The installer still used port 11236, the test already 11308
  (moved in `7fa62fd`, BUG-122). Rebuild after every port change, and compare the build time with `git log`.
- The same run replaced the user's own `arxiv-mcp` entry in Claude Code. `claude mcp get` hides entries blocked by
  `deniedMcpServers`, so the installer took the name for free. It now reads the owner from `~/.claude.json`.
- CUA smoke, third run (2026-12-24, rebuilt installer): 10 of 12, the script never found the window. Two hung programs
  on the PC made each pywinauto window lookup take 10 to 20 seconds. The script now asks Windows directly (4 ms), and a
  missing window or unread bridge fails its phase instead of passing.
- CUA smoke, fourth run (2026-12-24, same installer): 11 of 12, all 18 pages checked. Uninstalling worked, but the
  registry query through PowerShell ran into its 15 s limit. The script reads the registry directly now, fails when the
  app stays registered, and reads this app's own logs (it looked for pywinauto-mcp's before).
- CUA smoke, fifth run (2026-12-24 02:37, same installer, sha256 `6825b215673e...`): 12 of 12, all 18 pages looked at.
- First CI run after the push failed: ruff was only in the `dev` extra, and six browser tests did not match the pages.
  Five were outdated. One was a real fault: at the default window size the log bar covered the Help link. Fixed and
  rebuilt (2026-12-24, sha256 `d739c66c50fc...`, same backend); this installer needs its own smoke run.
- CUA smoke, sixth run (2026-12-24 03:05, installer `d739c66c50fc...`): 12 of 12, all 18 pages looked at. Released and
  listed in the MCP Registry the same night from `159579f`.
- `scripts/mcpb-pack.ps1` writes the bundle's checksum into `dist/install.ps1`. Going back to an earlier bundle means
  correcting that file too; the first upload had the wrong checksum and was replaced within minutes.
- Not tested: Calibre export, code-hunt and firefront scans, deep analysis with a language model.

## Build 2026-10-05 (v0.7.1)

**Status:** PASS (installer produced, sidecar smoke green)

### Audit fixes applied first (TAURI_PRODUCTION_PITFALLS Phase 1 A-J)
- Operator backend moved to dedicated fleet port **11236** (`arxiv-mcp-native` row claimed via `claim_ports.py`): `backend.rs` BACKEND_PORT, frontend prod `API_BASE`, `build.ps1` Step 0 gate, `cua-nsis-config.json`. Dev stack stays on 10770/10771 (side-by-side).
- `backend.rs`: runtime `ARXIV_MCP_DATA_DIR` now points at `%LOCALAPPDATA%\ai.fleet.arxiv-mcp` so upgrades never wipe the depot.
- `tauri.conf.json`: explicit CSP (`connect-src` 11236) replacing `csp: null`; NSIS `installerHooks` wired to `windows/hooks.nsh` + `installMode: currentUser`; version 0.7.1.
- `build.ps1` smoke: uses `ARXIV_MCP_PORT/HOST` (frozen exe ignores `MCP_PORT`) + polls `/api/health` up to 120s (155MB onefile cold start needs ~60s; single-shot false-failed).
- `build-sidecar.ps1`: venv-local `pyinstaller.exe` (was banned `uv run pyinstaller`).
- Spec: `joserfc` trio + `cachetools` hiddenimports (fastmcp 3.4.4); `run_server.py` eager `_datetime`.
- `.gitignore`: `native/resources|binaries/*.exe`, `cua-reports/`. CUA deps added (`pywinauto pillow pytesseract`); `just cua-nsis-test` recipe added.

### Artifacts
- `dist/arxiv-mcp-backend.exe` 155-163MB, `native/resources/` embedded + `.env.example`.
- `dist/arXiv MCP_0.7.1_x64-setup.exe` 164.9MB (staged from `native/target/release/bundle/nsis/`).
- Frozen sidecar answers `/api/health` 200 on any `ARXIV_MCP_PORT` (verified :11999).

### Cert Pipeline Status
| Gate | Status |
|------|--------|
| TypeScript lint | PASS |
| Frontend build | PASS (2205 modules, 7.3s) |
| PyInstaller backend | PASS (155MB, venv-local 6.22.2) |
| Frozen binary smoke test | PASS (`/api/health` 200) |
| Size gate (>= 5 MB) | PASS |
| NSIS build | PASS |
| CUA-NSIS smoke test | PENDING (next) |

### Residual (non-blocking, follow-up)
- `backend-status` Tauri event bridge not yet in frontend (HTTP poll only); dashboard uses `backend-status-dot` testid, standard wants `backend-dot`.
- One pre-existing `unused_mut` warning in `backend.rs` (`let mut child`).
- `mcpb/pack.ps1` Step 10 launch check fails when dev backend holds 10770 (environmental; manual unpack+launch on free port passes, incl. `/api/shutdown` orderly exit).

## Build 2026-06-25 (v0.7.0)

**Status:** In progress

### Changes
- Fixed `tauri.conf.json` resources: `.env` → `.env.example` (never bundle dev secrets)
- `build.ps1` step 0: API_BASE port verification against backend port 10770
- `build.ps1` step 2: PyInstaller now uses venv-local `pyinstaller.exe`, pre-cleans stale exe, adds >= 5MB size gate, adds frozen binary smoke test (Start-Process + 5s + HasExited check)
- `build.ps1` step 3: bundles `.env.example` instead of `.env`
- New `GET /api/v1/diagnostics` endpoint for CUA-NSIS compliance
- Dashboard: exponential backoff health poll [1,2,4,8,16]s + Zustand store for backend online/offline state
- Dashboard: `data-testid="backend-dot"` element replacing generic backend-status

### Cert Pipeline Status
| Gate | Status |
|------|--------|
| TypeScript lint | PENDING |
| Frontend build | PENDING |
| PyInstaller backend | PENDING |
| Frozen binary smoke test | PENDING |
| Size gate (>= 5 MB) | PENDING |
| NSIS build | PENDING |
| CUA-NSIS smoke test | PENDING |
