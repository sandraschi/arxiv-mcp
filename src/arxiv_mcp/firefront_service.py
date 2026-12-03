"""Firefront scan: discover recent papers, filter by interest profile, optional depot ingest + digest file."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from arxiv_mcp.config import Settings, load_settings
from arxiv_mcp.depot_service import ingest_paper_with_fallback
from arxiv_mcp.firefront_filter import (
    BGE_QUERY_PREFIX,
    EmbedCache,
    EmbedFn,
    default_embed_fn,
    load_profile,
    score_papers,
)
from arxiv_mcp.services import papers

NEAR_MISS_COUNT = 10


async def run_firefront_scan(
    topic: str,
    *,
    categories: list[str] | None = None,
    days: int = 7,
    limit_per_category: int = 1500,
    ingest_top_n: int = 0,
    profile: str = "default",
    max_results: int = 40,
    min_score: float = 0.15,
    apply_filter: bool = True,
    queue_to_inbox: bool = False,
    settings: Settings | None = None,
    embed: EmbedFn | None = None,
) -> dict[str, Any]:
    """Collect every paper of the last ``days`` per category, rank by interest profile, write digest JSON.

    With ``apply_filter=True`` (default) papers are scored against the firefront
    profile (see :mod:`arxiv_mcp.firefront_filter`) and only those with
    ``score >= min_score`` are kept, best first, capped at ``max_results``. The
    digest also lists the next ``NEAR_MISS_COUNT`` papers below the cut for
    tuning the profile. ``ingest_top_n`` ingests from the kept, ranked list.

    ``queue_to_inbox`` is reserved and NOT implemented: there is no
    ``services/inbox.py`` and no ``arxiv_inbox`` tool. Passing True raises
    NotImplementedError. Triage of new papers is expected to go through the
    digest JSON (and possibly aiwatcher fleet ingest) instead; see 2026-12-03
    decision in git log.
    """
    settings = settings or load_settings()
    cats = [c.strip() for c in (categories or ["cs.AI", "cs.LG", "q-bio.NC"]) if c.strip()]
    hours = max(1, int(days)) * 24
    limit_per_category = min(max(limit_per_category, 1), 3000)
    max_results = min(max(max_results, 1), 500)
    t0 = time.time()

    seen: set[str] = set()
    collected: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    fetched = 0

    for cat in cats:
        try:
            rows = await papers.list_category_window(
                cat, hours=hours, max_results=limit_per_category, settings=settings
            )
        except Exception as exc:
            errors.append({"category": cat, "error": str(exc), "error_type": type(exc).__name__})
            continue
        fetched += len(rows)
        for p in rows:
            d = papers.paper_summary_to_dict(p)
            pid = d["paper_id"]
            if pid in seen:
                continue
            seen.add(pid)
            collected.append(
                {
                    "paper_id": pid,
                    "title": d["title"],
                    "categories": d["categories"],
                    "published": d["published"],
                    "abs_url": d["abs_url"],
                    "summary": d["summary"],
                    "source_category_scan": cat,
                }
            )

    near_misses: list[dict[str, Any]] = []
    stats: dict[str, Any] = {"fetched": fetched, "unique": len(collected)}
    prof: dict[str, Any] | None = None
    if apply_filter and collected:
        prof = load_profile(settings, profile)
        embed_fn = embed or default_embed_fn(settings)
        prefix = BGE_QUERY_PREFIX if settings.embedding_model.lower().startswith("baai/bge") else ""
        cache_path = settings.resolved_data_dir() / "firefront" / "embed_cache.sqlite"
        profile_snapshot = prof

        def _score() -> list[dict[str, Any]]:
            cache = EmbedCache(cache_path, settings.embedding_model)
            try:
                return score_papers(collected, profile_snapshot, embed=embed_fn, query_prefix=prefix, cache=cache)
            finally:
                cache.close()

        ranked = await asyncio.to_thread(_score)
        passing = [r for r in ranked if r["score"] >= min_score]
        kept = passing[:max_results]
        below = [r for r in ranked if r["score"] < min_score]
        near_misses = [_brief(r) for r in below[:NEAR_MISS_COUNT]]
        stats.update(
            {
                "passed_threshold": len(passing),
                "kept": len(kept),
                "below_threshold": len(below),
                "excluded_by_profile": sum(1 for r in ranked if r["excluded_by"]),
                "min_score": min_score,
                "max_results": max_results,
            }
        )
    else:
        kept = sorted(collected, key=lambda x: x.get("published") or "", reverse=True)
        stats.update({"kept": len(kept), "filter": "off"})

    if queue_to_inbox and kept:
        try:
            from arxiv_mcp.services.inbox import get_inbox_manager  # ty: ignore[import-not-found]
        except ImportError as exc:
            # services/inbox.py was planned but never landed; fail loudly instead
            # of an opaque ModuleNotFoundError deep in the scan.
            raise NotImplementedError(
                "queue_to_inbox=True requires arxiv_mcp.services.inbox, which is not implemented yet"
            ) from exc

        inbox_items = [
            {
                "paper_id": item["paper_id"],
                "title": item["title"],
                "abstract": item.get("summary", ""),
                "categories": item.get("categories", []),
            }
            for item in kept
        ]
        await get_inbox_manager(settings).add_items(inbox_items, topic=topic, source="firefront")

    ingested: list[dict[str, Any]] = []
    if ingest_top_n > 0:
        for item in kept[:ingest_top_n]:
            try:
                rec = await ingest_paper_with_fallback(item["paper_id"], settings=settings)
                ingested.append(
                    {
                        "paper_id": item["paper_id"],
                        "success": rec.get("success", False),
                        "chunks": rec.get("chunks"),
                        "source": rec.get("source"),
                        "error": rec.get("error"),
                    }
                )
            except Exception as exc:
                ingested.append(
                    {
                        "paper_id": item["paper_id"],
                        "success": False,
                        "error": str(exc),
                    }
                )

    stats["seconds"] = round(time.time() - t0, 1)
    digest = {
        "topic": topic,
        "days": days,
        "categories": cats,
        "scanned_at": time.time(),
        "profile": prof["path"] if prof else None,
        "stats": stats,
        "paper_count": len(kept),
        "papers": kept,
        "near_misses": near_misses,
        "ingested": ingested,
        "errors": errors,
    }

    digest_dir = settings.resolved_data_dir() / "firefront"
    digest_dir.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time())
    safe_topic = re.sub(r"[^\w.-]+", "_", topic)[:40]
    path = digest_dir / f"digest_{safe_topic}_{stamp}.json"
    path.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")

    filt = f", {len(kept)} kept by profile '{profile}'" if prof else ""
    return {
        "success": True,
        "message": f"Firefront scan: {len(collected)} unique papers across {len(cats)} categories{filt}.",
        "topic": topic,
        "days": days,
        "paper_count": len(kept),
        "stats": stats,
        "digest_path": str(path),
        "profile_path": prof["path"] if prof else None,
        "papers": [_brief(r) for r in kept[:50]],
        "near_misses": near_misses,
        "ingested": ingested,
        "errors": errors,
        "hint": "Edit the profile JSON (interests / exclude / exclude_keywords) to tune; "
        "use firefront_scan_prompt for an LLM triage briefing on these ids.",
    }


def _brief(r: dict[str, Any]) -> dict[str, Any]:
    return {
        k: r.get(k)
        for k in ("paper_id", "title", "published", "abs_url", "score", "matched_interest", "excluded_by")
        if k in r
    }
