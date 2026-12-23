import sys, os
site_pkgs = os.path.abspath('.venv/Lib/site-packages')
if site_pkgs not in sys.path:
    sys.path.insert(0, site_pkgs)
# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import copy_metadata

# config/ and docs/ are read at runtime (watch lists, arxiv_help)
datas = [("src/arxiv_mcp", "arxiv_mcp"), ("config/*.json", "config")]
HELP_DOCS = "BOTBLOCK_ANTIPATTERN CODEHUNT FLEET_INTEGRATION INSTALL PUBLICATION_AUTH READLY_INTEGRATION TOOLS".split()
datas += [(f"docs/{n}.md", "docs") for n in HELP_DOCS]
for pkg in ("fastapi", "uvicorn", "pydantic", "starlette", "httpx"):
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass
# fastmcp metadata is stripped in the .dist-info loop below; the try/except
# in fastmcp/__init__.py falls back to "0.0.0" when metadata is missing.

a = Analysis(
    ["run_server.py"],
    pathex=["src"],
    binaries=[],

    datas=datas,
    hiddenimports=[

    "_datetime",
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.httptools_impl",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "arxiv_mcp.app",
        "arxiv_mcp.server",
        "cachetools",
        "joserfc",
        "joserfc.jwk",
        "joserfc.jwt",
    "_strptime",
],
    hookspath=[],

    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "torch",
        "torchvision",
        "torchaudio",
        "tensorboard",
    ],
    noarchive=True,
    optimize=0,
)
# The package folder is copied as data: leave editor backups and bytecode out.
a.datas = [d for d in a.datas if '.bak' not in d[0] and '__pycache__' not in d[0]]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],

    name="arxiv-mcp-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
