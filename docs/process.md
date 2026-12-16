# Process overview

This document gives a compact view of the Docling variant of the corpus pipeline: each step, the rules it applies or checks, and what it writes. The GROBID variant uses the same step layout. For commands and file layout see [pipeline.md](./pipeline.md).

## TODO (later)

- [ ] Run the agent review in Copilot chat, one document at a time, following the review workflow below.
- [ ] Record every proposal in `proposals.json` with its decision, so the thesis has the full audit trail.
- [ ] Rerun 02 and 03 after each batch of accepted fixes, and check `manual_fixes.log`.
- [ ] Rerun 04 and confirm the hints that were addressed are gone.
- [ ] Decide whether to review text the rules cannot see: letter-space splits such as `T HE`, missing apostrophes such as `Let s`, and garbled table cells.
- [ ] Check formula and table content against the PDF for a sample of documents.
- [ ] Commit the cleanup and the documentation once the corpus is final.
- [ ] Remove `data/interim/corpus_pipeline/docling/logs/docling_extract_v2.log` once it is no longer needed as evidence.
- [ ] Delete `corpus_pipeline/docling/__pycache__` and `corpus_pipeline/grobid/__pycache__` before committing (both are git-ignored, so this is only a local cleanup).

## Diagram

```mermaid
flowchart TD
    PDF["data/raw/pdfs<br/>(unchanged input)"]
    S1["01 Extract (Docling)<br/>PDF to JSON"]
    S2["02 Parse and clean<br/>remove, transform, apply accepted fixes"]
    S3["03 Merge with Zotero<br/>match, metadata, abstract"]
    S4["04 Review hints<br/>metadata, text, structure<br/>(log only)"]
    AG["Agent review in Copilot chat<br/>(manual, per document)"]
    PROP["data/interim/corpus_pipeline/docling/review/proposals.json<br/>status: proposed"]
    HUMAN["Manual review<br/>accepted / rejected"]
    FIX["data/raw/manual/docling_fixes.json<br/>accepted fixes only"]
    CORPUS["data/processed/corpus_pipeline/docling/canonical_corpus.jsonl"]
    LOGS["data/interim/corpus_pipeline/docling/logs/<br/>manual_fixes.log, review_hints.log"]

    PDF --> S1
    S1 -->|"data/interim/corpus_pipeline/docling/*.json"| S2
    FIX -->|"status: accepted"| S2
    S2 -->|"parsed_documents.jsonl"| S3
    S3 --> CORPUS
    CORPUS --> S4
    S4 -->|"hinted paragraphs"| AG
    AG --> PROP
    PROP --> HUMAN
    HUMAN -->|"copy accepted entries"| FIX
    S2 --> LOGS
    S4 --> LOGS
```


## Steps and rules

### Step 01: Extraction ([01_extract_docling.py](../corpus_pipeline/docling/01_extract_docling.py))

Docling converts each PDF to JSON.

- Formula enrichment, code enrichment, and table structure recognition are enabled.
- Runtime is about 60 to 70 minutes for 10 PDFs on CPU.
- Output is raw Docling JSON in `data/interim/corpus_pipeline/docling/`.

### Step 02: Parse and clean ([02_parse_docling.py](../corpus_pipeline/docling/02_parse_docling.py))

Three kinds of processing, applied in this order.

**Remove non-content**

| Rule | What is removed |
|---|---|
| Front matter | Everything before the body. The body starts at the first numbered, roman, or "Introduction" heading. |
| Junk sections | Sections such as ACM Reference Format, CCS Concepts, HAL Id, Acknowledgements, Biography, References, and their content. |
| Running text | Text that appears on at least 3 pages and has at most 20 words (headers, footers). |
| URL-only paragraphs | Paragraphs that consist only of a URL. |

**Transform**

| Rule | Effect |
|---|---|
| Hyphen join | `word- word` becomes `word-word`. |
| Heading levels | Roman headings are level 1; other headings follow their numbering. |
| Tables and formulas | Tables become rows separated by ` \| `; formulas stay as LaTeX. |

**Manual fixes** (from [docling_fixes.json](../data/raw/manual/docling_fixes.json))

Each fix addresses a paragraph by `paragraph_id` and either replaces `old` with `new` or drops the paragraph. Fields: `source` (`rule`, `agent`, or `manual`), `status` (`proposed`, `accepted`, or `rejected`), and `reason`. Only entries with `status: accepted` are applied. A missing paragraph or missing `old` text stops the run with exit code 1. Applied fixes are written to `manual_fixes.log`.


Output: `data/interim/corpus_pipeline/docling/parsed_documents.jsonl`.

### Step 03: Merge with Zotero ([03_merge_docling.py](../corpus_pipeline/docling/03_merge_docling.py), [corpus_common.py](../corpus_pipeline/docling/corpus_common.py))

| Group | Rule |
|---|---|
| Match | DOI first. The normalized title is used only if the DOI is missing or unmatched. More than one candidate means no match, reported as `ambiguous`. |
| Metadata | Title, authors, year, DOI, and venue come from Zotero. PDF title and DOI fill in only empty Zotero fields. |
| Abstract | Zotero abstract first, parsed abstract as fallback. `abstract_source` records which was used. |

Output: `data/processed/corpus_pipeline/docling/canonical_corpus.jsonl`. Document IDs are UUIDv5 from the content hash. Paragraph IDs are derived from the document ID and paragraph position, so reruns give identical IDs.

### Step 04: Review hints ([04_review_hints.py](../corpus_pipeline/docling/04_review_hints.py))

This step does not change the corpus. It only writes `data/interim/corpus_pipeline/docling/logs/review_hints.log`. Each hint is a candidate for a manual check.

| Group | Flags |
|---|---|
| Metadata | Title, year, or DOI is empty. |
| Text errors | Split words (`Inferen ce`, `T HE`), checked against a dictionary (`pyspellchecker`). Expect false positives such as `B and` in formulas. Also: paragraphs starting with a lowercase letter, and leftover artifacts such as `foot_1` or `( ` / ` )`. |
| Structure | Empty sections, duplicate subsection titles within a section, unnumbered headings, headings with `%` or `:`, and paragraphs under 6 words (formulas excluded). |

## Review workflow (manual, in Copilot chat)

The agent review is done by hand in Copilot chat, not by a script. Nothing in the pipeline calls a model.

1. **Hints**: Step 04 writes `review_hints.log`. Only paragraphs with hints are reviewed.
2. **Agent proposals**: For each document, the hinted paragraphs (with `paragraph_id` and text) and the relevant PDF pages go into the chat. The agent answers only with proposals in the fix format, `status: proposed`, and does not change data.
3. **Decision**: Each proposal is checked against the PDF and marked `accepted` or `rejected`. Hints that are not real errors are rejected here.
4. **Store**: The proposals go to `data/interim/corpus_pipeline/docling/review/proposals.json` as a record. Accepted entries are copied into `data/raw/manual/docling_fixes.json`. Manual corrections use `source: manual`.
5. **Rerun**: Run `uv run python corpus_pipeline/docling/02_parse_docling.py` and `uv run python corpus_pipeline/docling/03_merge_docling.py`. Step 01 is not needed, because the raw Docling JSON is reused. Running `corpus_pipeline/docling/00_run_all.py` would repeat the 60 to 70 minute extraction.
6. **Verify**: Check `manual_fixes.log` to confirm every accepted fix was applied, and rerun 04 to confirm the hints are gone.

