# Corpus Pipeline

The pipeline turns the PDFs into the canonical representation of the corpus (`data/processed/canonical_corpus.jsonl`). It does not perform any RAG steps.

```mermaid
flowchart LR
    subgraph raw["data/raw (input)"]
        pdfs["pdfs/*.pdf"]
        zot["zotero/zotero_corpus.csv"]
        manual["manual/docling_fixes.json"]
    end

    s1["01_extract_docling.py"]
    s2["02_parse_docling.py"]
    s3["03_merge_docling.py"]
    s4["04_review_hints.py"]

    subgraph interim["data/interim (intermediate)"]
        raw_json["docling/*.json<br/>(raw Docling document)"]
        docs["docling/parsed_documents.jsonl<br/>(cleaned text and structure)"]
    end

    subgraph processed["data/processed (result)"]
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

## Steps

| Script | Input | Output | Purpose |
|---|---|---|---|
| `pipeline/01_extract_docling.py` | `data/raw/pdfs/` | `data/interim/docling/*.json` | Convert PDFs into Docling documents. Formula enrichment (formulas as LaTeX), code enrichment, and table structure recognition are enabled. |
| `pipeline/02_parse_docling.py` | `data/interim/docling/*.json`, `data/raw/manual/docling_fixes.json` | `data/interim/docling/parsed_documents.jsonl` | Build the section hierarchy, assign stable `paragraph_id`s, and clean the text. Captions are placed at the figure or table position. Manual corrections are applied at the end. The details are listed below. |
| `pipeline/03_merge_docling.py` | `data/interim/docling/parsed_documents.jsonl`, `data/raw/zotero/zotero_corpus.csv` | `data/processed/canonical_corpus.jsonl` | Take abstracts and metadata from Zotero, with the parser filling only missing title or DOI. Matching by DOI, otherwise by normalized title. |
| `pipeline/04_review_hints.py` | `data/processed/canonical_corpus.jsonl` | `data/interim/logs/review_hints.log` | Flag spots that should be checked manually, including words split by a space (`T HE`, `Inferen ce`) detected with the `pyspellchecker` word list. The data stays unchanged. |
| `pipeline/00_run_all.py` | - | - | Runs steps 01 to 04 in order and stops on the first error. |

The scripts run from the repository root because the paths are relative. Shared logic (doc_id, document structure, Zotero matching and merge) lives in `pipeline/corpus_common.py`.

## Execution

```bash
uv sync
uv run python pipeline/00_run_all.py
```

To run the steps individually:

```bash
uv run python pipeline/01_extract_docling.py
uv run python pipeline/02_parse_docling.py
uv run python pipeline/03_merge_docling.py
uv run python pipeline/04_review_hints.py
```

Step 01 takes about 60 to 70 minutes on CPU for 10 PDFs. Its output is reused, so run it again only when the PDFs change or the Docling options change.

## Parse step details

The Docling parse builds the subsection hierarchy from the heading levels and writes tables as text rows separated by ` | `. Roman-numbered headings such as `I. INTRODUCTION` are top-level sections. Front matter before the first body heading is dropped, because title, authors, and abstract come from Zotero. Sections named as junk (ACM reference format, CCS concepts, HAL citation notice, acknowledgements, biographies, references) are skipped until the next section heading. Text that repeats on at least three pages (running headers) and paragraphs that only hold a URL are removed. Line-break hyphenation such as `Real- Time` is joined. Formulas stay as LaTeX.

Manual corrections are read from `data/raw/manual/docling_fixes.json`, keyed by PDF file name, with `replace` (substring to correction) and `drop` (exact paragraph text) lists. They are applied at the end of the parse step. After changing this file, run steps 02 to 04 again.


## Data folder

`data/` is fully listed in `.gitignore`. The files contain full text and metadata from third-party publications. The scripts regenerate everything, so nothing of your own is lost. The exception is the Zotero export: it has to be exported again from Zotero manually.
