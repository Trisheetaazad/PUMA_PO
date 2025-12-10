import pandas as pd

PREPACK_COLUMNS = [
    "P/O Number","Maker","Issue Date","Agent Code","Agent","Agent Address",
    "Seller Code","Seller","Seller Address","Ship to Code","Ship To","Ship to Address",
    "EX-FTY","ETD","ETA","Customer","Terms","Transport Method",
    "Shipping Terms","Prepack Style","Description","Season","Shipping Port","Port of Entry",
    "Ref No","HTS#","Currency","Label","Color Code","Color","Secondary Color",
    "Item No","DIM","Size","Master UPC","UPC/EAN","Inner Pack","Case Pack",
    "CT No","Qty","Unit Cost","Total Cost","MSRP Price",
        "Total CTN","Total Qty (Style)","Total Cost (Style)",
    "Total Qty (PO)","PO Amount"
]

NON_PREPACK_COLUMNS = [
    "P/O Number","Maker","Issue Date","Agent Code","Agent","Agent Address",
    "Seller Code","Seller","Seller Address","Ship to Code","Ship To","Ship to Address",
    "EX-FTY","ETD","ETA","Customer","Terms","Transport Method",
    "Shipping Terms","Style","Description","Season","Shipping Port","Port of Entry",
    "Ref No","HTS#","Currency","Label","Color Code","Color","Secondary Color",
    "Item No","DIM","Size","Master UPC","Inner Pack","Case Pack",
    "CT No","Qty","Unit Cost","Total Cost","MSRP Price",
        "Total CTN","Total Qty (Style)","Total Cost (Style)",
    "Total Qty (PO)","PO Amount"
]

def build_dataframe(rows, common, is_prepack):
    columns = PREPACK_COLUMNS if is_prepack else NON_PREPACK_COLUMNS

    # If raw rows were extracted by the row extractor prefer them. If not,
    # fall back to synthesized `po_summary_lines` parsed earlier. This lets
    # `extract_without_prepack` handle alternating-row layouts while still
    # using `po_summary_lines` when available.
    if rows and len(rows) > 0:
        # Filter out header/trailer rows that sometimes get captured as 'rows'
        # by ensuring that at least one product column is present and the row
        # isn't a literal header like 'STYLE'/'LABEL'.
        cleaned = []
        style_i = columns.index('Style') if 'Style' in columns else None
        label_i = columns.index('Label') if 'Label' in columns else None
        item_i = columns.index('Item No') if 'Item No' in columns else None
        upc_i = None
        for candidate in ('UPC/EAN', 'Master UPC'):
            if candidate in columns:
                upc_i = columns.index(candidate)
                break
        for r in rows:
            # normalize to strings
            sval = ''
            lval = ''
            ival = ''
            uval = ''
            try:
                if style_i is not None and style_i < len(r):
                    sval = str(r[style_i]).strip()
                if label_i is not None and label_i < len(r):
                    lval = str(r[label_i]).strip()
                if item_i is not None and item_i < len(r):
                    ival = str(r[item_i]).strip()
                if upc_i is not None and upc_i < len(r):
                    uval = str(r[upc_i]).strip()
            except Exception:
                pass
            if sval.upper() in ('', 'STYLE', 'REVISION', 'REVISION DATE') and lval.upper() in ('', 'LABEL') and ival == '' and uval == '':
                continue
            cleaned.append(r)
        df = pd.DataFrame(cleaned)
    elif (not is_prepack) and common.get('po_summary_lines'):
        synthesized = []
        for ent in common.get('po_summary_lines'):
            # create an empty row mapping for the expected columns
            row = {c: '' for c in columns}
            # map keys from the parsed PO summary entry into output columns
            # common entry keys: style,label,color_code,color,description,dim,size,msrp,upc_ean,itemno,inner,case,ctno,total
            row['Style'] = ent.get('style', '')
            row['Label'] = ent.get('label', '')
            row['Color Code'] = ent.get('color_code', '')
            row['Color'] = ent.get('color', '')
            row['Description'] = ent.get('description', '')
            row['DIM'] = ent.get('dim', '')
            row['Size'] = ent.get('size', '')
            # MSRP may come as '$30.00' or similar
            row['MSRP Price'] = ent.get('msrp', '')
            upc_key = 'UPC/EAN' if 'UPC/EAN' in row else 'Master UPC'
            row[upc_key] = ent.get('upc_ean', '')
            row['Item No'] = ent.get('itemno', '')
            row['Inner Pack'] = ent.get('inner', '')
            row['Case Pack'] = ent.get('case', '')
            row['CT No'] = ent.get('ctno', '')
            # the parsed 'total' from the row represents quantity for that line
            row['Qty'] = ent.get('total', '')
            # secondary color and HTS if available
            row['Secondary Color'] = ent.get('secondary_color', '')
            row['HTS#'] = ent.get('hts', '')
            synthesized.append(row)
        # create dataframe from synthesized rows (preserve column order)
        df = pd.DataFrame(synthesized, columns=columns)
    else:
        df = pd.DataFrame(rows)

    # If there are no extracted rows, create a single empty row so common
    # fields (P/O Number, Issue Date, Ship to, etc.) are still written into
    # the final Excel. Previously an empty DataFrame would result in an
    # output file with zero rows and missing common fields.
    if df.empty:
        # create one row with the expected number of columns filled with empty strings
        df = pd.DataFrame([ [""] * len(columns) ])

    # If rows have fewer columns than expected, add empty columns to match the schema.
    if df.shape[1] < len(columns):
        for i in range(df.shape[1], len(columns)):
            df[i] = ""

    # Build column names: map the first N columns to our expected names.
    # If there are extra columns beyond the expected schema, they'll be ignored.
    col_names = columns + [f"extra_{i}" for i in range(max(0, df.shape[1] - len(columns)))]
    df.columns = col_names[: df.shape[1]]

    # Reindex to ensure all expected columns exist in order; missing values become empty strings.
    df = df.reindex(columns=columns).fillna("")

    # Insert common fields into each row
    for col, val in common.items():
        if col == "po_number":
            df["P/O Number"] = val
        elif col == "supplier_no":
            df["Maker"] = val
        elif col == "agent_code":
            df["Agent Code"] = val
        elif col == "agent":
            df["Agent"] = val
        elif col == "agent_address":
            df["Agent Address"] = val
        elif col == "seller_code":
            df["Seller Code"] = val
        elif col == "seller":
            df["Seller"] = val
        elif col == "seller_address":
            df["Seller Address"] = val
        elif col == "ex_fty":
            df["EX-FTY"] = val
        elif col == "etd":
            df["ETD"] = val
        elif col == "eta":
            df["ETA"] = val
        elif col == "customer":
            df["Customer"] = val
        elif col == "terms":
            df["Terms"] = val
        elif col == "shipping_terms":
            df["Shipping Terms"] = val
        elif col == "transport_method":
            df["Transport Method"] = val
        elif col == "season":
            df["Season"] = val
        elif col == "shipping_port":
            df["Shipping Port"] = val
        elif col == "port_of_entry":
            df["Port of Entry"] = val
        elif col == "ref_no":
            df["Ref No"] = val
        elif col == "issue_date":
            df["Issue Date"] = val
        elif col == "ship_to_code":
            df["Ship to Code"] = val
        elif col == "ship_to_name":
            df["Ship To"] = val
        elif col == "ship_to_address":
            df["Ship to Address"] = val
        elif col == "currency":
            df["Currency"] = val
        elif col == "total_ctn":
            # if present, write total cartons into a visible column; there is not
            # an exact 'Total Ctn' header in the schema, so we populate the
            # workbook's 'Total Qty (Style)' column and 'Total Qty (PO)' as well
            # to ensure the totals are surfaced.
            try:
                df["Total CTN"] = val
            except Exception:
                pass
        elif col == "total_qty":
            try:
                df["Total Qty (PO)"] = val
            except Exception:
                pass
        elif col == "po_amount":
            try:
                df["PO Amount"] = val
            except Exception:
                pass

    return df
