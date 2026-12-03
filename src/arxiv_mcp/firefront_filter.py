"""Relevance filter for firefront scans.

Scores each paper against an editable interest profile using the same fastembed
model as the depot RAG (``settings.embedding_model``):

* ``pos`` = max cosine similarity to any *interest* description
* ``neg`` = max cosine similarity to any *exclude* description
* ``score`` = ``pos - neg`` (the margin); papers are ranked by it

Calibrated on a real 7-day cs.AI + cs.LG + q-bio.NC window (2,389 papers,
2026-12-03): the median margin was ~0.09 and the 95th percentile ~0.17;
vehicle-crash, aerodynamics and fraud papers landed in the bottom 5%.

Profiles live in ``<data_dir>/firefront/profiles/<name>.json`` with keys
``interests``, ``exclude`` and optional ``exclude_keywords`` (case-insensitive
substrings of the title that drop a paper outright). The ``default`` profile is
written on first use and is meant to be edited.

Embeddings are cached per paper id in ``<data_dir>/firefront/embed_cache.sqlite``
so repeated daily/weekly scans only embed new papers. Abstracts are truncated to
``ABSTRACT_CHARS`` before embedding (4x faster on CPU, gist is in the first part).
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from arxiv_mcp.config import Settings

logger = logging.getLogger(__name__)

ABSTRACT_CHARS = 600
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
_PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

DEFAULT_PROFILE: dict[str, Any] = {
    "interests": [
        "LLM-based autonomous agents, tool use, agent harnesses, computer-use and coding agents",
        "Failures, reliability and evaluation of AI agents and software built by AI agents",
        "Reasoning in large language models, reinforcement learning for LLMs, test-time compute",
        "Recursive self-improvement and self-modifying AI systems",
        "AI alignment, AI safety, deception and mechanistic interpretability of neural networks",
        "Machine consciousness, theories of consciousness and philosophy of mind applied to AI",
        "Computational neuroscience of cognition, brain-inspired models of learning and memory",
        "World models and video world models for agents and planning",
        "3D Gaussian splatting, neural rendering and 3D scene generation",
        "Humanoid robots, embodied AI and vision-language-action models",
        "Speech recognition, text-to-speech, music and audio generation models",
        "Efficient local LLM inference, quantization and serving on consumer GPUs",
        "Automated theorem proving and formal mathematics with language models",
        "Benchmark validity, evaluation methodology and epistemics of AI research claims",
        "New open-weight foundation models and language model architectures",
    ],
    "exclude": [
        "Machine learning for vehicles, traffic, transportation, mobility and crash simulation",
        "Fluid dynamics, aerodynamics and physics-based engineering surrogate models",
        "Power grids, energy systems, demand and load forecasting",
        "Finance, fraud detection, credit risk, trading and stock prediction",
        "Medical imaging diagnosis, clinical outcome prediction and healthcare",
        "Molecular, protein, chemistry and materials property prediction",
        "Wireless communication, radar, signal processing and sensor networks",
        "Agriculture, remote sensing, weather and climate prediction",
        "Industrial anomaly detection, predictive maintenance and manufacturing",
        "Recommender systems, advertising and e-commerce",
    ],
    "exclude_keywords": [],
}

EmbedFn = Callable[[Sequence[str]], np.ndarray]


def profiles_dir(settings: Settings) -> Path:
    return settings.resolved_data_dir() / "firefront" / "profiles"


def load_profile(settings: Settings, name: str = "default") -> dict[str, Any]:
    """Load ``<name>.json``; create it from DEFAULT_PROFILE when ``name == 'default'`` and missing."""
    if not _PROFILE_NAME_RE.match(name):
        raise ValueError(f"invalid profile name: {name!r}")
    path = profiles_dir(settings) / f"{name}.json"
    if not path.is_file():
        if name != "default":
            raise FileNotFoundError(f"firefront profile not found: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(DEFAULT_PROFILE, indent=2) + "\n", encoding="utf-8", newline="\n")
        logger.info("Wrote default firefront profile to %s", path)
    data = json.loads(path.read_text(encoding="utf-8"))
    interests = [s for s in data.get("interests", []) if isinstance(s, str) and s.strip()]
    if not interests:
        raise ValueError(f"profile {name!r} has no interests")
    return {
        "name": name,
        "path": str(path),
        "interests": interests,
        "exclude": [s for s in data.get("exclude", []) if isinstance(s, str) and s.strip()],
        "exclude_keywords": [s.lower() for s in data.get("exclude_keywords", []) if isinstance(s, str) and s.strip()],
    }


def paper_text(paper: dict[str, Any]) -> str:
    return f"{paper.get('title', '')}. {(paper.get('summary') or '')[:ABSTRACT_CHARS]}"


def _normalize(m: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


class EmbedCache:
    """sqlite cache of paper embeddings keyed by (paper_id, model)."""

    def __init__(self, path: Path, model: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.model = model
        self.conn = sqlite3.connect(str(path))
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS emb (pid TEXT NOT NULL, model TEXT NOT NULL, "
            "dim INTEGER NOT NULL, vec BLOB NOT NULL, PRIMARY KEY (pid, model))"
        )

    def get_many(self, pids: Sequence[str]) -> dict[str, np.ndarray]:
        out: dict[str, np.ndarray] = {}
        for start in range(0, len(pids), 500):
            chunk = list(pids[start : start + 500])
            marks = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                f"SELECT pid, vec FROM emb WHERE model = ? AND pid IN ({marks})",  # noqa: S608 - placeholders only
                [self.model, *chunk],
            )
            for pid, blob in rows:
                out[pid] = np.frombuffer(blob, dtype=np.float32)
        return out

    def put_many(self, items: dict[str, np.ndarray]) -> None:
        self.conn.executemany(
            "INSERT OR REPLACE INTO emb (pid, model, dim, vec) VALUES (?, ?, ?, ?)",
            [(pid, self.model, int(v.shape[0]), v.astype(np.float32).tobytes()) for pid, v in items.items()],
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()


def default_embed_fn(settings: Settings) -> EmbedFn:
    from arxiv_mcp.services.vector_rag import _encode_texts

    def _embed(texts: Sequence[str]) -> np.ndarray:
        return np.asarray(_encode_texts(list(texts), settings.embedding_model, settings), dtype=np.float32)

    return _embed


def score_papers(
    papers: list[dict[str, Any]],
    profile: dict[str, Any],
    *,
    embed: EmbedFn,
    query_prefix: str = "",
    cache: EmbedCache | None = None,
) -> list[dict[str, Any]]:
    """Return copies of ``papers`` with ``score``, ``pos``, ``neg``, ``matched_interest``, ``excluded_by``.

    Sorted by score, best first. Keyword-excluded papers get ``score = -1`` and
    ``excluded_by = "keyword:<kw>"``.
    """
    if not papers:
        return []
    kws = profile.get("exclude_keywords") or []

    vecs: dict[str, np.ndarray] = cache.get_many([p["paper_id"] for p in papers]) if cache else {}
    missing = [p for p in papers if p["paper_id"] not in vecs]
    if missing:
        new = embed([paper_text(p) for p in missing])
        fresh = {p["paper_id"]: new[i] for i, p in enumerate(missing)}
        vecs.update(fresh)
        if cache:
            cache.put_many(fresh)
    logger.info(
        "firefront scoring: %d papers (%d embedded, %d cached)", len(papers), len(missing), len(papers) - len(missing)
    )

    pmat = _normalize(np.stack([vecs[p["paper_id"]] for p in papers]))
    imat = _normalize(embed([query_prefix + s for s in profile["interests"]]))
    pos_all = pmat @ imat.T
    if profile.get("exclude"):
        xmat = _normalize(embed([query_prefix + s for s in profile["exclude"]]))
        neg_all = pmat @ xmat.T
    else:
        neg_all = np.zeros((len(papers), 1), dtype=np.float32)

    out: list[dict[str, Any]] = []
    for i, p in enumerate(papers):
        pos = float(pos_all[i].max())
        neg = float(neg_all[i].max())
        row = dict(p)
        row["pos"] = round(pos, 4)
        row["neg"] = round(neg, 4)
        row["score"] = round(pos - neg, 4)
        row["matched_interest"] = profile["interests"][int(pos_all[i].argmax())]
        row["excluded_by"] = None
        if profile.get("exclude") and neg > pos:
            row["excluded_by"] = profile["exclude"][int(neg_all[i].argmax())]
        title = (p.get("title") or "").lower()
        hit = next((k for k in kws if k in title), None)
        if hit:
            row["score"] = -1.0
            row["excluded_by"] = f"keyword:{hit}"
        out.append(row)
    out.sort(key=lambda r: r["score"], reverse=True)
    return out
