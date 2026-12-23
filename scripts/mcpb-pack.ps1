#Requires -Version 5.1
# Shim -> canonical fleet pack script (fleet-mcpb-pack.ps1). Do not vendor logic here;
# fixes reach the whole fleet at once. See MCPB_PACKAGING_STANDARDS.md 2.2/2.2b.
param([string]$RepoRoot = (Split-Path -Parent $PSScriptRoot))
$fleet = Join-Path (Split-Path -Parent $RepoRoot) 'mcp-central-docs\scripts\fleet-mcpb-pack.ps1'
# config/ (watch lists) and docs/ (arxiv_help) are read at runtime; staged for the pack only.
$stage = @('config', 'docs') | ForEach-Object { Join-Path $RepoRoot "mcpb\$_" }
try {
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    Copy-Item "$RepoRoot\config\*.json" $stage[0] -Force
    $helpDocs = 'BOTBLOCK_ANTIPATTERN CODEHUNT FLEET_INTEGRATION INSTALL PUBLICATION_AUTH READLY_INTEGRATION TOOLS' -split ' '
    foreach ($n in $helpDocs) { Copy-Item "$RepoRoot\docs\$n.md" $stage[1] -Force }
    & $fleet -RepoRoot $RepoRoot
} finally { Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue }
