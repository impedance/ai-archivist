"""Extract grid tables from one text PDF page in a bounded child process."""
import json
import resource
import sys

import pdfplumber


def extract_page(path: str, number: int) -> dict:
    with pdfplumber.open(path) as document:
        page_count = len(document.pages)
        if not 1 <= number <= page_count:
            return {"page_count": page_count, "tables": []}
        page = document.pages[number - 1]
        tables = page.crop(page.bbox).extract_tables()
        # Keep empty cells: dropping them shifts values under the wrong headings.
        if sum(len(row) for table in tables for row in table) > 20_000:
            raise ValueError("too many cells")
        return {"page_count": page_count, "tables": tables}


if __name__ == "__main__":
    limit = 1536 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    result = json.dumps(extract_page(sys.argv[1], int(sys.argv[2])), ensure_ascii=False)
    if len(result.encode("utf-8")) > 1_000_000:
        raise ValueError("table response too large")
    print(result)
