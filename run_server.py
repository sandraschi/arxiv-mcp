"""Entry point for PyInstaller-bundled arxiv-mcp backend."""

import _datetime  # noqa: F401  (stdlib C ext PyInstaller misses; blender-mcp #5)
import _strptime  # noqa: F401
import os
import sys

sys.path.insert(0, ".")

from arxiv_mcp.__main__ import main

if __name__ == "__main__":
    # The installer registers this exe in AI apps with MCP_TRANSPORT=stdio and no arguments.
    if len(sys.argv) == 1:
        sys.argv.append("--stdio" if os.environ.get("MCP_TRANSPORT", "").lower() == "stdio" else "--serve")
    main()
