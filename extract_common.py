import re
from typing import Optional


def _cell_text(cell):
    if cell is None:
        return ""
    return str(cell).strip()


def extract_common_fields(text: str, pdf=None) -> dict:
    """
    Extract common fields (po_number, issue_date, supplier_no, ship_to code and address)
    Prefer extracting from the pdf object (page + tables) when provided for reliable results.

    Returns a dict with keys: po_number, issue_date, supplier_no
    """
    fields = {
        "po_number": None,
        "issue_date": None,
        "supplier_no": None,
        "agent_code": None,
        "agent": None,
        "agent_address": None,
        "seller_code": None,
        "seller": None,
        "seller_address": None,
        "ex_fty": None,
        "etd": None,
        "eta": None,
        "customer": None,
        "terms": None,
        "shipping_terms": None,
        "season": None,
        "shipping_port": None,
        "port_of_entry": None,
        "ref_no": None,
        "currency": None,
        "transport_method": None,
        "po_summary_lines": None,
        "total_ctn": None,
        "total_qty": None,
        "ship_to_code": None,
        "ship_to_address": None,
        "ship_to_name": None,
    }

    # Extract currency from plain text (both prepack and non-prepack)
    # Only populate when the explicit keyword 'Currency:' is present. Otherwise leave blank.
    if text:
        m = re.search(r"currency\s*:\s*([^\s,;]+)", text, re.IGNORECASE)
        if m:
            fields["currency"] = m.group(1).strip()

    # If a pdf object is provided, scan all pages' tables and look for rows
    # that contain the keywords. This is more robust across prepack/non-prepack PDFs.
    # NOTE: previous approach attempted to select a single "target page" by
    # searching for MAKER/AGENT/SELLER/SHIP TO in the page text. That logic
    # caused misses when the keywords appeared on different pages; per request
    # we no longer try to pick a page index. The old selection logic is
    # commented out below for reference (kept intentionally as a comment):
    #
    # target_page_index = None
    # for i, page in enumerate(pdf.pages):
    #     try:
    #         ptext = page.extract_text() or ""
    #     except Exception:
    #         ptext = ""
    #     upper = ptext.upper()
    #     if all(k in upper for k in ["MAKER:", "AGENT:", "SELLER:", "SHIP TO:"]):
    #         target_page_index = i
    #         break
    #
    # if target_page_index is not None:
    #     page = pdf.pages[target_page_index]
    #     tables = page.extract_tables()
    #     # ... then process tables on that page only
    if pdf is not None:
        # helper to decide whether a string looks like a ship-to code
        def _looks_like_code(s: str) -> bool:
            if not s:
                return False
            s2 = re.sub(r"\s+", "", str(s)).upper()
            # prefer tokens with a hyphen, e.g. ULD-C6
            if re.search(r"[A-Z0-9]+-[A-Z0-9]+", s2):
                return True
            # short alpha-numeric tokens with both letters and digits are likely codes
            if len(s2) <= 8 and re.search(r"[A-Z]", s2) and re.search(r"[0-9]", s2):
                return True
            return False

        po_header_table_seen = False
        for page in pdf.pages:
            tables = []
            try:
                tables = page.extract_tables() or []
            except Exception:
                tables = []

            for table in tables:
                if not po_header_table_seen:
                    # Identify PO header table and capture ship-to name from its last row
                    has_po_header = any(
                        (cell and isinstance(cell, str) and ('P/O NUMBER' in cell.upper() or 'PO NUMBER' in cell.upper()))
                        for row in table for cell in row
                    )
                    if has_po_header:
                        po_header_table_seen = True
                        last_row = table[-1] if table else []
                        ship_to_candidate = None
                        for cell in last_row:
                            cell_text = _cell_text(cell)
                            if cell_text:
                                ship_to_candidate = cell_text
                                break
                        if ship_to_candidate:
                            ship_to_candidate = ship_to_candidate.split("\n", 1)[0].strip()
                            if ship_to_candidate:
                                fields["ship_to_name"] = ship_to_candidate

                # --- PO Summary detection (non-prepack) ---
                # Look for a table that contains 'PO SUMMARY' and then map header
                # indices for the columns requested (STYLE, LABEL, COLOR, COLOR NAME,
                # DESCRIPTION, DIM, SIZE, MSRP, UPC/EAN, ITEMNO, INNER, CASE, CTNo, TOTAL)
                # Then collect data rows (all rows except the trailing totals row).
                try:
                    found_po_summary = any('PO SUMMARY' in (_cell_text(c).upper()) for row in table for c in row if c)
                except Exception:
                    found_po_summary = False
                if found_po_summary:
                    # find header row that contains STYLE (and optionally LABEL)
                    header_idx = None
                    for i, row in enumerate(table):
                        norm = [(_cell_text(c)).upper() for c in row]
                        if any('STYLE' == c or 'STYLE' in c for c in norm):
                            header_idx = i
                            break
                    if header_idx is not None:
                        # data usually starts two rows after the 'STYLE' header row (handles subheaders)
                        data_start = header_idx + 2
                        header_row = table[header_idx]

                        # Build a mapping from canonical column keys to indices.
                        col_map = {}
                        # We'll track color occurrences to map first -> color_code, second -> color
                        color_positions = []
                        for idx, cell in enumerate(header_row):
                            ctxt = _cell_text(cell).upper()
                            if not ctxt:
                                continue
                            # exact matching rules (favor longer names)
                            if 'STYLE' in ctxt and 'style' not in col_map:
                                col_map['style'] = idx
                            elif 'LABEL' in ctxt and 'label' not in col_map:
                                col_map['label'] = idx
                            elif 'COLOR NAME' in ctxt and 'color' not in col_map:
                                col_map['color'] = idx
                            elif 'COLOR' in ctxt:
                                color_positions.append(idx)
                            elif 'DESCRIPTION' in ctxt and 'description' not in col_map:
                                col_map['description'] = idx
                            elif 'DIM' in ctxt and 'dim' not in col_map:
                                col_map['dim'] = idx
                            elif 'SIZE' in ctxt and 'size' not in col_map:
                                col_map['size'] = idx
                            elif 'MSRP' in ctxt and 'msrp' not in col_map:
                                col_map['msrp'] = idx
                            elif 'HTS' in ctxt and 'hts' not in col_map:
                                col_map['hts'] = idx
                            elif 'UPC' in ctxt and 'upc_ean' not in col_map:
                                col_map['upc_ean'] = idx
                            elif ('ITEMNO' in ctxt or 'ITEM NO' in ctxt or 'ITEM' in ctxt) and 'itemno' not in col_map:
                                col_map['itemno'] = idx
                            elif 'INNER' in ctxt and 'inner' not in col_map:
                                col_map['inner'] = idx
                            elif 'CASE' in ctxt and 'case' not in col_map:
                                col_map['case'] = idx
                            elif 'CTNO' in ctxt or 'CT NO' in ctxt or 'CARTON' in ctxt and 'ctno' not in col_map:
                                col_map['ctno'] = idx
                            elif 'TOTAL' in ctxt and 'total' not in col_map:
                                # there can be multiple 'TOTAL' columns; we'll capture the first
                                col_map.setdefault('total', idx)

                        # assign color positions: first -> color_code, second -> color (if present)
                        if color_positions:
                            col_map.setdefault('color_code', color_positions[0])
                        if len(color_positions) >= 2:
                            col_map.setdefault('color', color_positions[1])

                        # Now collect data rows until we encounter the totals row.
                        po_lines = []
                        totals_row = None
                        for r in range(data_start, len(table)):
                            row = table[r]
                            # Determine if this is a totals row: few non-empty cells and at least two numeric tokens
                            nonempties = [c for c in row if _cell_text(c).strip()]
                            numeric_tokens = [re.sub(r"[^0-9]", "", _cell_text(c)) for c in row if _cell_text(c).strip()]
                            numeric_tokens = [t for t in numeric_tokens if t]
                            if len(nonempties) <= 3 and len(numeric_tokens) >= 2:
                                totals_row = row
                                break

                            # build an entry using the mapped indices
                            entry = {
                                'style': '', 'label': '', 'color_code': '', 'color': '', 'description': '',
                                'dim': '', 'size': '', 'msrp': '', 'upc_ean': '', 'itemno': '',
                                'inner': '', 'case': '', 'ctno': '', 'total': '', 'secondary_color': '', 'hts': ''
                            }
                            for key, idx in col_map.items():
                                try:
                                    if idx < len(row):
                                        entry[key] = _cell_text(row[idx])
                                except Exception:
                                    entry[key] = ''

                            # look for a following row that contains 'Secondary Color:'
                            next_idx = r + 1
                            if next_idx < len(table):
                                next_row = table[next_idx]
                                for cell in next_row:
                                    cell_txt = _cell_text(cell)
                                    if not cell_txt:
                                        continue
                                    up = cell_txt.upper()
                                    if 'SECONDARY COLOR' in up:
                                        # extract the part after ':' if present
                                        parts = re.split(r':', cell_txt, maxsplit=1)
                                        if len(parts) > 1 and parts[1].strip():
                                            entry['secondary_color'] = parts[1].strip()
                                        else:
                                            # fallback: take everything after the keyword
                                            m = re.search(r'SECONDARY\s+COLOR\s*[:\-]?\s*(.*)', cell_txt, re.IGNORECASE)
                                            if m:
                                                entry['secondary_color'] = m.group(1).strip()
                                        break

                            # Only append rows that contain at least one non-empty mapped value
                            if any(entry[k] for k in entry):
                                po_lines.append(entry)

                        # parse totals_row for total_ctn and total_qty
                        total_ctn = None
                        total_qty = None
                        if totals_row is not None:
                            nums = []
                            for c in totals_row:
                                t = _cell_text(c).strip()
                                if t and re.search(r"\d", t):
                                    nums.append(re.sub(r"[^0-9]", "", t))
                            if len(nums) >= 2:
                                total_ctn = nums[0]
                                total_qty = nums[1]
                            # attempt to detect currency token in the totals row
                            if fields.get('currency') is None:
                                for c in totals_row:
                                    t = _cell_text(c).strip()
                                    if not t:
                                        continue
                                    # common 3-letter ISO currencies or '$' symbol
                                    mcurr = re.search(r"\b([A-Z]{3})\b", t)
                                    if mcurr:
                                        token = mcurr.group(1).upper()
                                        # accept likely currency tokens
                                        if token in ('USD','EUR','GBP','AUD','CAD','JPY','CNY','HKD','SGD'):
                                            fields['currency'] = token
                                            break
                                    # fallback: look for standalone dollar sign
                                    if re.search(r"\$", t):
                                        fields['currency'] = '$'
                                        break

                        if po_lines:
                            fields['po_summary_lines'] = po_lines
                        if total_ctn:
                            fields['total_ctn'] = total_ctn
                        if total_qty:
                            fields['total_qty'] = total_qty
                # --- detect EX-FTY header table and extract shipment-related fields ---
                # Look for a header row that contains 'EX-FTY' and then collect values
                # for the columns of interest by scanning downward until a non-empty
                # cell is found for each header index.
                header_row_idx = None
                for hr_idx, hr in enumerate(table):
                    norm_hr = [(_cell_text(c)).upper() for c in hr]
                    if any('EX-FTY' in c for c in norm_hr):
                        header_row_idx = hr_idx
                        header_row = hr
                        break
                if header_row_idx is not None:
                    # map target headers to canonical keys and find their indices
                    target_headers = {
                        'EX-FTY': 'ex_fty',
                        'ETD': 'etd',
                        'ETA': 'eta',
                        'CUSTOMER': 'customer',
                        'TERMS': 'terms',
                        'SHIPPING TERMS': 'shipping_terms',
                        'SEASON': 'season',
                        'SHIPPING PORT': 'shipping_port',
                        'PORT OF ENTRY': 'port_of_entry',
                        'REF NO': 'ref_no'
                    }
                    idx_map = {}
                    # match longer header names first to avoid short names matching inside longer ones
                    headers_sorted = sorted(target_headers.items(), key=lambda x: -len(x[0]))
                    for i, cell in enumerate(header_row):
                        t = _cell_text(cell).upper()
                        for hdr, key in headers_sorted:
                            if hdr in t:
                                idx_map[key] = i
                                break

                    # For each found index, scan subsequent rows until a non-empty value
                    # is found (skip empty/None/"" rows). Limit scan to next 10 rows.
                    for key, col_idx in idx_map.items():
                        val = None
                        for rr in range(header_row_idx + 1, min(len(table), header_row_idx + 11)):
                            row = table[rr]
                            # guard if row shorter
                            if col_idx < len(row):
                                cell = _cell_text(row[col_idx])
                                if cell and cell.strip() != "":
                                    val = cell.strip()
                                    break
                        if val:
                            fields[key] = val

                # detect if this table contains a P/O header so we can use
                # this same table's last rows to find the ship-to address
                table_has_po = False
                for r_idx, row in enumerate(table):
                    # create both raw and normalized forms
                    raw = [(_cell_text(c)) for c in row]
                    norm = [c.upper() for c in raw]

                    # --- PO NUMBER detection ---
                    for c_idx, cell in enumerate(norm):
                        if "P/O" in cell or "PO NUMBER" in cell or cell.replace(" ", "") == "P/ONUMBER" or "P/O NUMBER" in cell:
                            # Prefer numeric token in the same row: search all cells for digits
                            table_has_po = True
                            po_val = None
                            for v in raw:
                                if v and re.search(r"\d{3,}", v):
                                    po_val = re.search(r"(\d{3,})", v).group(1)
                                    break
                            # if not found, search to the right of the found keyword
                            if not po_val:
                                for j in range(c_idx + 1, len(raw)):
                                    v = raw[j]
                                    if v and re.search(r"\d{3,}", v):
                                        po_val = re.search(r"(\d{3,})", v).group(1)
                                        break
                            # as a last resort search leftwards
                            if not po_val:
                                for j in range(c_idx - 1, -1, -1):
                                    v = raw[j]
                                    if v and re.search(r"\d{3,}", v):
                                        po_val = re.search(r"(\d{3,})", v).group(1)
                                        break
                            # fallback: sometimes the table is vertical (label on one row,
                            # value on the next). Check the cell directly below or above.
                            if not po_val:
                                # cell below
                                try:
                                    if r_idx + 1 < len(table) and c_idx < len(table[r_idx + 1]):
                                        below = _cell_text(table[r_idx + 1][c_idx])
                                        if below and re.search(r"\d{3,}", below):
                                            po_val = re.search(r"(\d{3,})", below).group(1)
                                except Exception:
                                    pass
                            if not po_val:
                                # cell above
                                try:
                                    if r_idx - 1 >= 0 and c_idx < len(table[r_idx - 1]):
                                        above = _cell_text(table[r_idx - 1][c_idx])
                                        if above and re.search(r"\d{3,}", above):
                                            po_val = re.search(r"(\d{3,})", above).group(1)
                                except Exception:
                                    pass
                            if po_val:
                                fields["po_number"] = po_val.strip()

                    # --- ISSUE DATE detection ---
                    for c_idx, cell in enumerate(norm):
                        if "ISSUE DATE" in cell:
                            # look for a date in the same row (prefer right side)
                            date_val = None
                            # rightwards
                            for j in range(len(raw) - 1, -1, -1):
                                v = raw[j]
                                if v and re.search(r"\d{1,2}/\d{1,2}/\d{4}", v):
                                    date_val = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", v).group(1)
                                    break
                            # leftwards fallback
                            if not date_val:
                                for j in range(0, len(raw)):
                                    v = raw[j]
                                    if v and re.search(r"\d{1,2}/\d{1,2}/\d{4}", v):
                                        date_val = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", v).group(1)
                                        break
                            if date_val:
                                fields["issue_date"] = date_val.strip()

                    # --- MAKER detection ---
                    for c_idx, cell in enumerate(norm):
                        if "MAKER" in cell:
                            # common patterns: 'MAKER: 1374' or ['MAKER: 1374'] or next row contains address
                            maker_val = None
                            # try to extract numeric portion from same raw cell
                            same = raw[c_idx] if c_idx < len(raw) else ""
                            if same and re.search(r"\d{2,}", same):
                                maker_val = re.search(r"(\d{2,})", same).group(1)
                            # try other cells in the row
                            if not maker_val:
                                for v in raw:
                                    if v and re.search(r"\d{2,}", v):
                                        maker_val = re.search(r"(\d{2,})", v).group(1)
                                        break
                            # try the next row, first cell
                            if not maker_val and r_idx + 1 < len(table):
                                nxt = _cell_text(table[r_idx + 1][0]) if table[r_idx + 1] else ""
                                if nxt and re.search(r"\d{2,}", nxt):
                                    maker_val = re.search(r"(\d{2,})", nxt).group(1)
                            if maker_val:
                                fields["supplier_no"] = maker_val.strip()

                    # --- AGENT detection ---
                    for c_idx, cell in enumerate(norm):
                        if "AGENT" in cell:
                            # extract agent code from same cell after colon if present
                            agent_code = None
                            same = raw[c_idx] if c_idx < len(raw) else ""
                            if same:
                                parts = re.split(r":", same, maxsplit=1)
                                if len(parts) > 1 and parts[1].strip():
                                    # code is often a single token like PACIFICW
                                    agent_code = parts[1].strip().split()[0]
                                else:
                                    # maybe code is in neighboring cell
                                    # check rightwards
                                    for j in range(c_idx + 1, len(raw)):
                                        v = raw[j]
                                        if v and re.search(r"\w", v):
                                            agent_code = v.strip().split()[0]
                                            break
                            # fallback: search entire row for token-like code
                            if not agent_code:
                                for v in raw:
                                    if v and re.match(r"^[A-Z0-9]{2,}$", v.strip().replace(' ', '')):
                                        agent_code = v.strip()
                                        break

                            agent_name = None
                            agent_addr = None
                            # agent name/address often appear in the following row as multi-line
                            if r_idx + 1 < len(table):
                                following = _cell_text(table[r_idx + 1][0]) if table[r_idx + 1] else ""
                                if following:
                                    lines = [l.rstrip() for l in following.splitlines() if l.strip()]
                                    if lines:
                                        agent_name = lines[0].strip()
                                        # collect address lines until Tel/Fax
                                        addr_lines = []
                                        for ln in lines[1:]:
                                            up = ln.upper()
                                            if up.strip().startswith('TEL') or up.strip().startswith('FAX') or 'PHONE' in up:
                                                break
                                            addr_lines.append(ln.strip())
                                        if addr_lines:
                                            agent_addr = "\n".join(addr_lines).strip()

                            if agent_code:
                                fields["agent_code"] = agent_code
                            if agent_name:
                                fields["agent"] = agent_name
                            if agent_addr:
                                fields["agent_address"] = agent_addr

                    # --- SELLER detection ---
                    for c_idx, cell in enumerate(norm):
                        if "SELLER" in cell:
                            # extract seller code from same cell after colon if present
                            seller_code = None
                            same = raw[c_idx] if c_idx < len(raw) else ""
                            if same:
                                m = re.search(r"(\d{2,})", same)
                                if m:
                                    seller_code = m.group(1)
                            # fallback: search row for numeric token
                            if not seller_code:
                                for v in raw:
                                    if v and re.search(r"\d{2,}", v):
                                        seller_code = re.search(r"(\d{2,})", v).group(1)
                                        break

                            seller_name = None
                            seller_addr = None
                            # seller details often in next row as multi-line
                            if r_idx + 1 < len(table):
                                following = _cell_text(table[r_idx + 1][0]) if table[r_idx + 1] else ""
                                if following:
                                    lines = [l.rstrip() for l in following.splitlines() if l.strip()]
                                    if lines:
                                        # seller name is the first line
                                        seller_name = lines[0].strip()
                                        # seller address is subsequent lines until Tel/Fax
                                        addr_lines = []
                                        for ln in lines[1:]:
                                            up = ln.upper()
                                            if up.strip().startswith('TEL') or up.strip().startswith('FAX') or 'PHONE' in up:
                                                break
                                            addr_lines.append(ln.strip())
                                        if addr_lines:
                                            seller_addr = "\n".join(addr_lines).strip()

                            if seller_code:
                                fields["seller_code"] = seller_code
                            if seller_name:
                                fields["seller"] = seller_name
                            if seller_addr:
                                fields["seller_address"] = seller_addr

                    # --- SHIP TO detection ---
                    for c_idx, cell in enumerate(norm):
                        if "SHIP TO" in cell:
                            # look for nearest non-empty token in same row that looks like a code
                            code = None
                            addr = None
                            # check the same cell first for inline code like 'SHIP TO: ULD-C6'
                            same_cell = raw[c_idx] if c_idx < len(raw) else ""
                            if same_cell:
                                mcode = re.search(r"[A-Z0-9]+-[A-Z0-9]+", same_cell.upper())
                                if mcode:
                                    code = mcode.group(0)
                            # check cells to the right
                            for j in range(c_idx + 1, len(raw)):
                                v = raw[j]
                                if v:
                                    v_clean = v.strip()
                                    # candidate code: short token with letters/digits/hyphen
                                    if _looks_like_code(v_clean):
                                        code = v_clean
                                        break
                                    # if it's longer, treat as potential address chunk
                                    if len(v_clean) > 10:
                                        addr = v_clean
                                        break

                            # if no code found to the right, check left
                            if not code:
                                for j in range(c_idx - 1, -1, -1):
                                    v = raw[j]
                                    if v:
                                        v_clean = v.strip()
                                        if _looks_like_code(v_clean):
                                            code = v_clean
                                            break

                            # if still no code, search nearby rows in the same table
                            if not code:
                                for k in range(-3, 4):
                                    if k == 0:
                                        continue
                                    ridx = r_idx + k
                                    if 0 <= ridx < len(table):
                                        nearby = [(_cell_text(c)) for c in table[ridx]]
                                        for v in nearby:
                                            if v:
                                                v_clean = v.strip()
                                                # prefer tokens with hyphen (like ULD-C6) or short alpha-numeric codes
                                                if re.search(r"[A-Z0-9]+-[A-Z0-9]+", v_clean.upper()) or _looks_like_code(v_clean):
                                                    code = v_clean
                                                    break
                                        if code:
                                            break

                            # if address not in same row, check following rows in the same table for long text
                            if not addr:
                                for k in range(1, 4):
                                    if r_idx + k < len(table):
                                        following = [(_cell_text(c)) for c in table[r_idx + k]]
                                        # take the longest non-empty cell
                                        cand = max(following, key=lambda x: len(x or ""))
                                        if cand and len(cand) > 20:
                                            addr = cand.strip()
                                            break

                            if code:
                                fields["ship_to_code"] = code
                            if addr:
                                # sanitize address to remove trailing contact info like Fax/Tel
                                def _sanitize_address(raw_txt: str) -> str:
                                    if not raw_txt:
                                        return raw_txt
                                    # Per requirement: start from the first newline (drop the first line,
                                    # usually company name) and include subsequent lines until Fax/Tel
                                    parts = raw_txt.split("\n", 1)
                                    if len(parts) > 1:
                                        tail = parts[1]
                                    else:
                                        tail = parts[0]
                                    lines = [l.rstrip() for l in tail.splitlines() if l.strip()]
                                    # stop before Fax/Tel/Phone
                                    end = len(lines)
                                    for i, ln in enumerate(lines):
                                        up = ln.upper()
                                        if up.strip().startswith("FAX") or up.strip().startswith("TEL") or "PHONE" in up:
                                            end = i
                                            break
                                    if end > 0:
                                        return "\n".join(lines[:end]).strip()
                                    # fallback: split on 'Fax' case-insensitive
                                    parts = re.split(r"\bFAX\b", raw_txt, flags=re.IGNORECASE)
                                    return parts[0].strip()

                                fields["ship_to_address"] = _sanitize_address(addr)

                    # Stop early if everything found (po, issue date, and some ship-to info)
                    if fields["po_number"] and fields["issue_date"] and (fields["ship_to_code"] or fields["ship_to_address"]):
                        break
                    if fields["po_number"] and fields["issue_date"] and fields["ship_to_code"]:
                        break
                # end for r_idx,row in enumerate(table)
                # If this table had a P/O header, but we still didn't capture
                # a ship-to address, look at the last rows of this table and
                # pick the first non-empty long cell from bottom-up as the
                # ship_to_address. This handles cases where the address lives
                # in the bottom of the same table (example provided).
                if table_has_po and not fields["ship_to_address"]:
                    # scan bottom-up for a cell that looks like an address
                    for brow in reversed(table):
                        for cell in brow:
                            txt = _cell_text(cell)
                            if txt and len(txt.strip()) > 10:
                                # avoid accidentally picking header-like tokens
                                if not re.search(r"P\/?O\s*NUMBER|ISSUE DATE|REVISION", txt, re.IGNORECASE):
                                    # sanitize the address similar to the inline case
                                    def _sanitize_address_bottom(raw_txt: str) -> str:
                                        if not raw_txt:
                                            return raw_txt
                                        # Start from first newline (drop header/company line)
                                        parts = raw_txt.split("\n", 1)
                                        if len(parts) > 1:
                                            tail = parts[1]
                                        else:
                                            tail = parts[0]
                                        lines = [l.rstrip() for l in tail.splitlines() if l.strip()]
                                        # stop before Fax/Tel/Phone
                                        end = len(lines)
                                        for i, ln in enumerate(lines):
                                            up = ln.upper()
                                            if up.strip().startswith("FAX") or up.strip().startswith("TEL") or "PHONE" in up:
                                                end = i
                                                break
                                        if end > 0:
                                            return "\n".join(lines[:end]).strip()
                                        # fallback: split on 'Fax'
                                        parts = re.split(r"\bFAX\b", raw_txt, flags=re.IGNORECASE)
                                        return parts[0].strip()

                                    fields["ship_to_address"] = _sanitize_address_bottom(txt)
                                    break
                        if fields["ship_to_address"]:
                            break
            # Continue scanning other tables/pages even if we found PO number/issue date/ship-to
            # so that we can still capture additional tables such as 'PO Summary' or totals
            # which often appear later in the document.

    # Fallback to text-based regex when pdf-based extraction didn't find values
    if not fields["po_number"]:
        m = re.search(r"P/?O\s*NUMBER\s*[:\-]?\s*(\d{3,})", text, re.IGNORECASE)
        if m:
            fields["po_number"] = m.group(1)

    if not fields["issue_date"]:
        m = re.search(r"ISSUE DATE\s*[:\-]?\s*(\d{1,2}/\d{1,2}/\d{4})", text, re.IGNORECASE)
        if m:
            fields["issue_date"] = m.group(1)

    if not fields["supplier_no"]:
        maker_match = re.search(r"MAKER:\s*(\d{2,})", text, re.IGNORECASE)
        if maker_match:
            fields["supplier_no"] = maker_match.group(1)

    return fields
