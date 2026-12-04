import os
from pathlib import Path

from grobid_client.grobid_client import GrobidClient

CONFIG_PATH = Path("corpus_creation_pipeline/grobid/grobid_config.json")
GROBID_SERVER = os.environ.get("GROBID_SERVER", "http://localhost:8070")
PDF_DIR = Path("data/raw/korpus_paper_pdfs_full")
RESULTS_DIR = Path("data/interim/grobid")
# Low concurrency: with 10 parallel requests GROBID exceeded the client timeout.
CONCURRENCY = 2


def main():
    pdf_paths = sorted(PDF_DIR.glob("*.pdf"))
    # The client opens its log file from the config before it writes any output.
    (RESULTS_DIR / "logs").mkdir(parents=True, exist_ok=True)
    client = GrobidClient(grobid_server=GROBID_SERVER, config_path=str(CONFIG_PATH))
    # Remove old results so a failed document cannot silently keep its previous output.
    for path in pdf_paths:
        for suffix in (".json", ".grobid.tei.xml"):
            (RESULTS_DIR / f"{path.stem}{suffix}").unlink(missing_ok=True)
    client.process_paths(
        service="processFulltextDocument",
        inputs=[str(path) for path in pdf_paths],
        output=str(RESULTS_DIR),
        n=CONCURRENCY,
        consolidate_header=False,
        consolidate_citations=False,
        include_raw_citations=True,
        force=True,
        json_output=True,
    )
    missing = [path.name for path in pdf_paths if not (RESULTS_DIR / f"{path.stem}.json").exists()]
    if missing:
        raise RuntimeError(f"GROBID produced no output for {len(missing)} PDF(s): {', '.join(missing)}")
    print(f"{len(pdf_paths)} PDFs processed into {RESULTS_DIR}")


if __name__ == "__main__":
    main()
