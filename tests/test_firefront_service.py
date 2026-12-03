"""Firefront scan: window fetch, profile filtering, digest writer."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest

from arxiv_mcp.config import Settings
from arxiv_mcp.firefront_filter import EmbedCache, load_profile, score_papers
from arxiv_mcp.firefront_service import run_firefront_scan
from arxiv_mcp.services.papers import PaperSummary


def _fake_embed(texts: Sequence[str]) -> np.ndarray:
    """3-d bag of topics: [agents, vehicles, filler]. Deterministic, no model download."""
    out = []
    for t in texts:
        low = t.lower()
        out.append(
            [
                low.count("agent") + low.count("reasoning"),
                low.count("vehicle") + low.count("crash"),
                0.1,
            ]
        )
    return np.asarray(out, dtype=np.float32)


def _paper(pid: str, title: str, summary: str = "Abstract") -> PaperSummary:
    return PaperSummary(
        paper_id=pid,
        title=title,
        authors=["A"],
        summary=summary,
        categories=["cs.AI"],
        published="2026-12-02T00:00:00+00:00",
        updated=None,
        pdf_url=None,
        abs_url=f"https://arxiv.org/abs/{pid}",
        html_url=None,
    )


def _profile(tmp_path: Path, **extra) -> Settings:
    settings = Settings(data_dir=tmp_path)
    pdir = tmp_path / "firefront" / "profiles"
    pdir.mkdir(parents=True)
    data = {"interests": ["LLM agents and reasoning"], "exclude": ["vehicle crash simulation"], **extra}
    (pdir / "default.json").write_text(json.dumps(data), encoding="utf-8")
    return settings


@pytest.mark.asyncio
async def test_scan_filters_out_excluded_topics(tmp_path) -> None:
    settings = _profile(tmp_path)
    rows = [
        _paper("2612.00001", "Coding agents that reason", "agent agent reasoning"),
        _paper("2612.00002", "Crashtral: vehicle crash foundation model", "vehicle crash crash"),
        _paper("2612.00003", "Agents for GUI testing", "agent"),
    ]
    with patch("arxiv_mcp.firefront_service.papers.list_category_window", AsyncMock(return_value=rows)):
        result = await run_firefront_scan(
            "weekly", categories=["cs.AI"], days=7, settings=settings, embed=_fake_embed, min_score=0.1
        )

    ids = [p["paper_id"] for p in result["papers"]]
    assert "2612.00002" not in ids
    assert set(ids) == {"2612.00001", "2612.00003"}
    assert result["stats"]["unique"] == 3
    assert result["stats"]["excluded_by_profile"] == 1
    assert result["near_misses"][0]["paper_id"] == "2612.00002"
    digest = json.loads(Path(result["digest_path"]).read_text(encoding="utf-8"))
    assert digest["paper_count"] == 2
    assert digest["papers"][0]["score"] >= digest["papers"][1]["score"]


@pytest.mark.asyncio
async def test_scan_without_filter_returns_raw_window(tmp_path) -> None:
    rows = [_paper("2612.00002", "Crashtral: vehicle crash foundation model")]
    with patch("arxiv_mcp.firefront_service.papers.list_category_window", AsyncMock(return_value=rows)):
        result = await run_firefront_scan(
            "raw", categories=["cs.AI"], settings=Settings(data_dir=tmp_path), apply_filter=False
        )
    assert result["paper_count"] == 1
    assert result["stats"]["filter"] == "off"
    assert result["profile_path"] is None


@pytest.mark.asyncio
async def test_scan_dedupes_across_categories(tmp_path) -> None:
    settings = _profile(tmp_path)
    row = _paper("2612.00001", "Coding agents", "agent")
    with patch("arxiv_mcp.firefront_service.papers.list_category_window", AsyncMock(return_value=[row])):
        result = await run_firefront_scan(
            "dup", categories=["cs.AI", "cs.LG"], settings=settings, embed=_fake_embed, min_score=0.0
        )
    assert result["stats"]["fetched"] == 2
    assert result["stats"]["unique"] == 1


@pytest.mark.asyncio
async def test_queue_to_inbox_is_explicitly_unimplemented(tmp_path) -> None:
    settings = _profile(tmp_path)
    rows = [_paper("2612.00001", "Coding agents", "agent")]
    with (
        patch("arxiv_mcp.firefront_service.papers.list_category_window", AsyncMock(return_value=rows)),
        pytest.raises(NotImplementedError),
    ):
        await run_firefront_scan(
            "x", categories=["cs.AI"], settings=settings, embed=_fake_embed, min_score=0.0, queue_to_inbox=True
        )


def test_default_profile_is_written_on_first_use(tmp_path) -> None:
    prof = load_profile(Settings(data_dir=tmp_path))
    assert Path(prof["path"]).is_file()
    assert any("agents" in s for s in prof["interests"])
    assert any("crash" in s for s in prof["exclude"])


def test_profile_name_is_validated(tmp_path) -> None:
    with pytest.raises(ValueError):
        load_profile(Settings(data_dir=tmp_path), "../evil")
    with pytest.raises(FileNotFoundError):
        load_profile(Settings(data_dir=tmp_path), "missing")


def test_exclude_keywords_drop_paper(tmp_path) -> None:
    settings = _profile(tmp_path, exclude_keywords=["GUI"])
    prof = load_profile(settings)
    ranked = score_papers(
        [
            {"paper_id": "a", "title": "Agents for GUI testing", "summary": "agent"},
            {"paper_id": "b", "title": "Reasoning agents", "summary": "agent"},
        ],
        prof,
        embed=_fake_embed,
    )
    assert ranked[0]["paper_id"] == "b"
    assert ranked[-1]["excluded_by"] == "keyword:gui"
    assert ranked[-1]["score"] == -1.0


def test_embed_cache_avoids_reembedding(tmp_path) -> None:
    settings = _profile(tmp_path)
    prof = load_profile(settings)
    calls: list[int] = []

    def counting(texts: Sequence[str]) -> np.ndarray:
        calls.append(len(texts))
        return _fake_embed(texts)

    paper = [{"paper_id": "a", "title": "Agents", "summary": "agent"}]
    cache = EmbedCache(tmp_path / "c.sqlite", "fake")
    score_papers(paper, prof, embed=counting, cache=cache)
    first = list(calls)
    calls.clear()
    score_papers(paper, prof, embed=counting, cache=cache)
    cache.close()
    # first run: paper batch + interests + excludes; second run: only the two profile lists
    assert len(first) == 3
    assert len(calls) == 2
