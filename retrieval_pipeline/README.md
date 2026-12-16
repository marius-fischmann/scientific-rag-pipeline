# Simple CPU retrieval pipeline

This folder is intentionally separate from the canonical corpus pipeline. It only
performs retrieval: it chunks the canonical papers, embeds the chunks locally, and
searches a local LanceDB database. It does not generate answers with an LLM.

## Run

From the repository root:

```bash
uv sync
uv run python retrieval_pipeline/00_run_all.py
uv run python retrieval_pipeline/03_search.py "How is concept drift detected in MLOps systems?" --top-k 5
```

The retrieved chunks are also saved to
`data/interim/retrieval_pipeline/last_retrieval.json`, including the query, score,
paper metadata, section, paragraph IDs, and full chunk text. Use `--output` to
choose another path:

```bash
uv run python retrieval_pipeline/03_search.py "Which papers discuss feature stores?" \
  --top-k 10 \
  --output data/scratch/retrieval_pipeline/feature_store_retrieval.json
```

The first index build downloads
`sentence-transformers/all-MiniLM-L6-v2`. The model then runs locally on CPU.
The chunks are stored in `data/interim/retrieval_pipeline/` and the index in
`data/processed/retrieval_pipeline/vector_db/`.

To rebuild individual steps:

```bash
uv run python retrieval_pipeline/01_chunk_corpus.py
uv run python retrieval_pipeline/02_build_index.py
```

## How the input is represented

Each JSONL line in the canonical corpus is one paper. A paper is not embedded as a
single vector because a single embedding would mix all topics and long texts would
be truncated by the embedding model. Instead, each abstract and section is split
into chunks of at most 180 words. Adjacent paragraphs are kept together when they
fit, so chunks preserve local context without exceeding the model's practical
input length.

Every chunk stores:

- the stable `doc_id` and paper metadata;
- the section hierarchy;
- the source paragraph IDs;
- the chunk text;
- a 384-dimensional embedding.

This makes every search result traceable to a paper and its original paragraphs.

## Search behavior

Both queries and chunks use the same embedding model. LanceDB ranks chunks by
cosine distance, and the search script prints the resulting similarity, paper,
section, and paragraph IDs. Retrieval quality should be evaluated with benchmark
questions before changing the chunk size, model, or ranking strategy.

For a production-oriented retrieval system, consider hybrid lexical plus vector
search, reranking, metadata filters, index versioning, and a separate evaluation
set. Keep the corpus build and retrieval index version tied together: after
`canonical_corpus.jsonl` changes, rerun the complete retrieval pipeline.
