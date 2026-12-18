# Corpus Pipeline

# Corpus Pipeline

The pipeline turns the PDFs into the canonical representation of the corpus. It does not perform any RAG steps. Two variants exist side by side: [docling/](../corpus_pipeline/docling/) and [grobid/](../corpus_pipeline/grobid/). They share the input data, but each has its own scripts, its own `corpus_common.py`, and its own folders `data/interim/corpus_pipeline/<variant>/` and `data/processed/corpus_pipeline/<variant>/`.

```mermaid
flowchart LR
    subgraph raw["data/raw (input)"]
        pdfs["pdfs/*.pdf"]
        zot["zotero/zotero_corpus.csv"]
        manual["manual/{docling,grobid}_fixes.json"]
    end

    s1["01_extract_*.py"]
    s2["02_parse_*.py"]
    s3["03_merge_*.py"]
    s4["04_review_hints.py"]

    subgraph interim["data/interim/corpus_pipeline/<variant> (intermediate)"]
        raw_json["*.json<br/>(raw parser output)"]
        docs["parsed_documents.jsonl<br/>(cleaned text and structure)"]
    end

    subgraph processed["data/processed/corpus_pipeline/<variant> (result)"]
        corpus["canonical_corpus.jsonl<br/>(text + merged metadata)"]
    end

    hints["Log: review_hints.log<br/>(do not change data)"]

    pdfs --> s1 --> raw_json --> s2 --> docs
    manual --> s2
    docs --> s3
    zot --> s3
    s3 --> corpus
    corpus --> s4 --> hints
```

## Steps (Docling variant)

| Script | Input | Output | Purpose |
|---|---|---|---|
| `corpus_pipeline/docling/01_extract_docling.py` | `data/raw/pdfs/` | `data/interim/corpus_pipeline/docling/*.json` | Convert PDFs into Docling documents. Formula enrichment (formulas as LaTeX), code enrichment, and table structure recognition are enabled. |
| `corpus_pipeline/docling/02_parse_docling.py` | `data/interim/corpus_pipeline/docling/*.json`, `data/raw/manual/docling_fixes.json` | `data/interim/corpus_pipeline/docling/parsed_documents.jsonl` | Build the section hierarchy, assign stable `paragraph_id`s, and clean the text. Captions are placed at the figure or table position. Manual corrections are applied at the end. The details are listed below. |
| `corpus_pipeline/docling/03_merge_docling.py` | `data/interim/corpus_pipeline/docling/parsed_documents.jsonl`, `data/raw/zotero/zotero_corpus.csv` | `data/processed/corpus_pipeline/docling/canonical_corpus.jsonl` | Take abstracts and metadata from Zotero, with the parser filling only missing title or DOI. Matching by DOI, otherwise by normalized title. |
| `corpus_pipeline/docling/04_review_hints.py` | `data/processed/corpus_pipeline/docling/canonical_corpus.jsonl` | `data/interim/corpus_pipeline/docling/logs/review_hints.log` | Flag spots that should be checked manually, including words split by a space (`T HE`, `Inferen ce`) detected with the `pyspellchecker` word list. The data stays unchanged. |
| `corpus_pipeline/docling/00_run_all.py` | - | - | Runs steps 01 to 04 in order and stops on the first error. |

The scripts run from the repository root because the paths are relative. Shared logic (doc_id, document structure, Zotero matching and merge) lives in `corpus_common.py` of each variant.

## Steps (GROBID variant)

The GROBID variant uses the same step layout with `grobid` in the file names. Step 01 sends each PDF to a GROBID server (`processFulltextDocument`, consolidation off, raw citations on) and stores the returned JSON under `data/interim/corpus_pipeline/grobid/`. The server runs from `docker/compose.yaml` (image `grobid/grobid:0.9.1-crf`, port 8070). Its address can be set with `GROBID_SERVER`. Step 02 builds the same section hierarchy and cleaning as the Docling parse. It also links citations to the bibliography entries by their `b<n>` target, and the references list is written to the corpus.

Manual corrections for this variant are read from `data/raw/manual/grobid_fixes.json`, with the same format as the Docling file.

## Execution

```bash
uv sync
uv run python corpus_pipeline/docling/00_run_all.py
```

For GROBID, start the server first and then run:

```bash
docker compose -f docker/compose.yaml up -d grobid
uv run python corpus_pipeline/grobid/00_run_all.py
```

To run the Docling steps individually:

```bash
uv run python corpus_pipeline/docling/01_extract_docling.py
uv run python corpus_pipeline/docling/02_parse_docling.py
uv run python corpus_pipeline/docling/03_merge_docling.py
uv run python corpus_pipeline/docling/04_review_hints.py
```

Step 01 takes about 60 to 70 minutes on CPU for 10 PDFs in the Docling variant. Its output is reused, so run it again only when the PDFs change or the Docling options change.


## Parse step details

The Docling parse builds the subsection hierarchy from the heading levels and writes tables as text rows separated by ` | `. Roman-numbered headings such as `I. INTRODUCTION` are top-level sections. Front matter before the first body heading is dropped, because title, authors, and abstract come from Zotero. Sections named as junk (ACM reference format, CCS concepts, HAL citation notice, acknowledgements, biographies, references) are skipped until the next section heading. Text that repeats on at least three pages (running headers) and paragraphs that only hold a URL are removed. Line-break hyphenation such as `Real- Time` is joined. Formulas stay as LaTeX.

Manual corrections are read from `data/raw/manual/docling_fixes.json`, keyed by PDF file name, with `replace` (substring to correction) and `drop` (exact paragraph text) lists. They are applied at the end of the parse step. After changing this file, run steps 02 to 04 again.

The GROBID parse uses the same junk section list, heading levels from the numbering, and manual corrections. Running headers are not removed, because the GROBID JSON has no page coordinates.


## Benchmark construction process

The benchmark asks for queries that need evidence from at least two papers. Natural information needs usually share a specific topic, so the process first finds paper pairs that are likely to be thematically close, then looks for shared anchors in those pairs, and only then builds queries. Every step is automated first. Manual steps are added later, where experiments show they are needed.

```mermaid
flowchart TD
    corpus["canonical_corpus.jsonl<br/>(GROBID variant)"]
    s1["1. Pair finding<br/>01_link_documents.py<br/>(implemented)"]
    s2["2. Anchor identification<br/>benchmark_pipeline/anchor_identification/<br/>(planned)"]
    s3["3. Evidence extraction per anchor<br/>02_extract_evidence.py<br/>(to be steered by anchors)"]
    s4["4. Single-paper queries<br/>from anchor evidence<br/>(planned)"]
    s5["5. Multi-document queries<br/>03_compose_queries.py<br/>(to be based on anchors)"]
    s6["6. Single-source test<br/>04_single_source_test.py<br/>(validates step 5)"]

    corpus --> s1
    s1 -->|"pairs: coupling and direct links"| s2
    s2 -->|"anchors per pair, with claims"| s3
    s3 -->|"evidence per anchor and paper"| s4
    s4 -->|"building blocks"| s5
    s2 --> s5
    s5 -->|"composed queries"| s6
```

1. **Pair finding.** Paper pairs are taken from bibliographic coupling (shared references) and direct links. Coupling is computed before the anchors. It is a cheap, broad filter that raises the chance of thematically close pairs. Details are in the next section.
2. **Anchor identification (planned, name agreed).** For each pair, find the shared anchors. An anchor is a specific concept that both papers refer to: a research object, a method, a result, or a specific shared topic. It is not a generic term such as "scalability" alone. For each anchor, find the claims in each paper that relate to it. Output: anchors per pair, each with the claims from both papers.
3. **Evidence extraction per anchor.** Text passages that support the anchor claims are identified in each paper. This step is currently run per paper without anchors (see [Evidence extraction prototype](#evidence-extraction-prototype)). It will be steered by the anchors, so that the evidence is thematically connected across the pair.
4. **Single-paper queries (planned).** Queries that one paper can answer are built from the anchor evidence. They are the building blocks for the multi-document queries in step 5.
5. **Multi-document queries.** Single-paper queries of a pair are combined into a query that needs evidence from both papers. The anchors are the basis for this combination. The current composition step still uses the pilot bridge pairs from [bridge_candidates.tsv](../data/raw/manual/bridge_candidates.tsv) and a verbatim shared-entity check. Both are placeholders until the anchor step replaces them.
6. **Single-source test (validation).** Runs last, on the composed multi-document queries from step 5. It checks that each query really needs two papers: a query is discarded if one paper covers both sub-needs. This makes sure that only true multi-document queries remain in the benchmark.

Open decisions are made by experiment: which steps stay automated, where a manual review step is inserted, and the folder layout. The anchor step starts in its own folder `benchmark_pipeline/anchor_identification/` with data under `data/processed/benchmark_pipeline/anchor_identification/`. The layout is revised when a different structure works better.

## Document links (benchmark_pipeline)

`benchmark_pipeline/01_link_documents.py` is not part of the corpus pipeline. It is the first step of the benchmark construction and is kept separate on purpose. It reads `data/processed/corpus_pipeline/grobid/canonical_corpus.jsonl` and writes `data/processed/benchmark_pipeline/document_links.jsonl`, one row per (source, target) pair. A reference of a source document is matched to a corpus document by DOI first, then by normalized title. Self-links are skipped. `citation_count` counts the in-text citations of that reference (recursive over all sections). A link with `citation_count` 0 is listed in the bibliography but not cited in the text.

Corpus documents without a Zotero match are not in the canonical corpus and therefore cannot be a link target.

Bibliographic coupling is written to `data/processed/benchmark_pipeline/bibliographic_coupling.jsonl`, one row per unordered pair of corpus documents. Two documents are paired if they cite the same reference, identified by the same key as above (DOI, then normalized title). `shared_references` lists the reference titles and `shared_count` is their number. Coupling is independent of the direct links, so a pair can appear in one file, the other, or both. Because the reference lists are extracted automatically, a long list (for example 123 references for one paper) can include noise, so the shared references should be checked before they are used as benchmark evidence.

## Evidence extraction prototype

`benchmark_pipeline/02_extract_evidence.py` is a separate benchmark-creation
step for Level-3 evidence candidates. It reads
`data/processed/corpus_pipeline/grobid/canonical_corpus.jsonl` and processes each paper
independently.

```text
canonical_corpus.jsonl
  -> select three explicit doc_ids
  -> preserve section and paragraph references
  -> GitHub Copilot CLI (non-interactive, explicit model)
  -> Pydantic schema validation
  -> exact quote, section, paragraph and paper validation
  -> per-document JSON + aggregate evidence JSONL
```

The default command is limited to the three prototype documents:

```bash
uv run python benchmark_pipeline/02_extract_evidence.py
```

The extractor requires the official `copilot` command to be installed and
authenticated. It sends the complete structured document through standard input,
does not grant tool permissions, pins the selected model, and retries only
invalid responses or failed/timeout requests. Outputs are written to:

| Data | Path |
|---|---|
| per-document results (git-ignored, detail record only) | `data/processed/benchmark_pipeline/evidence_extraction/full_v4/documents/<doc_id>.json` |
| flattened evidence catalog (also the cache) | `data/processed/benchmark_pipeline/evidence_extraction/full_v4/evidence_catalog.jsonl` |
| per-paper summary (status, focus, counts, AI credits, errors; also the cache) | `data/processed/benchmark_pipeline/evidence_extraction/full_v4/paper_summary.jsonl` |
| raw prompts and CLI responses (git-ignored) | `data/interim/benchmark_pipeline/evidence_extraction/raw/<prompt-version>/` |
| processing log (git-ignored) | `data/interim/benchmark_pipeline/evidence_extraction/logs/evidence_extraction.log` |

Every catalog row carries `entity_corpus_doc_counts`: for each entity string,
the number of corpus papers in which it occurs as a whole, case-insensitive
phrase. A count of `0` means the entity is not a verbatim phrase anywhere in the
corpus (often a paraphrase), so it cannot anchor a query. Counts of `1` or `2`
are the useful range for multi-document queries.

Every raw attempt includes the Copilot CLI usage report. The per-document
`processing.usage` object aggregates input, output, cache-read, cache-write, and
reasoning tokens as well as AI credits, premium-request cost, request count, and
API duration across retries. `input_tokens` already includes cache-read and
cache-write tokens; those fields should not be added again when interpreting
total token usage. Results created before usage tracking can be regenerated with
`--force`.

The prompt is selected with `--prompt <file>` and `--prompt-version <name>`.
The version name is stored with each result and is part of the cache key, so
changing the prompt recomputes the affected documents without `--force`. The
`evidence_extraction_v2.txt` prompt caps each paper at five central candidates
ordered by importance. `evidence_extraction_v3.txt` allows up to eight candidates
and requires each claim to name a paper-specific anchor (system, dataset, study
population, number, or table), so the same information is less likely to match
other papers. `evidence_extraction_v4.txt` first derives the paper's specialisation
from the title and abstract and returns it as the top-level `paper_focus` field.
Claims are then limited to that focus, and anchors must use the paper's own terms.
`paper_focus` is stored on each document result and repeated in every catalog row
of that paper.

Evidence IDs are assigned by the code as `<doc_id>:e<NNN>`. If the model returns
a different ID, the code replaces it and records a warning.

The GROBID corpus has no page coordinates, so the `page` field remains `null`.
Automated checks verify exact quotes, paper IDs, paragraph IDs, and section
matches. Atomically scoped claims and semantic uncertainty are heuristics and
warnings; extracted evidence remains a candidate for later human review rather
than benchmark ground truth.

The three-paper prototype does not use cross-document chunking, combine evidence,
generate queries, or run the full 92-row corpus.

## Query composition prototype

`benchmark_pipeline/03_compose_queries.py` composes one multi-document query per
bridge pair. It reads the bridges with `manual_status` `pilot` from
`data/raw/manual/bridge_candidates.tsv`, looks up the two claims
in the v4 evidence catalog and checks two things before a query is accepted:

1. **Shared anchor (no LLM call):** at least one entity named by either claim must
   occur verbatim (case-insensitive, whole words) in the full text of both papers in
   `data/processed/corpus_pipeline/grobid/canonical_corpus.jsonl`. Otherwise the bridge
   gets `status` `rejected_no_shared_anchor` and is not composed.
2. **Answerability (LLM call):** the query is composed from the two claims with
   `benchmark_pipeline/query_composition/prompts/query_composition_v2.txt`
   (default model `claude-haiku-5.5`). A second call with
   `benchmark_pipeline/query_composition/prompts/answerability_check_v1.txt` asks whether
   the query can be answered from the two claims alone. A "no" gives `status`
   `not_answerable`, with the reason in `answerability_explanation`. Only `composed`
   rows go on to the single-source test.

Results are written to `data/processed/benchmark_pipeline/composed_queries.jsonl`
unless `--output` is set. Use `--prompt-version` and `--output` to keep runs with different
prompts or models apart. The queries are not yet checked against the retrieval index or
reviewed by hand.

```bash
uv run python benchmark_pipeline/03_compose_queries.py
uv run python benchmark_pipeline/03_compose_queries.py --model claude-sonnet-5.5 \
  --prompt-version query-composition-v2 --output data/processed/benchmark_pipeline/composed_queries_v2_sonnet55.jsonl
```

## Single-source test prototype

`benchmark_pipeline/04_single_source_test.py` runs the query through `shared/retrieval.py`
(top 10 chunks, full index). A paper covers a sub-need when one of its retrieved chunks
contains the claim's `paragraph_id` or its verbatim `supporting_quote`. The verdicts are:

- `pass`: both sub-needs are covered, and no single paper covers both.
- `discard_single_source`: one paper covers both sub-needs.
- `missing_aspect`: a sub-need is not in the top-k chunks. This is a retrieval-difficulty
  signal, not a failed query.

```bash
uv run python benchmark_pipeline/04_single_source_test.py
```

## Optional retrieval pipeline

`retrieval_pipeline/` consumes the canonical GROBID corpus after corpus creation. It
is a separate indexing layer and does not change the canonical corpus:

```mermaid
flowchart LR
    corpus["canonical_corpus.jsonl"] --> chunk["01_chunk_corpus.py"]
    chunk --> chunks["retrieval_chunks.jsonl"]
    chunks --> embed["02_build_index.py"]
    embed --> db["LanceDB vector index"]
    query["03_search.py + query"] --> search["shared/retrieval.py search()"]
    search --> db
```

The vector search itself lives in `shared/retrieval.py`, because the benchmark
creation step also needs it. `03_search.py` only adds the command line interface.

Run the index build and a search from the repository root:

```bash
uv run python retrieval_pipeline/00_run_all.py
uv run python retrieval_pipeline/03_search.py "Which papers evaluate concept drift detection?"
```

The complete pipeline must be rerun after the canonical corpus changes. Papers
are chunked rather than embedded as whole documents, because whole-paper
embeddings lose topic specificity and exceed the practical context length of a
small CPU embedding model. See [retrieval_pipeline/README.md](../retrieval_pipeline/README.md)
for details.

## Data folder

Paths are grouped by pipeline: `data/{raw,interim,processed}/<pipeline>/`, where `<pipeline>` is `corpus_pipeline`, `benchmark_pipeline`, or `retrieval_pipeline`. Hand-made inputs live in `data/raw/manual/`.

Git-ignored (not in the repository):

- `data/raw/` apart from `data/raw/manual/`. This holds the paper PDFs in `data/raw/pdfs/`, which are copyrighted third-party publications, and the Zotero CSV export in `data/raw/zotero/`. Put them there after a fresh clone. Export the Zotero CSV again from Zotero (with `Abstract Note`), because `03_merge_docling.py` and `03_merge_grobid.py` read it.
- `data/interim/corpus_pipeline/`: the intermediate Docling and GROBID output. The corpus scripts regenerate it from the PDFs. Exception: `data/interim/corpus_pipeline/docling/review/` (the review audit trail) is committed.
- `data/processed/benchmark_pipeline/evidence_extraction/full_v4/documents/`: one JSON per paper, a detail record only. Not committed and not read back. The cache comes from the committed `paper_summary.jsonl` and `evidence_catalog.jsonl`, so a fresh clone reuses them without re-running the extraction.
- `data/interim/benchmark_pipeline/evidence_extraction/`: raw prompts, CLI responses, and the log.
- `data/scratch/`: ad-hoc probe runs.

Everything else under `data/` is committed. This includes the final results (`data/processed/`), the aggregate evidence catalog and paper summary, and the retrieval chunks and index (`data/interim/retrieval_pipeline/`, `data/processed/retrieval_pipeline/`).
