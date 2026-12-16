# AGENTS.md

Rules for changes in this repository. The goal is a uniform codebase with clear patterns.

## Scope

This repository builds the canonical corpus for a RAG benchmark: PDF → Docling or GROBID → parsing → Zotero merge → `canonical_corpus.jsonl`. It also contains the steps that build and check the benchmark itself: evidence extraction, multi-document query creation, and the retrieval used for the single-source test. Keep these steps grouped by use case in separate folders (`corpus_creation_pipeline/`, `benchmark_creation/`, `rag_retrieval/`), so each folder has one purpose. Code for one use case must not import from another. The exception is `shared/`, which holds only code that several use cases need (currently the vector search in `shared/retrieval.py`). It must not depend on any use-case folder.

## Execution

- Always run scripts from the repository root, because all paths are relative to it.
- Install dependencies with `uv sync` and add new ones with `uv add <package>`. Dependencies are declared in `pyproject.toml` and pinned in `uv.lock`. Only add a dependency after consulting the user.
- Run Python via `uv run python <script>` or `.venv/bin/python`. System pip is blocked by PEP 668.
- Run the pipeline steps of a variant in this order: `01_extract_*.py`, `02_parse_*.py`, `03_merge_*.py`, `04_review_hints.py`. `00_run_all.py` in `corpus_creation_pipeline/docling/` or `corpus_creation_pipeline/grobid/` runs all four in this order. The two variants are independent and keep their own data folders.

## Structure of a pipeline script

- Paths are `Path` constants in UPPER_CASE directly below the imports. No path is written inline in the code.
- Logic lives in functions. The entry point is always `def main()`, called via `if __name__ == "__main__": main()`.
- Two blank lines between top-level definitions.
- Magic values (e.g. limits) are defined as named constants.

## Data

- `data/raw/` is the unchanged input and is never overwritten.
- `data/interim/` contains intermediate results.
- `data/processed/` contains final results.
- `data/` is ignored in `.gitignore`. Only the hand-made `data/raw/manual/grobid_fixes.json` and the small link results in `data/processed/benchmark_creation/` (`document_links.jsonl`, `bibliographic_coupling.jsonl`) are committed as exceptions. Everything else is not committed.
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
