from parse_pdf import extract_tables
from build_output import NON_PREPACK_COLUMNS
import re


def _cell_text(cell):
    if cell is None:
        return ""
    return str(cell).strip()


def extract_non_prepack_data(pdf):
    """Extract item rows for non-prepack PDFs.

    This looks for the header row containing 'STYLE' and 'COLOR', then
    takes the data rows (starting two rows after the header). For PO
    Summary style tables the data rows typically start at the STYLE
    column; to make them align with the final Excel schema we pad each
    row on the left with empty strings so the 'Style' cell lands under
    the expected 'Style' output column.
    """
    tables = extract_tables(pdf)
    # collect rows as dicts so we can merge fields from multiple tables
    extracted_rows = []

    def _find_and_merge(target_rows, new_row):
        """Find an existing row by Style/Label/Size and merge non-empty fields from new_row into it.

        Matching priority: Style+Size, then Label+Size. Returns True if merged.
        """
        def key(r):
            s = (r.get('Style') or '').strip().upper()
            l = (r.get('Label') or '').strip().upper()
            z = (r.get('Size') or '').strip().upper()
            return s, l, z

        new_s = (new_row.get('Style') or '').strip().upper()
        new_l = (new_row.get('Label') or '').strip().upper()
        new_z = (new_row.get('Size') or '').strip().upper()

        # try Style+Size first
        if new_s and new_z:
            for existing in target_rows:
                es, el, ez = key(existing)
                if es == new_s and ez == new_z:
                    # merge fields preferring non-empty values from new_row
                    for k, v in new_row.items():
                        if v is not None and str(v).strip() != "":
                            existing[k] = v
                    return True

        # fallback to Label+Size
        if new_l and new_z:
            for existing in target_rows:
                es, el, ez = key(existing)
                if el == new_l and ez == new_z:
                    for k, v in new_row.items():
                        if v is not None and str(v).strip() != "":
                            existing[k] = v
                    return True

        return False

    # find where 'Style' is in the output schema so we can left-pad rows
    try:
        style_col_index = NON_PREPACK_COLUMNS.index('Style')
    except Exception:
        style_col_index = 0

    for t in tables:
        for i, row in enumerate(t):
            # case-insensitive compare for header tokens
            up = [ (c or '').upper() for c in row ]
            # If this table contains a detailed PO Summary header (seen in
            # some PDFs) with columns including 'UPC/EAN' and 'INNER'/'CASE',
            # parse it using the known column layout.
            if any('UPC' in (c or '').upper() for c in row) or any('PO SUMMARY' in (c or '').upper() for c in row):
                # header row detected; determine where data starts. Some tables
                # have a two-row header (header + subheader), so skip the next
                # row if it looks like continuation (contains tokens like 'CODE' or 'SKU').
                header_index = i
                data_start = i + 1
                if (i + 1) < len(t):
                    next_row = [ (c or '').upper() for c in t[i+1] ]
                    if any(token in ('CODE', 'SKU', 'PRICE', 'PACK', 'INNER', 'CASE') for token in next_row):
                        data_start = i + 2

                j = data_start
                while j < len(t):
                    r = t[j]
                    # stop on an empty row
                    nonempties = [c for c in r if (c and str(c).strip())]
                    if not nonempties:
                        j += 1
                        continue
                    # detect totals row: often style cell empty and CTNo/TOTAL present
                    # if row looks like totals (few non-empty but numeric totals), break
                    numeric_cells = [re.sub(r"[^0-9]", "", str(c)) for c in r if c and re.search(r"\d", str(c))]
                    if len(nonempties) <= 3 and len(numeric_cells) >= 2:
                        break

                    def safe(cell_list, idx):
                        try:
                            v = cell_list[idx]
                            return v if v is not None else ""
                        except Exception:
                            return ""

                    style = lambda idx: _cell_text(safe(r, idx))

                    # allow rows where style (col 0) is blank but label (col 1)
                    # contains the identifier (some tables put STYLE in a prior
                    # table row). Skip only if both are empty or clearly a header.
                    main0 = style(0)
                    label_cell = style(1)
                    if (not main0 and not label_cell) or (main0.upper() in ('STYLE',) and label_cell.upper() in ('', 'LABEL')):
                        j += 1
                        continue

                    row_map = {c: '' for c in NON_PREPACK_COLUMNS}
                    row_map['Style'] = style(0)
                    row_map['Label'] = style(1)
                    row_map['Color Code'] = style(2)
                    row_map['Color'] = style(3)
                    row_map['Description'] = style(4)
                    row_map['DIM'] = style(5)
                    row_map['Size'] = style(6)
                    row_map['MSRP Price'] = style(9)
                    row_map['Master UPC'] = style(10)
                    row_map['Item No'] = style(12)
                    row_map['Inner Pack'] = style(13)
                    row_map['Case Pack'] = style(14)
                    row_map['CT No'] = style(15)
                    row_map['Qty'] = style(16)

                    # merge with existing row if possible, otherwise append
                    if not _find_and_merge(extracted_rows, row_map):
                        extracted_rows.append(row_map)
                    j += 1
                # finished parsing this header, move to next table
                break
            # detect a header row that contains a date (e.g., '10/10/2024')
            if any(re.search(r"\d{1,2}/\d{1,2}/\d{4}", str(c) or "") for c in row):
                header_index = i
                data_start = header_index + 1
                # quick validation: ensure the first data row looks like a style row
                # (e.g. contains a token like PSP25V9B-16741). If not, skip this header.
                first_data = t[data_start] if data_start < len(t) else None
                def _cell_val(cell_list, idx):
                    try:
                        v = cell_list[idx]
                        return v if v is not None else ""
                    except Exception:
                        return ""
                fd0 = _cell_text(_cell_val(first_data, 0)) if first_data else ''
                # if the first data cell is a literal header label like 'STYLE'
                # or other column headings, skip this candidate header. Some
                # PDFs contain a date line followed by the table column labels
                # — we must not treat those labels as product rows.
                header_tokens = set(['STYLE', 'LABEL', 'COLOR', 'COLOR NAME', 'SIZE', 'DESCRIPTION', 'DIM', 'MSRP', 'PREPACK', 'UPC/EAN'])
                if fd0.upper() in header_tokens:
                    continue
                # require a style-like token (contain a dash with digits or be
                # an alphanumeric code of reasonable length). This avoids
                # accidentally treating header labels as product styles.
                if not (re.search(r"[A-Z0-9]+-[0-9]+", fd0) or re.search(r"[A-Z0-9]{6,}", fd0)):
                    continue
                # process alternating rows: odd (data) then even (secondary)
                j = data_start
                while j < len(t):
                    main = t[j]
                    # locate potential totals row after data rows
                    nonempties = [c for c in main if (c and str(c).strip())]
                    numeric_tokens = [re.sub(r"[^0-9]", "", str(c)) for c in main if (c and re.search(r"\d", str(c)))]
                    numeric_tokens = [tkn for tkn in numeric_tokens if tkn]
                    if len(nonempties) == 0:
                        j += 1
                        continue
                    if len(nonempties) <= 3 and len(numeric_tokens) >= 2:
                        break

                    # secondary row may follow
                    sec = t[j+1] if (j+1) < len(t) else None

                    def safe(cell_list, idx):
                        try:
                            v = cell_list[idx]
                            return v if v is not None else ""
                        except Exception:
                            return ""

                    style = _get = lambda idx: (_cell_text(safe(main, idx)))
                    # ensure main row looks like a product/style row
                    main0 = _cell_text(safe(main, 0))
                    # filter out obvious header rows that may have been picked up
                    if main0.upper() in header_tokens:
                        j += 1
                        continue
                    if not (re.search(r"[A-Z0-9]+-[0-9]+", main0) or re.search(r"[A-Z0-9]{6,}", main0)):
                        # not a product row; advance one row and continue
                        j += 1
                        continue

                    # build row dict aligned to NON_PREPACK_COLUMNS
                    row_map = {c: '' for c in NON_PREPACK_COLUMNS}
                    row_map['Style'] = style(0)
                    row_map['Label'] = style(1)
                    row_map['Color Code'] = style(2)
                    row_map['Color'] = style(3)
                    row_map['Description'] = style(4)
                    row_map['DIM'] = style(5)
                    # size often at index 7
                    row_map['Size'] = style(7)
                    # qty often at index 8
                    row_map['Qty'] = style(8)
                    # HTS may be last cell
                    last_nonempty = ''
                    for c in reversed(main):
                        if c and str(c).strip():
                            last_nonempty = str(c).strip()
                            break
                    # heuristics: if last_nonempty looks numeric and >6 digits, treat as HTS
                    if re.match(r"^\d{6,}$", last_nonempty):
                        row_map['HTS#'] = last_nonempty
                    # Map commonly found indices to the expected output keys.
                    # Based on observed tables: index 11 often contains UPC/EAN
                    # (numeric barcode). Item No may follow at index 12. Inner/Case
                    # pack and CT No often occupy subsequent indices.
                    row_map['Master UPC'] = style(11) or ''
                    row_map['Item No'] = style(12) or ''
                    row_map['Inner Pack'] = style(13) or ''
                    row_map['Case Pack'] = style(14) or ''
                    row_map['CT No'] = style(15) or ''
                    # MSRP often at index 9 or 10
                    row_map['MSRP Price'] = style(9) or style(10) or ''

                    # secondary color extraction from sec row if present
                    if sec:
                        for c in sec:
                            if c and 'SECONDARY COLOR' in str(c).upper():
                                parts = re.split(r':', str(c), maxsplit=1)
                                if len(parts) > 1:
                                    row_map['Secondary Color'] = parts[1].strip()
                                else:
                                    row_map['Secondary Color'] = re.sub(r'SECONDARY\s+COLOR\s*[:\-]?\s*', '', str(c), flags=re.IGNORECASE).strip()
                                break

                    # append as list aligned to columns order
                    # merge with existing row if possible, otherwise append
                    if not _find_and_merge(extracted_rows, row_map):
                        extracted_rows.append(row_map)

                    # move to next pair
                    j += 2

    # convert dict rows to ordered lists matching NON_PREPACK_COLUMNS
    out = []
    for r in extracted_rows:
        out.append([ r.get(c, '') for c in NON_PREPACK_COLUMNS ])
    return out, {}
