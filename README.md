# scientific-rag-pipeline

Builds the canonical corpus for a RAG benchmark on scientific full-text papers. The pipeline converts PDFs into a clean, structured representation with bibliographic metadata from Zotero. It does not perform any RAG steps (chunking, retrieval, evaluation).

## Repository layout

```
corpus_pipeline/
  docling/               Docling variant: numbered scripts, shared helpers
  grobid/                GROBID variant: numbered scripts, shared helpers
benchmark_pipeline/      Benchmark construction: document links, anchor identification (planned), evidence extraction, query composition, single-source test
retrieval_pipeline/      Optional local CPU retrieval over the canonical corpus
shared/                  Code used by more than one pipeline (vector search in retrieval.py, Copilot CLI wrapper in copilot_cli.py)
tests/                   All unit tests
docker/compose.yaml      GROBID server (needed for the grobid variant only)
docs/pipeline.md         pipeline diagram, steps, and run commands
data/                    raw input, intermediate and final results per pipeline (see the data policy in docs/pipeline.md)
AGENTS.md                coding and structure rules for this repository
```

## Setup

The project uses [uv](https://docs.astral.sh/uv/) to manage Python and its dependencies. `uv sync` creates `.venv/` and installs everything pinned in `uv.lock`:

```bash
uv sync
```

The two variants are independent. Each has its own scripts, its own interim and processed folders, and its own manual corrections file.

Docling downloads its layout and formula models on first use. Extraction runs on the CPU and takes about 60 to 70 minutes for 10 PDFs.

The GROBID variant needs a running GROBID server. Start it with Docker from the repository root:

```bash
docker compose -f docker/compose.yaml up -d grobid
curl http://localhost:8070/api/isalive
```

The server address can be changed with the environment variable `GROBID_SERVER` (default `http://localhost:8070`).

## Pipeline

Run a whole variant from the repository root:

```bash
uv run python corpus_pipeline/docling/00_run_all.py
uv run python corpus_pipeline/grobid/00_run_all.py
```

Or run the steps individually, in this order (shown for Docling; GROBID uses the same step names with `grobid`):

```bash
uv run python corpus_pipeline/docling/01_extract_docling.py
uv run python corpus_pipeline/docling/02_parse_docling.py
uv run python corpus_pipeline/docling/03_merge_docling.py
uv run python corpus_pipeline/docling/04_review_hints.py
```

| Script | Docling output | GROBID output |
|---|---|---|
| `00_run_all.py` | runs steps 01 to 04 in order, stops on the first error | same |
| `01_extract_*.py` | `data/interim/corpus_pipeline/docling/*.json` (raw Docling documents) | `data/interim/corpus_pipeline/grobid/*.json` and `*.grobid.tei.xml` |
| `02_parse_*.py` | `data/interim/corpus_pipeline/docling/parsed_documents.jsonl` | `data/interim/corpus_pipeline/grobid/parsed_documents.jsonl` |
| `03_merge_*.py` | `data/processed/corpus_pipeline/docling/canonical_corpus.jsonl` | `data/processed/corpus_pipeline/grobid/canonical_corpus.jsonl` |
| `04_review_hints.py` | `data/interim/corpus_pipeline/docling/logs/review_hints.log` | `data/interim/corpus_pipeline/grobid/logs/review_hints.log` |

Inputs: PDFs in `data/raw/pdfs/` (both variants read the same folder), the Zotero export `data/raw/zotero/zotero_corpus.csv` (CSV export including `Abstract Note`), and the manual corrections `data/raw/manual/docling_fixes.json` or `data/raw/manual/grobid_fixes.json`.

Document links (which corpus papers cite each other) are built from the GROBID canonical corpus after the pipeline has run:

```bash
uv run python benchmark_pipeline/01_link_documents.py
```

The outputs are `data/processed/benchmark_pipeline/document_links.jsonl` (direct citations) and `data/processed/benchmark_pipeline/bibliographic_coupling.jsonl` (pairs of papers that cite the same reference).

These pairs are the first step of the benchmark construction. The full process (pair finding, anchor identification, evidence extraction, single-paper queries, multi-document queries) is described in [docs/pipeline.md](docs/pipeline.md#benchmark-construction-process).

## Evidence extraction prototype

`benchmark_pipeline/02_extract_evidence.py` extracts evidence candidates from
individual papers in the GROBID canonical corpus. The default run processes
exactly three explicitly selected papers and does not generate queries or combine
evidence across documents.

The prototype requires the official GitHub Copilot CLI and a completed CLI
login. It uses `claude-haiku-5.5` explicitly by default and can be invoked with:

```bash
uv run python benchmark_pipeline/02_extract_evidence.py
```

Use another model or explicit paper IDs if needed:

```bash
uv run python benchmark_pipeline/02_extract_evidence.py \
  --model claude-haiku-5.5 \
  --doc-ids <paper-id-1> <paper-id-2> <paper-id-3>
```

Each document result is written below
`data/processed/benchmark_pipeline/evidence_extraction/full_v4/documents/`. Validated candidates are also
flattened into `data/processed/benchmark_pipeline/evidence_extraction/full_v4/evidence_catalog.jsonl`.
Raw CLI responses, prompts, errors, and logs remain under
`data/interim/benchmark_pipeline/evidence_extraction/`. Each raw attempt includes the Copilot CLI
usage report. Per-document results aggregate token counts, cache usage, API
duration, premium request cost, and AI credits across all attempts. Existing
outputs are used as cache entries unless `--force` is supplied. Re-run with
`--force` to add usage metrics to results created before usage tracking was
introduced.

Use `--prompt` and `--prompt-version` to try another prompt, for example the
capped v2 prompt:

```bash
uv run python benchmark_pipeline/02_extract_evidence.py \
  --prompt benchmark_pipeline/evidence_extraction/prompts/evidence_extraction_v2.txt \
  --prompt-version evidence-extraction-v2 \
  --doc-ids <paper-id-1> <paper-id-2>
```

## Query composition prototype

`benchmark_pipeline/03_compose_queries.py` turns the pilot bridge pairs in
`data/raw/manual/bridge_candidates.tsv` into one query each. Before the LLM is called,
the bridge must share an entity from its claims that occurs in both full papers
(`rejected_no_shared_anchor` otherwise). Only the two claims go to the Copilot CLI for
composition, and a second call checks whether the query can be answered from them
(`not_answerable` otherwise). The output is
`data/processed/benchmark_pipeline/composed_queries.jsonl` by default (prompt v2,
`--model`, `--prompt-version` and `--output` select other runs). The queries have not
been checked by the single-source test yet.

## Single-source test prototype

`benchmark_pipeline/04_single_source_test.py` checks each composed query against the
chunk index (top 10). A query is `discard_single_source` if one paper covers both
sub-needs, `missing_aspect` if a sub-need is not retrieved, and `pass` otherwise.
Results go to `data/processed/benchmark_pipeline/single_source_test.jsonl`.

```bash
uv run python benchmark_pipeline/04_single_source_test.py
```

## Optional retrieval

The separate `retrieval_pipeline/` pipeline chunks the canonical GROBID corpus, builds
a local CPU embedding index with LanceDB, and supports semantic search. It is not
part of corpus creation or benchmark construction:

```bash
uv run python retrieval_pipeline/00_run_all.py
uv run python retrieval_pipeline/03_search.py "What approaches reduce GPU memory usage during training?"
```

Search results are printed to the terminal and saved as readable JSON under
`data/interim/retrieval_pipeline/last_retrieval.json`.

See [retrieval_pipeline/README.md](retrieval_pipeline/README.md) for the chunking model,
outputs, and practical considerations.

Details, the flow diagram, and the data policy are in [docs/pipeline.md](docs/pipeline.md). Coding rules are in [AGENTS.md](AGENTS.md).


Tatsächliches JSON-Schema
Alle Dokumente haben konsistent diese Top-Level-Struktur:
{
  "doc_id": "...",
  "metadata": {
    "zotero_id": "...",
    "title": "...",
    "authors": [],
    "year": 2024,
    "doi": "...",
    "venue": "...",
    "type": "..."
  },
  "abstract": "...",
  "abstract_source": "zotero",
  "sections": [
    {
      "section_id": "s1",
      "title": "Introduction",
      "paragraphs": [],
      "subsections": [
        {
          "paragraph_id": "p_ecad528d",
          "type": "text",
          "text": "...",
          "citations": [
            {
              "text": "[1]",
              "ref_id": "b0"
            }
          ]
        }
      ]
    },
    ...
  ],
  "references": []
}
