def clean_rows(rows):
    cleaned = []
    for r in rows:
        r = [str(c).strip() for c in r]
        if not any(r):
            continue
        cleaned.append(r)
    return cleaned
