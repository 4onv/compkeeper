# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""Column names and row counts of submission files: CSV, zipped or gzipped CSV, and Parquet.

Standard library only. Parquet is read from its footer (the file's own description of its columns and row
count), so no data pages are decoded and no extra package is needed.
"""

from __future__ import annotations

import csv
import gzip
import io
import zipfile
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Sample:
    """The shape of a sample submission (or of the file being checked)."""

    columns: list[str]
    n_rows: int
    ext: str = ".csv"  # file type of the sample
    name: str = ""  # path of the sample inside the competition data


def _csv_shape(text_stream) -> Sample | None:
    csv.field_size_limit(2**31 - 1)  # allow very long cells
    reader = csv.reader(text_stream)
    header = next(reader, None)
    if not header:
        return None
    return Sample([h.strip() for h in header], sum(1 for row in reader if row))


def read_csv_shape(path: Path) -> Sample | None:
    """Header columns and data-row count of a CSV file (None if it has no header)."""
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        return _csv_shape(f)


def read_shape(path: Path) -> tuple[Sample | None, str]:
    """(shape, why_not). shape is None when ck can't compare this file; why_not then says why in plain words."""
    name = path.name.lower()
    try:
        if name.endswith(".csv"):
            shape = read_csv_shape(path)
            return shape, "" if shape else "The CSV has no header row."
        if name.endswith(".gz"):
            with gzip.open(path, "rt", newline="", encoding="utf-8-sig", errors="replace") as f:
                shape = _csv_shape(f)
            return shape, "" if shape else "The gzipped CSV has no header row."
        if name.endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                members = [m for m in z.namelist() if not m.endswith("/")]
                if len(members) != 1 or not members[0].lower().endswith(".csv"):
                    return None, "The zip does not hold exactly one CSV, so its columns and rows were not compared."
                with z.open(members[0]) as raw:
                    shape = _csv_shape(io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace", newline=""))
            return shape, "" if shape else "The CSV inside the zip has no header row."
        if name.endswith(".parquet"):
            return read_parquet_shape(path), ""
    except (OSError, EOFError, zipfile.BadZipFile, ValueError, IndexError, KeyError) as e:
        return None, f"ck could not read the file ({type(e).__name__}): it may be damaged or not really {path.suffix}."
    return None, f"ck can't read {path.suffix or 'these'} files, so columns and rows were not compared."


# ---------------------------------------------------------------------------
# Parquet footer: Thrift compact protocol, just enough to read the schema names and the row count.
# ---------------------------------------------------------------------------
class _Thrift:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def byte(self) -> int:
        b = self.data[self.pos]
        self.pos += 1
        return b

    def varint(self) -> int:
        shift = result = 0
        while True:
            b = self.byte()
            result |= (b & 0x7F) << shift
            if not b & 0x80:
                return result
            shift += 7

    def zigzag(self) -> int:
        n = self.varint()
        return (n >> 1) ^ -(n & 1)

    def value(self, kind: int):
        if kind in (1, 2):  # booleans are packed into the field header
            return kind == 1
        if kind == 3:
            return self.byte()
        if kind in (4, 5, 6):
            return self.zigzag()
        if kind == 7:
            self.pos += 8
            return None
        if kind == 8:
            n = self.varint()
            self.pos += n
            return self.data[self.pos - n : self.pos]
        if kind in (9, 10):
            head = self.byte()
            size, elem = head >> 4, head & 0x0F
            if size == 15:
                size = self.varint()
            return [self.byte() == 1 if elem in (1, 2) else self.value(elem) for _ in range(size)]
        if kind == 11:
            size = self.varint()
            if size:
                types = self.byte()
                for _ in range(size):
                    self.value(types >> 4)
                    self.value(types & 0x0F)
            return None
        if kind == 12:
            return self.struct()
        raise ValueError(f"unknown thrift type {kind}")

    def struct(self) -> dict:
        fields, last = {}, 0
        while True:
            head = self.byte()
            if head == 0:
                return fields
            delta, kind = head >> 4, head & 0x0F
            last = last + delta if delta else self.zigzag()
            fields[last] = self.value(kind)


def read_parquet_shape(path: Path) -> Sample | None:
    """Top-level column names and row count from a Parquet footer."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        if size < 12:
            raise ValueError("too small for Parquet")
        f.seek(size - 8)
        tail = f.read(8)
        if tail[4:] != b"PAR1":
            raise ValueError("no Parquet footer")
        length = int.from_bytes(tail[:4], "little")
        f.seek(size - 8 - length)
        meta = _Thrift(f.read(length)).struct()
    schema = meta.get(2) or []  # FileMetaData.schema: a flat list; element 0 is the root
    if not schema:
        return None
    names, i = [], 1

    def skip(i: int) -> int:  # index just past element i and all of its children
        children = schema[i].get(5) or 0
        i += 1
        for _ in range(children):
            i = skip(i)
        return i

    for _ in range(schema[0].get(5) or 0):
        names.append(schema[i][4].decode("utf-8", "replace"))
        i = skip(i)
    return Sample(names, int(meta.get(3) or 0), ".parquet")


COMPARE_MAX_BYTES = 100 * 1024 * 1024  # bigger files are not compared (too slow to be worth it)


def disagreement(a: Path, b: Path) -> float | None:
    """How different two prediction CSVs are, from 0 (the same) up. None when they can't be compared.

    Rows are matched by order and the first column (the id) is skipped. For each other column: the mean absolute
    difference for numbers, the share of cells that differ for anything else. The result is the mean over columns.
    """
    try:
        if a.suffix.lower() != ".csv" or b.suffix.lower() != ".csv":
            return None
        if max(a.stat().st_size, b.stat().st_size) > COMPARE_MAX_BYTES:
            return None
        with open(a, newline="", encoding="utf-8-sig") as fa, open(b, newline="", encoding="utf-8-sig") as fb:
            ra, rb = csv.reader(fa), csv.reader(fb)
            head_a, head_b = next(ra, None), next(rb, None)
            if not head_a or head_a != head_b or len(head_a) < 2:
                return None
            totals = [0.0] * (len(head_a) - 1)
            n = 0
            for row_a, row_b in zip(ra, rb, strict=True):
                for i, (x, y) in enumerate(zip(row_a[1:], row_b[1:], strict=True)):
                    try:
                        totals[i] += abs(float(x) - float(y))
                    except ValueError:
                        totals[i] += x != y
                n += 1
        return sum(totals) / len(totals) / n if n else None
    except (OSError, ValueError, UnicodeDecodeError, csv.Error):
        return None  # missing, unreadable, or a different number of rows or columns
