def extract_tables(pdf):
    all_tables = []
    for page in pdf.pages:
        tables = page.extract_tables()
        if tables:
            for t in tables:
                cleaned = [[cell if cell is not None else "" for cell in row] for row in t]
                all_tables.append(cleaned)
    return all_tables
