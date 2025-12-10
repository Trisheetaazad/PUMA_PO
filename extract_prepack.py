import re
from typing import Dict, List, Optional, Tuple

from parse_pdf import extract_tables
from build_output import PREPACK_COLUMNS


STYLE_CODE_PATTERN = r"[A-Z0-9]{3,}-\d{3,}"
STYLE_CODE_RE = re.compile(STYLE_CODE_PATTERN)
SECTION_PATTERN = re.compile(
    r"COLOR\s+INNER\s+CASE\s+TOTAL\s+UNIT\s+TOTAL(.*?)(?=(?:COLOR\s+INNER\s+CASE\s+TOTAL\s+UNIT\s+TOTAL|PO\s+SUMMARY|PO\s+RECAP|$))",
    re.IGNORECASE | re.DOTALL,
)
TRANSPORT_HEADER_PATTERN = re.compile(
    r"STYLE\s+LABEL\s+COLOR\s+COLOR\s+NAME\s+DESCRIPTION\s+DIM\s+PREPACK\s+SIZE\s+QTY\s+COST\s+TOTAL\s+COST\s+HTS\s+#",
    re.IGNORECASE,
)
TRANSPORT_LINE_PATTERN = re.compile(
    r"(\d{1,2}/\d{1,2}/\d{4})\s+(?:(?P<method>[A-Z]+)\s+)?(?P<style>" + STYLE_CODE_PATTERN + ")",
    re.IGNORECASE,
)

PRICE_OR_UPC_PATTERN = re.compile(
    r"\$(?:[0-9,]+(?:\.\d{2})?|\.\d{2})|\d{11,14}",
    re.IGNORECASE,
)


def _build_master_msrp_map(full_text: str) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    recent_prices: List[str] = []
    normalized_text = full_text.replace("\xa0", " ")
    for match in PRICE_OR_UPC_PATTERN.finditer(normalized_text):
        token = match.group(0)
        if token.startswith("$"):
            recent_prices.append(token)
            if len(recent_prices) > 2:
                recent_prices = recent_prices[-2:]
            continue

        upc_digits = _normalize_digits(token)
        if not upc_digits:
            recent_prices = []
            continue

        # Require at least two price tokens (Retail + MSRP) before a master UPC
        if len(recent_prices) < 2:
            recent_prices = []
            continue

        msrp_value = recent_prices[-1]
        if not msrp_value.startswith("$"):
            msrp_value = f"${msrp_value}"

        if msrp_value and upc_digits and upc_digits not in mapping:
            mapping[upc_digits] = msrp_value

        recent_prices = []

    return mapping


def _normalize_dim(value: str) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", "", value).upper()


def _normalize_digits(value: str) -> str:
    if not value:
        return ""
    return re.sub(r"[^0-9]", "", value)


def _combine_color_values(color: str, color_name: str) -> str:
    parts: List[str] = []
    for value in (color, color_name):
        if not value:
            continue
        cleaned = value.strip()
        if cleaned:
            parts.append(cleaned)
    return " ".join(parts)


def _strip_token_once(text: str, token: str) -> str:
    if not text or not token:
        return text
    raw_token = token.strip()
    if not raw_token:
        return text
    upper_text = text.upper()
    upper_token = raw_token.upper()
    idx = upper_text.find(upper_token)
    if idx == -1:
        return text
    end_idx = idx + len(raw_token)
    before = text[:idx].rstrip()
    after = text[end_idx:].lstrip()
    if before and after:
        candidate = f"{before} {after}"
    else:
        candidate = before or after
    if not candidate:
        return ""
    return re.sub(r"\s{2,}", " ", candidate).strip()


def _build_secondary_color_key(style: str, color_code: str, dim: str) -> Tuple[str, str, str]:
    return (
        (style or "").strip().upper(),
        (color_code or "").strip().upper(),
        _normalize_dim(dim),
    )


def _extract_color_code_cell(row: List[str]) -> str:
    for cell in row[1:6]:
        text = _cell_text(cell)
        if text and re.fullmatch(r"\d{2,5}", text.strip()):
            return text.strip()
    return ""


def _extract_dim_from_row(row: List[str]) -> str:
    for cell in row[3:]:
        text = _cell_text(cell)
        if not text:
            continue
        token = text.strip().split()[0]
        cleaned = re.sub(r"[^A-Z0-9_/-]", "", token.upper())
        if cleaned and len(cleaned) >= 4 and cleaned[0].isdigit() and re.search(r"[A-Z]", cleaned):
            return cleaned
    return ""


def _build_secondary_color_map_from_tables(tables: List[List[List[str]]]) -> Dict[Tuple[str, str, str], str]:
    dim_map: Dict[Tuple[str, str, str], str] = {}
    for table in tables:
        for idx, row in enumerate(table):
            if not row:
                continue
            style = _cell_text(row[0])
            if not style or not STYLE_CODE_RE.match(style):
                continue
            dim = _normalize_dim(_extract_dim_from_row(row))
            if not dim:
                continue
            color_code = _extract_color_code_cell(row)
            key = _build_secondary_color_key(style, color_code, dim)
            if not key[2]:
                continue

            secondary = ""
            lookahead = idx + 1
            while lookahead < len(table):
                next_row = table[lookahead]
                next_style = _cell_text(next_row[0]) if next_row else ""
                if next_style and STYLE_CODE_RE.match(next_style):
                    break
                text = " ".join(_cell_text(c) for c in next_row if _cell_text(c)).strip()
                if not text:
                    lookahead += 1
                    continue
                if text.upper().startswith("SECONDARY COLOR"):
                    parts = text.split(":", 1)
                    if len(parts) > 1:
                        secondary = parts[1].strip()
                    break
                lookahead += 1

            if secondary:
                dim_map[key] = secondary
                dim_value = key[2]
                if dim_value.endswith("B") and len(dim_value) > 1:
                    alt_key = (key[0], key[1], dim_value[:-1])
                    dim_map.setdefault(alt_key, secondary)

    return dim_map


def _build_upc_metrics_from_tables(tables: List[List[List[str]]]) -> Dict[str, Dict[str, str]]:
    metrics: Dict[str, Dict[str, str]] = {}

    def _is_metrics_header(row: List[str]) -> bool:
        tokens = [_normalize(c) for c in row]
        if "STYLE" not in tokens:
            return False
        if not any("UPC" in token for token in tokens if token):
            return False
        if sum(1 for token in tokens if token.startswith("TOTAL")) < 1:
            return False
        return True

    def _combine_header_rows(primary: List[str], secondary: Optional[List[str]]) -> List[str]:
        if not secondary:
            return primary
        max_len = max(len(primary), len(secondary))
        combined: List[str] = []
        for idx in range(max_len):
            part_one = _cell_text(primary[idx]) if idx < len(primary) else ""
            part_two = _cell_text(secondary[idx]) if idx < len(secondary) else ""
            if part_one and part_two:
                combined.append(f"{part_one} {part_two}")
            elif part_one:
                combined.append(part_one)
            else:
                combined.append(part_two)
        return combined

    for table in tables:
        header_map: Optional[Dict[str, int]] = None
        for row_idx, row in enumerate(table):
            if not row:
                continue
            if header_map is None:
                if _is_metrics_header(row):
                    next_row = table[row_idx + 1] if (row_idx + 1) < len(table) else None
                    header_map = _build_header_map(_combine_header_rows(row, next_row))
                continue
            if _is_metrics_header(row):
                next_row = table[row_idx + 1] if (row_idx + 1) < len(table) else None
                header_map = _build_header_map(_combine_header_rows(row, next_row))
                continue
            cleaned = [_cell_text(c) for c in row]
            if not any(cleaned):
                continue
            if _is_totals_row(cleaned, header_map):
                continue

            upc_idx = header_map.get("upc") if header_map else None
            if upc_idx is None or upc_idx >= len(cleaned):
                continue
            upc_key = _normalize_digits(cleaned[upc_idx])
            if not upc_key:
                continue

            def safe_grab(key: str) -> str:
                idx = header_map.get(key) if header_map else None
                if idx is None or idx >= len(cleaned):
                    return ""
                return cleaned[idx]

            msrp_value = safe_grab("msrp")
            if (not msrp_value) and upc_idx > 0:
                fallback_value = cleaned[upc_idx - 1]
                if fallback_value and "$" in fallback_value:
                    msrp_value = fallback_value

            metrics[upc_key] = {
                "msrp_price": msrp_value,
                "total_qty_style": safe_grab("qty"),
                "total_cost_style": safe_grab("total_cost"),
            }
    return metrics


def _extract_transport_method(pre_text: str) -> Optional[str]:
    header_match = TRANSPORT_HEADER_PATTERN.search(pre_text)
    if not header_match:
        return None
    snippet = pre_text[header_match.end():]
    snippet = snippet.lstrip()
    match = TRANSPORT_LINE_PATTERN.search(snippet)
    if match:
        method = match.group("method")
        if method:
            return method.upper()
    return None


def _extract_footer_totals(full_text: str) -> Dict[str, str]:
    extras: Dict[str, str] = {}
    upper = full_text.upper()
    idx = upper.find("PO SUMMARY")
    tail = full_text[idx:] if idx != -1 else full_text
    match = re.search(r"TOTAL\s*[:\-]?\s*([\d,]+)\s+([\d,]+)(?:\s+([\d,\.]+))?", tail, re.IGNORECASE)
    if match:
        extras["total_ctn"] = match.group(1)
        extras["total_qty"] = match.group(2)
        if match.group(3):
            extras["po_amount"] = match.group(3)
    return extras


def _iter_prepack_sections(chunk: str) -> List[str]:
    sections: List[str] = []
    for match in SECTION_PATTERN.finditer(chunk):
        section = match.group(1).strip()
        if section:
            sections.append(section)
    return sections


def _consume_upc(tokens: List[str], start_index: int) -> Tuple[str, int]:
    idx = start_index
    if idx >= len(tokens):
        return "", idx
    upc_digits = re.sub(r"[^0-9]", "", tokens[idx])
    while idx + 1 < len(tokens):
        next_digits = re.sub(r"[^0-9]", "", tokens[idx + 1])
        if next_digits and len(next_digits) >= 4 and len(upc_digits) < 14 and len(upc_digits) < 12:
            upc_digits += next_digits
            idx += 1
        else:
            break
    return upc_digits, idx + 1


def _parse_master_info(section: str) -> Optional[Dict[str, str]]:
    style_match = STYLE_CODE_RE.search(section)
    if not style_match:
        return None
    start = style_match.start()
    end_marker = re.search(r"STYLE\s+LABEL", section[start:], re.IGNORECASE)
    end = start + end_marker.start() if end_marker else len(section)
    block = re.sub(r"\s+", " ", section[start:end]).strip()
    tokens = block.split()
    if len(tokens) < 3:
        return None
    style = tokens[0]
    label = tokens[1]
    color = tokens[2]
    rest_index = 3
    # merge color fragments like 'BLUE/GRE' 'Y' or multi-word colors
    while rest_index < len(tokens):
        candidate = tokens[rest_index]
        if re.search(r"\d", candidate) or candidate.startswith("$"):
            break
        if candidate.isupper():
            if len(candidate) <= 3 and ("/" in color or color.endswith("-")):
                color = f"{color}{candidate}"
                rest_index += 1
                continue
            if len(candidate) <= 6:
                color = f"{color} {candidate}".strip()
                rest_index += 1
                continue
        break
    rest = tokens[rest_index:]
    description_tokens: List[str] = []
    idx = 0
    master_upc = ""
    msrp_price = ""

    def _find_price_token(prefix_tokens: List[str]) -> str:
        for token in reversed(prefix_tokens):
            if not token:
                continue
            stripped = token.strip()
            if not stripped:
                continue
            if "$" in stripped or re.fullmatch(r"\d{1,3}(?:,\d{3})*\.\d{2}", stripped):
                return stripped
        return ""

    while idx < len(rest):
        tok = rest[idx]
        digits = re.sub(r"[^0-9]", "", tok)
        if digits and len(digits) >= 11:
            if not msrp_price:
                msrp_price = _find_price_token(rest[:idx])
            master_upc = digits
            while idx + 1 < len(rest):
                next_digits = re.sub(r"[^0-9]", "", rest[idx + 1])
                if next_digits and 11 <= len(master_upc) + len(next_digits) <= 14:
                    master_upc += next_digits
                    idx += 1
                else:
                    break
            idx += 1
            break
        else:
            description_tokens.append(tok)
            idx += 1
    remaining = rest[idx:]
    numeric_tokens: List[str] = []
    trailing_words: List[str] = []
    for tok in remaining:
        if re.search(r"\d", tok):
            numeric_tokens.append(tok)
        else:
            trailing_words.append(tok)

    description = " ".join(description_tokens + trailing_words).strip()

    def pick(index: int) -> str:
        return numeric_tokens[index] if index < len(numeric_tokens) else ""

    total_qty_style = pick(4)
    total_cost_style = pick(6)

    po_amount = ""
    po_match = re.search(r"USD\s+([\d,]+\.\d{2})", section, re.IGNORECASE)
    if po_match:
        po_amount = po_match.group(1)
    else:
        currency_candidates = re.findall(r"\d{1,3}(?:,\d{3})*\.\d{2}", section)
        if currency_candidates:
            po_amount = currency_candidates[-1]

    return {
        "style": style,
        "label": label,
        "color": color,
        "description": description,
        "master_upc": master_upc,
        "item_no": pick(0),
        "inner_pack": pick(1),
        "case_pack": pick(2),
        "cartons": pick(3),
        "total_qty": pick(4),
        "unit_cost": pick(5),
        "total_cost": pick(6),
        "msrp_price": msrp_price,
        "total_qty_style": total_qty_style,
        "total_cost_style": total_cost_style,
        "po_amount": po_amount,
    }


def _parse_detail_line(line: str) -> Optional[Dict[str, str]]:
    tokens = line.split()
    if len(tokens) < 8:
        return None
    style = tokens[0]
    label = tokens[1] if len(tokens) > 1 else ""
    color_code = tokens[2] if len(tokens) > 2 else ""
    i = 3
    msrp = ""
    color_value = ""
    color_name_tokens: List[str] = []
    while i < len(tokens):
        tok = tokens[i]
        if "$" in tok:
            msrp = tok
            i += 1
            break
        if not color_value:
            color_value = tok
        else:
            color_name_tokens.append(tok)
        i += 1
    if i >= len(tokens):
        return None
    dim = tokens[i]
    i += 1
    if i >= len(tokens):
        return None
    size = tokens[i]
    i += 1
    upc, next_index = _consume_upc(tokens, i)
    i = next_index
    numeric_tokens: List[str] = []
    while i < len(tokens):
        tok = tokens[i]
        if re.search(r"\d", tok):
            numeric_tokens.append(tok)
        i += 1
    qty = ""
    unit_cost = ""
    total_cost = ""
    if numeric_tokens:
        units_per_pack = numeric_tokens[0]
        qty = numeric_tokens[1] if len(numeric_tokens) > 1 else units_per_pack
        unit_cost = numeric_tokens[2] if len(numeric_tokens) > 2 else ""
        total_cost = numeric_tokens[3] if len(numeric_tokens) > 3 else ""
    else:
        units_per_pack = ""
    return {
        "style": style,
        "label": label,
        "color_code": color_code,
        "color": color_value,
        "color_name": " ".join(color_name_tokens).strip(),
        "msrp": msrp,
        "dim": dim,
        "size": size,
        "upc": upc,
        "qty": qty,
        "unit_cost": unit_cost,
        "total_cost": total_cost,
    }


def _parse_detail_rows(section: str) -> List[Dict[str, str]]:
    lines = [line.strip() for line in section.splitlines()]
    detail_lines: List[str] = []
    current = ""
    for line in lines:
        if not line:
            continue
        if line.upper().startswith("TOTAL:"):
            if current:
                detail_lines.append(current.strip())
                current = ""
            continue
        if STYLE_CODE_RE.match(line):
            if current:
                detail_lines.append(current.strip())
            current = line
        elif current:
            current += f" {line}"
    if current:
        detail_lines.append(current.strip())
    parsed: List[Dict[str, str]] = []
    for raw in detail_lines:
        data = _parse_detail_line(raw)
        if data:
            parsed.append(data)
    return parsed


def _compose_row(master: Dict[str, str], detail: Dict[str, str], secondary_color: str = "") -> Dict[str, str]:
    row = {col: "" for col in PREPACK_COLUMNS}
    row["Prepack Style"] = detail.get("style") or master.get("style", "")
    row["Label"] = master.get("label") or detail.get("label", "")
    row["Color Code"] = detail.get("color_code", "")
    color_from_detail = detail.get("color", "")
    detail_color_name = detail.get("color_name", "")
    if color_from_detail or detail_color_name:
        primary_color = color_from_detail or master.get("color", "")
        row["Color"] = _combine_color_values(primary_color, detail_color_name)
    else:
        row["Color"] = master.get("color", "")
    row["Description"] = master.get("description", "")
    row["DIM"] = detail.get("dim", "")
    row["Size"] = detail.get("size", "")
    row["MSRP Price"] = detail.get("msrp") or master.get("msrp_price", "")
    row["Master UPC"] = master.get("master_upc", "")
    row["UPC/EAN"] = detail.get("upc", "")
    row["Item No"] = master.get("item_no", "")
    row["Inner Pack"] = master.get("inner_pack", "")
    row["Case Pack"] = master.get("case_pack", "")
    row["CT No"] = master.get("cartons", "")
    row["Qty"] = detail.get("qty") or master.get("total_qty", "")
    row["Unit Cost"] = detail.get("unit_cost") or master.get("unit_cost", "")
    row["Total Cost"] = detail.get("total_cost") or master.get("total_cost", "")
    row["Total Qty (Style)"] = detail.get("total_qty_style") or master.get("total_qty_style", "")
    row["Total Cost (Style)"] = detail.get("total_cost_style") or master.get("total_cost_style", "")
    if master.get("po_amount"):
        row["PO Amount"] = master.get("po_amount", "")
    row["Secondary Color"] = secondary_color
    return row


def _extract_rows_from_text(
    full_text: str,
    dim_secondary_map: Optional[Dict[Tuple[str, str, str], str]] = None,
    upc_metrics: Optional[Dict[str, Dict[str, str]]] = None,
    master_msrp_map: Optional[Dict[str, str]] = None,
) -> List[List[str]]:
    anchor = full_text.upper().find("PO RECAP - STYLE IMAGES")
    if anchor == -1:
        return []
    summary_idx = full_text.upper().find("PO SUMMARY", anchor)
    chunk = full_text[anchor: summary_idx if summary_idx != -1 else len(full_text)]
    sections = _iter_prepack_sections(chunk)
    row_maps: List[Dict[str, str]] = []
    for section in sections:
        master = _parse_master_info(section)
        if not master:
            continue
        details = _parse_detail_rows(section)
        if not details:
            continue
        for detail in details:
            dim_key = _normalize_dim(detail.get("dim", ""))
            color_code = detail.get("color_code", "")
            style_code = detail.get("style") or master.get("style", "")
            secondary = ""
            if dim_secondary_map:
                key = _build_secondary_color_key(style_code, color_code, dim_key)
                secondary = dim_secondary_map.get(key, "")
            row_map = _compose_row(master, detail, secondary)
            color_name_value = detail.get("color_name")
            if color_name_value:
                row_map["Description"] = _strip_token_once(row_map.get("Description", ""), color_name_value)
            if upc_metrics:
                upc_key = _normalize_digits(row_map.get("UPC/EAN", "")) or _normalize_digits(row_map.get("Master UPC", ""))
                if upc_key and upc_key in upc_metrics:
                    metric = upc_metrics[upc_key]
                    if metric.get("msrp_price"):
                        row_map["MSRP Price"] = metric["msrp_price"]
                    if metric.get("total_qty_style"):
                        row_map["Total Qty (Style)"] = metric["total_qty_style"]
                    if metric.get("total_cost_style"):
                        row_map["Total Cost (Style)"] = metric["total_cost_style"]
            if master_msrp_map:
                master_upc_key = _normalize_digits(row_map.get("Master UPC", ""))
                override_price = master_msrp_map.get(master_upc_key, "") if master_upc_key else ""
                if override_price:
                    row_map["MSRP Price"] = override_price
            row_maps.append(row_map)
    ordered: List[List[str]] = []
    for row_map in row_maps:
        ordered.append([row_map.get(col, "") for col in PREPACK_COLUMNS])
    return ordered


def extract_prepack_data(pdf):
    page_texts: List[str] = []
    for page in pdf.pages:
        try:
            page_texts.append(page.extract_text() or "")
        except Exception:
            page_texts.append("")
    full_text = "\n".join(page_texts)
    tables = extract_tables(pdf)
    dim_secondary_map = _build_secondary_color_map_from_tables(tables)
    upc_metrics = _build_upc_metrics_from_tables(tables)
    master_msrp_map = _build_master_msrp_map(full_text)
    upper_full = full_text.upper()
    anchor_index = upper_full.find("PO RECAP - STYLE IMAGES")
    pre_recap_text = full_text[:anchor_index] if anchor_index != -1 else full_text
    transport_method = _extract_transport_method(pre_recap_text)
    table_rows, table_extras = _extract_rows_from_tables(pdf, tables)
    extras = _extract_footer_totals(full_text)
    for key, value in table_extras.items():
        if value:
            extras[key] = value
    if transport_method:
        extras["transport_method"] = transport_method

    text_rows = _extract_rows_from_text(full_text, dim_secondary_map, upc_metrics, master_msrp_map)
    if text_rows:
        return text_rows, extras

    if table_rows:
        return table_rows, extras

    return table_rows, extras


TARGET_HEADER_TOKENS = {
    "STYLE",
    "LABEL",
    "DESCRIPTION",
    "MSRP",
    "UPC/EAN",
    "CUSTOMER",
    "ITEMNO",
    "INNER",
    "CASE",
    "CTNO",
    "UNIT"
}


def _cell_text(cell):
    if cell is None:
        return ""
    return str(cell).strip()


def _normalize(cell):
    return re.sub(r"\s+", " ", _cell_text(cell)).upper()


def _looks_like_subheader(row):
    allowed = {"CODE", "NAME", "PRICE", "SKU", "PACK", "QTY", "COST"}
    tokens = [_normalize(c) for c in row if _normalize(c)]
    return bool(tokens) and all(tok in allowed for tok in tokens)


def _matches_prepack_header(row):
    header_tokens = [_normalize(c) for c in row]
    if sum(1 for token in header_tokens if token.startswith("COLOR")) < 2:
        return False
    if sum(1 for token in header_tokens if token == "TOTAL") < 2:
        return False

    def contains_token(expected):
        return any(expected in token for token in header_tokens if token)

    return all(contains_token(token) for token in TARGET_HEADER_TOKENS)


def _is_totals_row(row, header_map):
    meaningful_indices = [
        header_map.get("style"), header_map.get("label"),
        header_map.get("color_code"), header_map.get("color"),
        header_map.get("description")
    ]
    for idx in meaningful_indices:
        if idx is not None and idx < len(row) and row[idx]:
            return False
    non_empty = [c for c in row if c]
    return 1 < len(non_empty) <= 4


def _build_header_map(header_row):
    header_norm = [_normalize(c) for c in header_row]

    def find_token(options, start=0):
        opts = options if isinstance(options, (list, tuple)) else [options]
        for idx in range(start, len(header_norm)):
            token = header_norm[idx]
            for expected in opts:
                if token == expected or expected in token:
                    return idx
        return None

    color_first = find_token("COLOR")
    color_second = find_token("COLOR", (color_first + 1) if color_first is not None else 0)
    total_first = find_token("TOTAL")
    total_second = find_token("TOTAL", (total_first + 1) if total_first is not None else 0)

    msrp_idx = find_token("MSRP")
    if msrp_idx is None:
        msrp_idx = find_token("RETAIL")

    return {
        "style": find_token("STYLE"),
        "label": find_token("LABEL"),
        "color_code": color_first,
        "color": color_second,
        "description": find_token("DESCRIPTION"),
        "prepack_style": find_token("PPK"),
        "size": find_token("SIZE"),
        "msrp": msrp_idx,
        "upc": find_token("UPC/EAN"),
        "itemno": find_token("ITEMNO"),
        "inner": find_token(["INNER", "INNER PACK"]),
        "case": find_token(["CASE", "CASE PACK"]),
        "ctno": find_token("CTNO"),
        "qty": total_first,
        "unit": find_token("UNIT"),
        "total_cost": total_second
    }


def _extract_rows_from_tables(pdf, tables=None):
    if tables is None:
        tables = extract_tables(pdf)
    extracted_rows = []
    extras = {}

    for t in tables:
        for idx, row in enumerate(t):
            if not row:
                continue
            if not _matches_prepack_header(row):
                continue

            header_map = _build_header_map(row)
            data_start = idx + 1
            if data_start < len(t) and _looks_like_subheader(t[data_start]):
                data_start += 1

            for r in t[data_start:]:
                cleaned = [_cell_text(c) for c in r]
                if not any(cleaned):
                    continue
                if _is_totals_row(cleaned, header_map):
                    values = [c for c in cleaned if c]
                    if values:
                        extras["total_ctn"] = values[0]
                    if len(values) > 1:
                        extras["total_qty"] = values[1]
                    if len(values) > 3:
                        extras["po_amount"] = values[3]
                    continue

                row_map = {col: "" for col in PREPACK_COLUMNS}

                def grab(key):
                    idx = header_map.get(key)
                    if idx is None or idx >= len(cleaned):
                        return ""
                    return cleaned[idx]

                def grab_before_upc():
                    upc_idx = header_map.get("upc")
                    if upc_idx is None or upc_idx == 0:
                        return ""
                    candidate_idx = upc_idx - 1
                    if candidate_idx < 0 or candidate_idx >= len(cleaned):
                        return ""
                    return cleaned[candidate_idx]

                row_map["Prepack Style"] = grab("prepack_style") or grab("style")
                row_map["Label"] = grab("label")
                row_map["Color Code"] = grab("color_code")
                row_map["Color"] = grab("color")
                row_map["Description"] = grab("description")
                row_map["Size"] = grab("size")
                msrp_value = grab_before_upc() or grab("msrp")
                row_map["MSRP Price"] = msrp_value
                upc_val = grab("upc")
                row_map["Master UPC"] = upc_val
                row_map["UPC/EAN"] = upc_val
                row_map["Item No"] = grab("itemno")
                row_map["Inner Pack"] = grab("inner")
                row_map["Case Pack"] = grab("case")
                row_map["CT No"] = grab("ctno")
                qty_value = grab("qty")
                row_map["Qty"] = qty_value
                row_map["Total Qty (Style)"] = qty_value
                row_map["Unit Cost"] = grab("unit")
                total_cost_value = grab("total_cost")
                row_map["Total Cost"] = total_cost_value
                row_map["Total Cost (Style)"] = total_cost_value

                extracted_rows.append(row_map)

            # done with this header/table; no need to continue scanning the same table
            break

    ordered_rows = []
    for row_map in extracted_rows:
        ordered_rows.append([row_map.get(col, "") for col in PREPACK_COLUMNS])

    return ordered_rows, extras
