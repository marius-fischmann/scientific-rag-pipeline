import json
from pathlib import Path

import pymupdf4llm

PDF_DIR = Path("data/raw/pdfs")
RESULTS_DIR = Path("data/interim/pymupdf4llm")


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    pdf_paths = sorted(PDF_DIR.glob("*.pdf"))
    for index, pdf_path in enumerate(pdf_paths, start=1):
        print(f"[{index}/{len(pdf_paths)}] {pdf_path.name}")
        pages = pymupdf4llm.to_markdown(str(pdf_path), page_chunks=True)
        output = {
            "pdf_metadata": pages[0]["metadata"] if pages else {},
            "pages": [{"page": page["metadata"]["page_number"], "markdown": page["text"]} for page in pages],
        }
        output_path = RESULTS_DIR / f"{pdf_path.stem}.json"
        with output_path.open("w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False)
    print(f"{len(pdf_paths)} PDFs processed into {RESULTS_DIR}")


if __name__ == "__main__":
    main()
