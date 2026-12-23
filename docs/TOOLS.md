# MCP Tool Reference

**arxiv-mcp** is a high-density research server built on **FastMCP 3.2**. It exposes tools, prompts, and skills for discovery, extraction, synthesis, and fleet code-hunt pipelines.

## Core arXiv tools

| Tool | Purpose | Key arguments |
|------|---------|---------------|
| `search_papers` | Systematic arXiv query with sorting | `query`, `categories`, `limit`, `sort_by` |
| `get_paper_details` | Full API metadata | `paper_id` |
| `fetch_full_text` | HTML→Markdown; Jina fallback | `paper_id`, `prefer_html` |
| `getRecent` | Recent papers in a category | `category`, `count`, `hours` |
| `list_category_latest` | Rolling window of new papers (default 72 h: arXiv announces papers a day or more after submission) | `category`, `limit`, `hours` |
| `find_connected_papers` | Citation graph (Semantic Scholar) | `paper_id`, `limit` |
| `ingest_paper_to_corpus` | Persist Markdown to local depot | `paper_id`, `markdown`, `source` |
| `store_paper_to_calibre` | PDF + metadata into Calibre | `paper_id`, `library_path`, `include_markdown` |

## arxiv.org HTML tools

| Tool | Purpose |
|------|---------|
| `search` | arxiv.org HTML search (abstracts + authors per hit). |
| `searchAdvanced` | Field-scoped HTML search (finer than `search`). |
| `getPaper` | Metadata from the arxiv.org abstract HTML page. |
| `getContent` | Full text via **Jina Reader** (third-party), not arXiv. |
| `listCategories` | Curated list of common categories (code, name, group). |

## Local depot

| Tool | Purpose |
|------|---------|
| `search_depot_corpus` | Search ingested full text in the local depot. |
| `depot_rag_status` | LanceDB vector index health and chunk counts. |
| `reindex_depot_vectors` | Rebuild LanceDB embeddings for all ingested papers. |
| `show_depot_stats_card` | Papers, favorites, chunks, and RAG summary. |
| `show_depot_rag_status_card` | LanceDB RAG health as an in-chat Prefab card. |

## Epistemic analysis

| Tool | Purpose |
|------|---------|
| `analyze_paper_epistemics` | Classify what kind of knowing a paper requires. |
| `deep_analyze_paper_epistemics` | Claim-level epistemic profile (rule + LLM). |
| `ingest_and_analyze_paper` | HTML-first ingest + rule + deep LLM epistemic profile. |
| `epistemic_job` | Job-based deep epistemic analysis (submit / status / list / cancel). |
| `list_depot_by_epistemics` | Filter ingested papers by epistemic profile flags. |
| `check_benchmark_claim` | Verify a claimed benchmark score against Epoch AI's public database. |
| `show_epistemic_profile_card` | Claim-level epistemic profile as Prefab card. |

## Blog & lab tools

| Tool | Purpose | Key arguments |
|------|---------|---------------|
| `fetch_lab_post` | Anthropic, DeepMind, Google AI, etc. | `slug_or_url` |
| `list_lab_posts` | Recent lab blog posts | `source`, `limit` |

| Tool | Purpose |
|------|---------|
| `fetch_anthropic_post` | Fetch and parse an Anthropic blog or research post. |
| `list_anthropic_posts` | List recent Anthropic blog, news or research posts. |

## Wikipedia

| Tool | Purpose |
|------|---------|
| `search_wikipedia` | Search Wikipedia for pages matching a query. |
| `fetch_wikipedia_summary` | Fetch Wikipedia page summary via REST API. |
| `fetch_wikipedia_sections` | Fetch the section structure of a Wikipedia page. |

## DOI tools

| Tool | Purpose |
|------|---------|
| `resolve_doi` | Metadata + OA link via Unpaywall/Crossref |
| `fetch_doi_content` | Full text when OA available |

Requires `ARXIV_MCP_UNPAYWALL_EMAIL`. See [DOI_RESOLUTION.md](./DOI_RESOLUTION.md).

## Synthesis & sampling

| Tool | Purpose | Key arguments |
|------|---------|---------------|
| `compare_papers_convergence` | Multi-abstract synthesis prep | `paper_ids` |
| `show_paper_card` | Rich in-chat card (`apps` extra) | `paper_id` |
| `arxiv_agentic_assist` | Sampling: tool plan for a goal | `goal` |
| `arxiv_sampling_hint` | Sampling: query/category hints | `topic` |
| `llm_ops` | Local engine from an agent: `list_models`, `loaded` (residents + VRAM), `switch_model` (evict+warm), `unload_all`, `vram` | `operation`, `provider`, `model` |

## Code-hunt & fleet

| Tool | Purpose |
|------|---------|
| `run_codehunt_scan_tool` | Scan categories for repo/weights links |
| `repoll_codehunt_tool` | Re-check promised repos; push to aiwatcher |
| `codehunt_stats_tool` | SQLite tracking summary |
| `pipeline_liveness_tool` | Stale digests + aiwatcher reachability |
| `arxiv_help` | In-chat docs — `topic=codehunt`, `fleet`, `api_keys`, … |
| `run_firefront_scan_tool` | Fetch a full arXiv window, keep only papers matching your interests. |
| `check_codehunt_media_tool` | Probe HN + Google News + tech RSS ~1 week after arXiv pub. |

## Cards, checks and server

| Tool | Purpose |
|------|---------|
| `show_citation_graph_card` | Semantic Scholar citations/references as Prefab card. |
| `check_invisible_text` | Detect hidden/invisible text in a PDF file. |
| `query_logs` | Query the in-memory log ring buffer for recent log entries. |
| `arxiv_shutdown` | Orderly self-termination for agents and the fleet launcher. |

REST: `GET /api/help/{topic}`. See [CODEHUNT.md](./CODEHUNT.md), [FLEET_INTEGRATION.md](./FLEET_INTEGRATION.md).

## Registered prompts

- `research_workflow_prompt` — quick / deep / corpus modes
- `generate_summary_prompt` — adversarial analyst lenses
- `consciousness_survey_prompt` — IIT, GWT, HOT frameworks
- `ai_consciousness_prompt` — AI sentience claims
- `neurophilosophy_prompt` — eliminativist, enactivist, etc.
- `convergence_analysis_prompt` — contradictions across papers
- `firefront_scan_prompt` — triage briefing for new papers
- `corpus_build_prompt` — systematic ingestion plan
- `replication_audit_prompt` — reproducibility stress-test
- `citation_map_prompt` — intellectual lineage

## Bundled skills

**`arxiv-researcher`** — `skill://arxiv-researcher/SKILL.md`

Expanded tool docs, domain search strategies, API troubleshooting.

## Resources

Capability summary and transport URLs exposed via FastMCP resources — see [FASTMCP_FEATURES.md](./FASTMCP_FEATURES.md).
