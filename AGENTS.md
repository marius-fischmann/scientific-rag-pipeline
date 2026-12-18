# AGENTS.md

Rules for changes in this repository. The goal is a uniform codebase with clear patterns.

## Project goal

Goal: an evaluation benchmark for RAG systems in the context of scientific literature analysis.

Focus: the benchmark evaluates retrieval performance when user queries require evidence from AT LEAST TWO different scientific papers.

Components of the benchmark:

1. **Corpus**
   - About 100 scientific papers.
   - Canonical corpus representation (S2ORC-like format).
   - Structured, granular text blocks (title, abstract, sections, etc.).
2. **Queries**
   - Complex comparative queries that integrate knowledge from at least 2 papers.
   - Example format: "Compare [method/concept A from paper X] with [method/concept B from paper Y]. What are the differences?"
3. **Ground truth**
   - For each query: the set of relevant text passages (passage IDs + paper IDs).
   - At least 2 papers per query, some with several passages per paper.
   - Each passage annotated with a relevance grade (required / supporting).
4. **Evaluation metrics and scripts**
   - Scripts that score retrieval results against the ground truth.
   - Metrics such as Recall@k, Precision@k, MRR, nDCG.
   - Specific to multi-document queries, e.g. "retrieves at least 1 passage from paper A AND at least 1 from paper B".

Output: JSON/CSV with results, metrics per query, and aggregated statistics.

## Scope

This repository builds the canonical corpus for a RAG benchmark: PDF → Docling or GROBID → parsing → Zotero merge → `canonical_corpus.jsonl`. It also contains the steps that build and check the benchmark itself: evidence extraction, multi-document query creation, and the retrieval used for the single-source test. Keep these steps grouped by use case in separate folders (`corpus_pipeline/`, `benchmark_pipeline/`, `retrieval_pipeline/`), so each folder has one purpose. Code for one use case must not import from another. The exception is `shared/`, which holds only code that several use cases need (the vector search in `shared/retrieval.py` and the Copilot CLI wrapper in `shared/copilot_cli.py`). It must not depend on any use-case folder. All tests live in `tests/`.

## Execution

- Always run scripts from the repository root, because all paths are relative to it.
- Install dependencies with `uv sync` and add new ones with `uv add <package>`. Dependencies are declared in `pyproject.toml` and pinned in `uv.lock`. Only add a dependency after consulting the user.
- Run Python via `uv run python <script>` or `.venv/bin/python`. System pip is blocked by PEP 668.
- Run the pipeline steps of a variant in this order: `01_extract_*.py`, `02_parse_*.py`, `03_merge_*.py`, `04_review_hints.py`. `00_run_all.py` in `corpus_pipeline/docling/` or `corpus_pipeline/grobid/` runs all four in this order. The two variants are independent and keep their own data folders.

## Structure of a pipeline script

- Paths are `Path` constants in UPPER_CASE directly below the imports. No path is written inline in the code.
- Logic lives in functions. The entry point is always `def main()`, called via `if __name__ == "__main__": main()`.
- Two blank lines between top-level definitions.
- Magic values (e.g. limits) are defined as named constants.

## Data

- `data/raw/` is the unchanged input and is never overwritten. The paper PDFs are in `data/raw/pdfs/`, which is git-ignored because of copyright.
- `data/interim/<pipeline>/` contains intermediate results, and `data/processed/<pipeline>/` contains final results. `<pipeline>` is `corpus_pipeline`, `benchmark_pipeline`, or `retrieval_pipeline`.
- `data/raw/manual/` holds hand-made inputs (fix files, bridge candidates).
- Everything under `data/` is committed except these git-ignored paths: `data/raw/` apart from `data/raw/manual/` (copyrighted PDFs and the Zotero export, placed manually), `data/interim/corpus_pipeline/` (regenerable interim corpus data), the per-document evidence extraction files (`data/processed/benchmark_pipeline/evidence_extraction/full_v4/documents/` and `data/interim/benchmark_pipeline/evidence_extraction/`), and `data/scratch/` (ad-hoc probes). The exception is `data/interim/corpus_pipeline/docling/review/`, which holds the review audit trail and is committed. Important intermediate results (e.g. `data/interim/retrieval_pipeline/`, `data/processed/benchmark_pipeline/`) are committed too, so they can be pushed and found.
- Output files get descriptive names (`canonical_corpus.jsonl`, `parsed_documents.jsonl`), not generic ones like `output.json`.

## Language

- Everything is in English: comments, docstrings, console output, and identifiers.
- Documentation (`docs/`, `AGENTS.md`) is in English as well.

## Comments

- Only comment code that needs explanation, such as the reason for a rule or a non-obvious data source.
- No comments that merely repeat what the code already says.

## Dependencies and documentation

- Add new dependencies only after consulting the user.
- If a path, a command, or the flow changes, `docs/pipeline.md` and `README.md` must be updated in the same step.
- Design decisions belong in the notes, not in the code.

## Verification before finishing

- After every script change, run the step and check the output. Before and after should produce identical results, unless the behavior was changed on purpose.
