import json
from pathlib import Path

from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption

PDF_DIR = Path("data/raw/pdfs")
RESULTS_DIR = Path("data/interim/corpus_pipeline/docling")


def build_converter():
    options = PdfPipelineOptions(do_formula_enrichment=True, do_code_enrichment=True, do_table_structure=True)
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def main():
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    converter = build_converter()
    pdf_paths = sorted(PDF_DIR.glob("*.pdf"))
    for index, pdf_path in enumerate(pdf_paths, start=1):
        print(f"[{index}/{len(pdf_paths)}] {pdf_path.name}")
        result = converter.convert(pdf_path)
        if result.status != ConversionStatus.SUCCESS:
            print(f"  failed: {result.status}")
            continue
        output_path = RESULTS_DIR / f"{pdf_path.stem}.json"
        with output_path.open("w", encoding="utf-8") as f:
            json.dump(result.document.export_to_dict(), f, ensure_ascii=False)
    print(f"{len(pdf_paths)} PDFs processed into {RESULTS_DIR}")


if __name__ == "__main__":
    main()
