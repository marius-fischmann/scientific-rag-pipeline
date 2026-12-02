# scientific-rag-pipeline

Builds the canonical corpus for a RAG benchmark on scientific full-text papers. The pipeline converts PDFs into a clean, structured representation with bibliographic metadata from Zotero. It does not perform any RAG steps (chunking, retrieval, evaluation).

## Repository layout

```
pipeline/                numbered pipeline scripts and shared helpers
docs/pipeline.md         pipeline diagram, steps, and run commands
data/                    raw input, intermediate and final results (git-ignored)
AGENTS.md                coding and structure rules for this repository
```

## Setup

The project uses [uv](https://docs.astral.sh/uv/) to manage Python and its dependencies. `uv sync` creates `.venv/` and installs everything pinned in `uv.lock`:

```bash
uv sync
```

Docling downloads its layout and formula models on first use. Extraction runs on the CPU and takes about 60 to 70 minutes for 10 PDFs.

## Pipeline

Run the whole chain from the repository root:

```bash
uv run python pipeline/00_run_all.py
```

Or run the steps individually, in this order:

```bash
uv run python pipeline/01_extract_docling.py
uv run python pipeline/02_parse_docling.py
uv run python pipeline/03_merge_docling.py
uv run python pipeline/04_review_hints.py
```

| Script | Output |
|---|---|
| `00_run_all.py` | runs steps 01 to 04 in order, stops on the first error |
| `01_extract_docling.py` | `data/interim/docling/*.json` (raw Docling documents) |
| `02_parse_docling.py` | `data/interim/docling/parsed_documents.jsonl` |
| `03_merge_docling.py` | `data/processed/canonical_corpus.jsonl` |
| `04_review_hints.py` | `data/interim/logs/review_hints.log` (hints to check manually, incl. split words) |

Inputs: PDFs in `data/raw/pdfs/`, the Zotero export `data/raw/zotero/zotero_corpus.csv` (CSV export including `Abstract Note`), and the manual corrections `data/raw/manual/docling_fixes.json`.

Details, the flow diagram, and the data policy are in [docs/pipeline.md](docs/pipeline.md). Coding rules are in [AGENTS.md](AGENTS.md).

