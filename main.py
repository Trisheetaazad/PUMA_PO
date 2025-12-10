import os
import pdfplumber
from detect_prepack import detect_prepack
from extract_common import extract_common_fields
from extract_prepack import extract_prepack_data
from extract_without_prepack import extract_non_prepack_data
from clean_data import clean_rows
from build_output import build_dataframe
import pandas as pd

INPUT_DIR = "input_pdfs"
OUTPUT_DIR = "output_excels"

def process_pdf(pdf_path):
    # Always attempt to produce one output file per input PDF.
    base_pdf = os.path.splitext(os.path.basename(pdf_path))[0]
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    try:
        with pdfplumber.open(pdf_path) as pdf:
            full_text = "\n".join(page.extract_text() or "" for page in pdf.pages)

            # 1. detect prepack or not
            is_prepack = detect_prepack(full_text)

            # 2. Extract common fields (PO No etc) using the pdf object for reliable table parsing
            common = extract_common_fields(full_text, pdf)

            # 3. Extract rows depending on prepack flag
            if is_prepack:
                rows, extra_common = extract_prepack_data(pdf)
            else:
                rows, extra_common = extract_non_prepack_data(pdf)

            if extra_common:
                for key, value in extra_common.items():
                    if value:
                        common[key] = value

        # 4. Clean data rows
        rows = clean_rows(rows)

        # 5. Build dataframe with correct columns
        df = build_dataframe(rows, common, is_prepack)

        # Build filename: prefix with 'output_' and use the original PDF base name
        filename = f"output_{base_pdf}.xlsx"
    except Exception as e:
        # On any error, create a minimal dataframe describing the error so one output is produced.
        import traceback
        tb = traceback.format_exc()
        df = pd.DataFrame([{
            "pdf": base_pdf,
            "error": str(e),
            "traceback": tb
        }])
        filename = f"output_ERROR_{base_pdf}.xlsx"

    # Write output (either real data or error description). Overwrite existing
    # file if present (do not create new suffixed files).
    output_path = os.path.join(OUTPUT_DIR, filename)
    df.to_excel(output_path, index=False)
    print(f"✔ Created: {output_path}")

def main():
    pdf_files = [
        f for f in os.listdir(INPUT_DIR)
        if f.lower().endswith(".pdf")
    ]

    if not pdf_files:
        print(f"No PDF files found in {INPUT_DIR}")
        return

    for pdf in pdf_files:
        pdf_path = os.path.join(INPUT_DIR, pdf)
        process_pdf(pdf_path)

if __name__ == "__main__":
    main()
