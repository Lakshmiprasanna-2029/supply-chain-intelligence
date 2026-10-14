"""Local-file ingestion of UCI Online Retail II with contract validation.

The flow is ``read_source_parts`` (I/O) -> ``ingest_parts`` (pure validation and
canonicalisation) -> :class:`IngestionResult`. ``load_transactions`` wires both together
and adds an optional parquet cache keyed by the file hash and contract version.

Nothing here downloads data, and error/log messages carry counts, column names and data
row numbers only, never raw record values.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from supply_chain.core.exceptions import DataContractError, DataFileError
from supply_chain.core.logging import get_logger
from supply_chain.data.contracts import (
    CANONICAL_COLUMNS,
    CONTRACT_VERSION,
    INVOICE_PATTERN,
    SOURCE_COLUMN_MAP,
    SUPPORTED_SUFFIXES,
)

_LOG = get_logger(__name__)
_VALUE_COLUMNS = tuple(SOURCE_COLUMN_MAP.values())
_TEXT_SOURCE_COLUMNS = ("Invoice", "StockCode", "Description", "Country")
_MAX_ROW_REFS = 5


@dataclass(frozen=True, slots=True)
class PartSummary:
    """Row accounting for one source part (worksheet or CSV file)."""

    name: str
    rows_read: int
    rows_kept: int
    ignored_columns: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class IngestionSummary:
    """Deterministic, value-free description of an ingestion run."""

    source_name: str
    source_sha256: str | None
    contract_version: int
    parts: tuple[PartSummary, ...]
    overlap_rows_dropped: int
    rows: int
    first_timestamp: str
    last_timestamp: str
    invoices: int
    stock_codes: int
    customers: int
    countries: int
    cancellation_lines: int
    adjustment_lines: int
    negative_quantity_lines: int
    missing_customer_lines: int
    missing_description_lines: int
    exact_duplicate_lines: int

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict with stable key order."""
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> IngestionSummary:
        data = dict(payload)
        data["parts"] = tuple(
            PartSummary(
                name=p["name"],
                rows_read=p["rows_read"],
                rows_kept=p["rows_kept"],
                ignored_columns=tuple(p["ignored_columns"]),
            )
            for p in data["parts"]
        )
        return cls(**data)


@dataclass(frozen=True, slots=True)
class IngestionResult:
    """Validated canonical transaction lines plus their summary."""

    frame: pd.DataFrame = field(repr=False)
    summary: IngestionSummary


# --------------------------------------------------------------------------- reading


def file_sha256(path: Path, chunk_size: int = 1 << 20) -> str:
    """Hex SHA-256 of a file, streamed in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _check_path(path: Path) -> None:
    if not path.exists():
        raise DataFileError(
            f"Data file not found: {path}. Download UCI Online Retail II and place "
            "'online_retail_II.xlsx' under data/raw/online_retail_ii/ (see docs/data_contracts.md)."
        )
    if not path.is_file():
        raise DataFileError(f"Expected a file but found a directory: {path}")
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise DataFileError(
            f"Unsupported file type '{path.suffix}' for {path.name}; "
            f"expected one of {', '.join(SUPPORTED_SUFFIXES)}"
        )


def read_source_parts(path: Path) -> dict[str, pd.DataFrame]:
    """Read every part of a source file without validating content.

    ``.xlsx`` returns one frame per worksheet; ``.csv`` returns a single part named after
    the file stem. Text columns are read as strings so codes like ``"85123A"`` and
    ``"489434"`` keep their exact form.
    """
    _check_path(path)
    text_dtypes = dict.fromkeys(_TEXT_SOURCE_COLUMNS, str)
    try:
        if path.suffix.lower() == ".xlsx":
            sheets = pd.read_excel(path, sheet_name=None, dtype=text_dtypes, engine="openpyxl")
            parts = {str(name): frame for name, frame in sheets.items()}
        else:
            parts = {path.stem: pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])}
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        raise DataFileError(f"Could not read {path.name}: {type(exc).__name__}") from exc
    if not parts:
        raise DataFileError(f"{path.name} contains no worksheets")
    return parts


# --------------------------------------------------------------------------- validation


def _row_refs(mask: pd.Series[bool]) -> str:
    rows = (np.flatnonzero(mask.to_numpy()) + 1)[:_MAX_ROW_REFS]
    suffix = ", ..." if int(mask.sum()) > _MAX_ROW_REFS else ""
    return ", ".join(str(r) for r in rows) + suffix


def _problem(part: str, column: str, mask: pd.Series[bool], what: str) -> str:
    return f"{part}: column '{column}' has {int(mask.sum())} {what} (data rows {_row_refs(mask)})"


def _as_text(series: pd.Series[Any]) -> pd.Series[Any]:
    """Strip strings; map empty strings to missing."""
    text = series.astype("string").str.strip()
    return text.mask(text == "")


def _canonicalise_part(name: str, raw: pd.DataFrame, problems: list[str]) -> pd.DataFrame:
    raw = raw.rename(columns=lambda c: str(c).strip())
    missing = [c for c in SOURCE_COLUMN_MAP if c not in raw.columns]
    if missing:
        problems.append(
            f"{name}: missing required column(s) {missing}; expected {list(SOURCE_COLUMN_MAP)}"
        )
        return pd.DataFrame(columns=list(CANONICAL_COLUMNS))
    if raw.empty:
        problems.append(f"{name}: contains no data rows")
        return pd.DataFrame(columns=list(CANONICAL_COLUMNS))

    out = pd.DataFrame(index=pd.RangeIndex(len(raw)))
    src = raw.reset_index(drop=True)

    for source_col in _TEXT_SOURCE_COLUMNS:
        out[SOURCE_COLUMN_MAP[source_col]] = _as_text(src[source_col])

    quantity = pd.to_numeric(src["Quantity"], errors="coerce")
    bad_qty = quantity.isna() | ((quantity % 1) != 0)
    if bad_qty.any():
        problems.append(_problem(name, "Quantity", bad_qty, "missing or non-integer values"))
    out["quantity"] = quantity.where(~bad_qty, 0).astype("int64")

    ts_source = src["InvoiceDate"]
    if pd.api.types.is_datetime64_any_dtype(ts_source):
        timestamps = pd.Series(ts_source, copy=True)
    else:
        timestamps = pd.to_datetime(_as_text(ts_source), errors="coerce", format="ISO8601")
    if isinstance(timestamps.dtype, pd.DatetimeTZDtype):
        problems.append(f"{name}: column 'InvoiceDate' must be timezone-naive local time")
        timestamps = timestamps.dt.tz_localize(None)
    bad_ts = timestamps.isna()
    if bad_ts.any():
        problems.append(_problem(name, "InvoiceDate", bad_ts, "missing or unparseable dates"))
    out["invoice_ts"] = timestamps.astype("datetime64[us]")

    price = pd.to_numeric(src["Price"], errors="coerce")
    bad_price = price.isna() | ~np.isfinite(price.fillna(0.0))
    if bad_price.any():
        problems.append(_problem(name, "Price", bad_price, "missing or non-numeric values"))
    out["unit_price"] = price.astype("float64")

    customer_text = _as_text(src["Customer ID"])
    customer = pd.to_numeric(customer_text, errors="coerce")
    bad_customer = (customer_text.notna() & customer.isna()) | (
        customer.notna() & (((customer % 1) != 0) | (customer <= 0))
    )
    if bad_customer.any():
        problems.append(
            _problem(name, "Customer ID", bad_customer, "non-integer or non-positive values")
        )
    out["customer_id"] = customer.where(~bad_customer).astype("Int64")

    for column in ("invoice", "stock_code", "country"):
        null_mask = out[column].isna()
        if null_mask.any():
            problems.append(_problem(name, column, null_mask, "missing values"))
    bad_invoice = out["invoice"].notna() & ~out["invoice"].str.fullmatch(
        INVOICE_PATTERN.pattern
    ).fillna(False).astype(bool)
    if bad_invoice.any():
        problems.append(_problem(name, "Invoice", bad_invoice, "malformed invoice numbers"))

    out["source_part"] = name
    out["source_row"] = np.arange(1, len(out) + 1, dtype="int64")
    return out[list(CANONICAL_COLUMNS)]


def _sorted_values(frame: pd.DataFrame) -> pd.DataFrame:
    values = frame[list(_VALUE_COLUMNS)]
    return values.sort_values(list(_VALUE_COLUMNS), na_position="last").reset_index(drop=True)


def _drop_overlaps(
    ordered: list[tuple[str, pd.DataFrame]],
) -> tuple[list[tuple[str, pd.DataFrame]], int]:
    """Remove rows a later part repeats from periods already covered by earlier parts.

    Parts are ordered by first timestamp. Each part is compared with everything kept so
    far over the *intersection* of their time ranges; rows there must be identical as a
    multiset, and the later part's copy is dropped. Any difference is a contract
    violation because there is no safe way to choose.
    """
    first_name, first = ordered[0]
    result = [(first_name, first)]
    seen = first
    dropped = 0
    for name, frame in ordered[1:]:
        start = frame["invoice_ts"].min()
        end = min(frame["invoice_ts"].max(), seen["invoice_ts"].max())
        if start <= end:
            seen_window = seen[seen["invoice_ts"].between(start, end)]
            this_window = frame[frame["invoice_ts"] <= end]
            if not _sorted_values(seen_window).equals(_sorted_values(this_window)):
                earlier = ", ".join(f"'{n}'" for n, _ in result)
                raise DataContractError(
                    f"Part '{name}' overlaps earlier part(s) {earlier} in time ({start} to {end}) "
                    f"but contains different rows ({len(this_window)} vs {len(seen_window)}); "
                    "refusing to guess which copy is authoritative"
                )
            frame = frame[frame["invoice_ts"] > end]
            dropped += len(this_window)
        result.append((name, frame))
        seen = pd.concat([seen, frame], ignore_index=True)
    return result, dropped


def _check_invoice_headers(frame: pd.DataFrame) -> None:
    """Each invoice must belong to exactly one customer (or none) and one country."""
    grouped = frame.groupby("invoice", sort=True)
    for column in ("customer_id", "country"):
        counts = grouped[column].nunique(dropna=False)
        conflicting = counts[counts > 1]
        if not conflicting.empty:
            examples = ", ".join(map(str, conflicting.index[:_MAX_ROW_REFS]))
            raise DataContractError(
                f"{len(conflicting)} invoice(s) have more than one '{column}' value "
                f"(e.g. invoices {examples}); invoice header fields must be consistent"
            )


def _ignored_columns(raw: pd.DataFrame) -> tuple[str, ...]:
    names = (str(c).strip() for c in raw.columns)
    return tuple(sorted(n for n in names if n not in SOURCE_COLUMN_MAP))


def _summarise(
    frame: pd.DataFrame,
    source_name: str,
    source_sha256: str | None,
    parts: Sequence[PartSummary],
    overlap_dropped: int,
) -> IngestionSummary:
    invoice = frame["invoice"]
    return IngestionSummary(
        source_name=source_name,
        source_sha256=source_sha256,
        contract_version=CONTRACT_VERSION,
        parts=tuple(parts),
        overlap_rows_dropped=overlap_dropped,
        rows=len(frame),
        first_timestamp=frame["invoice_ts"].min().isoformat(),
        last_timestamp=frame["invoice_ts"].max().isoformat(),
        invoices=int(invoice.nunique()),
        stock_codes=int(frame["stock_code"].nunique()),
        customers=int(frame["customer_id"].nunique()),
        countries=int(frame["country"].nunique()),
        cancellation_lines=int(invoice.str.startswith("C").sum()),
        adjustment_lines=int(invoice.str.startswith("A").sum()),
        negative_quantity_lines=int((frame["quantity"] < 0).sum()),
        missing_customer_lines=int(frame["customer_id"].isna().sum()),
        missing_description_lines=int(frame["description"].isna().sum()),
        exact_duplicate_lines=int(frame[list(_VALUE_COLUMNS)].duplicated().sum()),
    )


def ingest_parts(
    parts: Mapping[str, pd.DataFrame],
    source_name: str,
    source_sha256: str | None = None,
) -> IngestionResult:
    """Validate raw source parts and return canonical transaction lines.

    Raises :class:`DataContractError` listing every column-level problem found, so a
    single run reports all fixes needed. Input frames are not modified.
    """
    if not parts:
        raise DataContractError(f"{source_name}: no source parts to ingest")

    problems: list[str] = []
    canonical = {name: _canonicalise_part(name, raw, problems) for name, raw in parts.items()}
    if problems:
        raise DataContractError(
            "Source data violates the ingestion contract:\n- " + "\n- ".join(problems)
        )

    ordered = sorted(canonical.items(), key=lambda item: (item[1]["invoice_ts"].min(), item[0]))
    deduplicated, overlap_dropped = _drop_overlaps(ordered)
    part_order = {name: i for i, (name, _) in enumerate(deduplicated)}
    frame = pd.concat([f for _, f in deduplicated], ignore_index=True)
    frame = (
        frame.assign(_part_order=frame["source_part"].map(part_order))
        .sort_values(["invoice_ts", "_part_order", "source_row"], kind="mergesort")
        .drop(columns="_part_order")
        .reset_index(drop=True)
    )
    _check_invoice_headers(frame)

    part_summaries = [
        PartSummary(
            name=name,
            rows_read=len(parts[name]),
            rows_kept=len(kept),
            ignored_columns=_ignored_columns(parts[name]),
        )
        for name, kept in deduplicated
    ]
    summary = _summarise(frame, source_name, source_sha256, part_summaries, overlap_dropped)
    _LOG.info(
        "Ingested %d rows from %d part(s) of %s (%d overlapping rows dropped)",
        summary.rows,
        len(part_summaries),
        source_name,
        overlap_dropped,
    )
    return IngestionResult(frame=frame, summary=summary)


# --------------------------------------------------------------------------- caching


def _cache_paths(cache_dir: Path, sha256: str) -> tuple[Path, Path]:
    stem = f"transactions-{sha256[:16]}-v{CONTRACT_VERSION}"
    return cache_dir / f"{stem}.parquet", cache_dir / f"{stem}.summary.json"


def load_transactions(path: Path, cache_dir: Path | None = None) -> IngestionResult:
    """Read, validate and canonicalise a local Online Retail II file.

    With ``cache_dir`` the validated table is stored as parquet keyed by the source
    SHA-256 and :data:`CONTRACT_VERSION`, so later runs skip the slow Excel parse. A cache
    is only reused when both the file hash and contract version match.
    """
    _check_path(path)
    sha256 = file_sha256(path)
    if cache_dir is not None:
        table_path, summary_path = _cache_paths(cache_dir, sha256)
        if table_path.is_file() and summary_path.is_file():
            _LOG.info("Using cached ingestion %s", table_path.name)
            frame = pd.read_parquet(table_path)
            summary = IngestionSummary.from_dict(json.loads(summary_path.read_text("utf-8")))
            return IngestionResult(frame=frame, summary=summary)

    result = ingest_parts(read_source_parts(path), source_name=path.name, source_sha256=sha256)

    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp_table = table_path.with_suffix(".parquet.tmp")
        result.frame.to_parquet(tmp_table, index=False)
        tmp_table.replace(table_path)
        summary_path.write_text(result.summary.to_json(), encoding="utf-8")
    return result
