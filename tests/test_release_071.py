"""Faults found by calling the 0.7.1 tools against the real services."""

from __future__ import annotations

import inspect
import json
import runpy
import sys
from pathlib import Path

import pytest
from fastmcp import Client

from arxiv_mcp import __version__, config, help_content, server, wikipedia
from arxiv_mcp.config import Settings
from arxiv_mcp.services import corpus, papers, vector_rag
from arxiv_mcp.services.papers import build_query

ROOT = Path(__file__).resolve().parents[1]


def test_words_arxiv_does_not_index_are_left_out():
    # all:is matches nothing, so one stopword in an AND query emptied the result
    assert build_query("attention is all you need", None) == "all:attention AND all:all AND all:you AND all:need"


def test_only_stopwords_become_a_phrase():
    assert build_query("to be or not to be", None) == 'all:"to be or not to be"'


def test_latest_window_is_longer_than_arxivs_announcement_delay():
    for fn in (papers.list_category_latest, server.list_category_latest):
        assert inspect.signature(fn).parameters["hours"].default == 72


def test_wikipedia_gets_an_honest_user_agent():
    assert "Mozilla" not in wikipedia._HEADERS["User-Agent"]
    assert "arxiv-mcp" in wikipedia._HEADERS["User-Agent"]


def test_reindex_uses_the_stored_chunks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = Settings(data_dir=tmp_path, rag_enabled=False)
    stored = ["first section", "second section", "third section"]
    corpus.ingest_markdown("2501.00001", "T", "one text without headings", settings=settings, precomputed_chunks=stored)
    seen: dict[str, list[str]] = {}

    def fake_index(arxiv_id, title, chunks, *, settings=None):
        seen[arxiv_id] = list(chunks)
        return {"vector_indexed": True, "chunks": len(chunks)}

    monkeypatch.setattr(vector_rag, "rag_deps_available", lambda: True)
    monkeypatch.setattr(vector_rag, "_open_db", lambda _s: type("Db", (), {"drop_table": lambda self, _n: None})())
    monkeypatch.setattr(vector_rag, "index_paper_vectors", fake_index)
    assert vector_rag.reindex_all_vectors(settings)["chunks"] == 3
    assert seen == {"2501.00001": stored}


def test_packaged_copy_keeps_its_data_outside_the_program_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # a .mcpb folder is replaced on update and a one-file exe unpacks to Temp
    monkeypatch.setattr(config, "__file__", str(tmp_path / "bundle" / "src" / "arxiv_mcp" / "config.py"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    settings = Settings(data_dir=None, temp_dir=None, _env_file=None)
    assert settings.resolved_data_dir() == (tmp_path / "Roaming" / "ai.fleet.arxiv-mcp").resolve()


@pytest.mark.parametrize(("transport", "expected"), [("stdio", "--stdio"), ("", "--serve")])
def test_backend_exe_speaks_stdio_when_an_ai_app_starts_it(transport, expected, monkeypatch: pytest.MonkeyPatch):
    # the installer registers the exe with MCP_TRANSPORT=stdio and no arguments
    monkeypatch.setenv("MCP_TRANSPORT", transport)
    monkeypatch.setattr(sys, "argv", ["arxiv-mcp-backend.exe"])
    monkeypatch.setattr("arxiv_mcp.__main__.main", lambda: None)
    runpy.run_path(str(ROOT / "run_server.py"), run_name="__main__")
    assert sys.argv[1:] == [expected]


@pytest.mark.parametrize("rel", ["arxiv-mcp-backend.spec", "scripts/mcpb-pack.ps1"])
def test_help_pages_are_packed(rel):
    packed = (ROOT / rel).read_text(encoding="utf-8")
    for doc in {t.split("#")[0] for t in help_content._TOPICS.values() if t != "overview"}:
        assert doc.removesuffix(".md") in packed, f"{doc} is missing from {rel}"
        assert (ROOT / "docs" / doc).is_file()


async def test_bundle_lists_the_live_tools():
    async with Client(server.mcp) as client:
        live = {t.name for t in await client.list_tools()}
    listed = {t["name"] for t in json.loads((ROOT / "mcpb" / "manifest.json").read_text(encoding="utf-8"))["tools"]}
    assert listed == live
    assert "arxiv_help" in live  # registered last, and skipped without an error if app.py cannot be imported


def test_versions_agree():
    assert server.mcp.version == __version__
    for rel in ("pyproject.toml", "mcpb/pyproject.toml"):
        assert f'version = "{__version__}"' in (ROOT / rel).read_text(encoding="utf-8")
    for rel in ("mcpb/manifest.json", "manifest.json", "glama.json", "native/tauri.conf.json"):
        assert json.loads((ROOT / rel).read_text(encoding="utf-8"))["version"] == __version__
