"""Append validated incident CSV records to a copy of an Excel workbook."""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
import tempfile


COLUMNS = ("Date and time", "Camera", "AI Detection")


def update_workbook(workbook: Path, records: Path, output: Path, sheet_name: str | None) -> int:
    try:
        import openpyxl
    except ImportError:
        raise ValueError("Install the optional Excel dependency with pip install -e .[excel].") from None
    workbook, records, output = workbook.resolve(), records.resolve(), output.resolve()
    if workbook.suffix.lower() != ".xlsx" or output.suffix.lower() != ".xlsx":
        raise ValueError("Use an XLSX workbook and XLSX output.")
    if output == workbook or output.exists():
        raise ValueError("Choose a new output path. The source workbook is preserved.")
    incidents = []
    with records.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not set(COLUMNS) <= set(reader.fieldnames):
            raise ValueError("CSV headers must include Date and time, Camera, and AI Detection.")
        for index, row in enumerate(reader, 2):
            value = (row[COLUMNS[0]] or "").strip()
            if len(value) != 19:
                raise ValueError(f"CSV row {index} needs YYYY-MM-DD HH:MM:SS.")
            try:
                timestamp = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                raise ValueError(f"CSV row {index} needs a valid date and time with seconds.") from None
            camera, detection = ((row[key] or "").strip() for key in COLUMNS[1:])
            if not camera or not detection:
                raise ValueError(f"CSV row {index} needs both camera and detection.")
            incidents.append((timestamp, camera, detection))
    book = openpyxl.load_workbook(workbook)
    try:
        sheet = book[sheet_name] if sheet_name else book.active
        if sheet is None:
            raise ValueError("Select a workbook sheet.")
        header = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True))
        if any(header.count(column) != 1 for column in COLUMNS):
            raise ValueError("The sheet's first row must contain each required header exactly once.")
        positions = [header.index(column) + 1 for column in COLUMNS]
        seen = set()
        for row in sheet.iter_rows(min_row=2, values_only=True):
            triple = tuple(row[position - 1] for position in positions)
            stamp, camera, detection = triple
            if isinstance(stamp, str):
                try:
                    stamp = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    pass
            seen.add((stamp, camera, detection))
        inserted = 0
        for incident in incidents:
            if incident in seen:
                continue
            row = sheet.max_row + 1
            for column, value in zip(positions, incident):
                cell = sheet.cell(row, column, value)
                if isinstance(value, datetime):
                    cell.number_format = "yyyy-mm-dd hh:mm:ss"
                else:
                    cell.data_type = "s"
            seen.add(incident)
            inserted += 1
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile() as temp:
            book.save(temp)
            temp.seek(0)
            with output.open("xb") as stream:
                while chunk := temp.read(262_144):
                    stream.write(chunk)
        return inserted
    finally:
        book.close()
