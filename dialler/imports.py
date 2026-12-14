import csv
import io
import re

from fastapi import HTTPException

MAX_BYTES = 1_048_576
MAX_ROWS = 5000


def normalize(raw: str, location="phone") -> str:
    compact = re.sub(r"[ ()-]", "", raw.strip())
    match = re.fullmatch(r"(?:\+?91|0)?([6-9][0-9]{9})", compact)
    if not match:
        raise HTTPException(422, f"{location}: expected an Indian mobile number")
    return "+91" + match[1]


def parse_csv(data: bytes):
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Maximum file size is 1 MiB")
    try:
        rows = csv.reader(
            io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True
        )
        header = next(rows, [])
        if header not in (["phone"], ["phone", "outcomes"]):
            raise HTTPException(422, "Expected header phone or phone,outcomes")
        leads = {}
        count = 0
        for row in rows:
            if not row:
                continue
            count += 1
            if count > MAX_ROWS:
                raise HTTPException(413, f"Maximum {MAX_ROWS} leads")
            line = f"Line {rows.line_num}"
            if len(row) != len(header):
                raise HTTPException(422, f"{line}: wrong number of columns")
            phone = normalize(row[0], line)
            script = (
                row[1].strip().split("|")
                if len(row) == 2 and row[1].strip()
                else ["answered"]
            )
            if len(script) > 3 or set(script) - {"answered", "busy", "no_answer"}:
                raise HTTPException(422, f"{line}: invalid fake outcomes")
            leads.setdefault(phone, script)
        if not leads:
            raise HTTPException(422, "CSV contains no leads")
        return leads, count - len(leads)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise HTTPException(422, "Malformed CSV or invalid UTF-8") from exc
