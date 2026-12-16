from pathlib import Path

import lancedb
from sentence_transformers import SentenceTransformer


VECTOR_DB_PATH = Path("data/processed/retrieval_pipeline/vector_db")
TABLE_NAME = "paper_chunks"
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


def search(query, top_k):
    if top_k < 1:
        raise ValueError("top_k must be at least 1")
    if not VECTOR_DB_PATH.exists():
        raise FileNotFoundError(
            f"Vector database not found: {VECTOR_DB_PATH}. "
            "Run 02_build_index.py first."
        )

    model = SentenceTransformer(MODEL_NAME, device="cpu")
    query_vector = model.encode(
        query,
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    database = lancedb.connect(str(VECTOR_DB_PATH))
    table = database.open_table(TABLE_NAME)
    return (
        table.search(query_vector.tolist(), vector_column_name="vector")
        .metric("cosine")
        .limit(top_k)
        .to_list()
    )
