from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Union
import pandas as pd

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RawFileRecord:
    source_file: str
    row_number: int
    record_data: Dict[str, Any]
    extracted_at: datetime


def _normalize_row_keys(raw_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize dictionary keys to stripped lowercase strings."""
    normalized: Dict[str, Any] = {}
    for key, value in raw_dict.items():
        clean_key = str(key).strip().lower()
        if pd.isna(value) if not isinstance(value, (list, dict)) else value is None:
            normalized[clean_key] = None
        elif isinstance(value, str):
            stripped = value.strip()
            normalized[clean_key] = stripped if stripped != "" else None
        else:
            normalized[clean_key] = value
    return normalized


def _extract_csv(file_path: Path, extracted_at: datetime) -> List[RawFileRecord]:
    # Read everything as string/object first so raw formatting is preserved
    df = pd.read_csv(file_path, dtype=str, keep_default_na=True)
    records: List[RawFileRecord] = []

    for idx, row in df.iterrows():
        # CSV header is row 1, so first data row is idx + 2
        row_num = int(idx) + 2
        cleaned = _normalize_row_keys(row.to_dict())
        # Skip completely empty rows
        if all(v is None for v in cleaned.values()):
            continue
        records.append(
            RawFileRecord(
                source_file=file_path.name,
                row_number=row_num,
                record_data=cleaned,
                extracted_at=extracted_at,
            )
        )
    return records


def _extract_json(file_path: Path, extracted_at: datetime) -> List[RawFileRecord]:
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in file {file_path}: {exc}") from exc

    if isinstance(payload, dict):
        # Support wrapper objects like {"records": [...]} or {"transactions": [...]}
        for candidate_key in ("records", "transactions", "invoices", "payments", "data"):
            if candidate_key in payload and isinstance(payload[candidate_key], list):
                items = payload[candidate_key]
                break
        else:
            raise RuntimeError(
                f"JSON object in {file_path} must contain a list under 'records', 'transactions', 'invoices', 'payments', or 'data'."
            )
    elif isinstance(payload, list):
        items = payload
    else:
        raise RuntimeError(f"Unsupported JSON root structure in {file_path}.")

    records: List[RawFileRecord] = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise RuntimeError(
                f"Expected JSON object at item #{idx} in {file_path}, got {type(item).__name__}."
            )
        cleaned = _normalize_row_keys(item)
        if all(v is None for v in cleaned.values()):
            continue
        records.append(
            RawFileRecord(
                source_file=file_path.name,
                row_number=idx,
                record_data=cleaned,
                extracted_at=extracted_at,
            )
        )
    return records


def extract_records_from_file(file_path: Union[str, Path]) -> List[RawFileRecord]:
    """Extract raw records from a single CSV or JSON file."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path}")

    suffix = path.suffix.lower()
    extracted_at = datetime.now(timezone.utc)

    logger.info("Extracting raw records from %s", path)
    if suffix == ".csv":
        records = _extract_csv(path, extracted_at)
    elif suffix == ".json":
        records = _extract_json(path, extracted_at)
    else:
        raise ValueError(
            f"Unsupported file extension '{suffix}' for {path}. Expected .csv or .json."
        )

    logger.info("Extracted %d records from %s", len(records), path.name)
    return records


def extract_records_from_directory(
    directory_path: Union[str, Path],
    recursive: bool = False,
) -> List[RawFileRecord]:
    """Extract records from all supported (.csv, .json) files in a directory."""
    dir_path = Path(directory_path)
    if not dir_path.exists() or not dir_path.is_dir():
        raise NotADirectoryError(f"Directory not found: {dir_path}")

    pattern = "**/*" if recursive else "*"
    files = sorted(
        p
        for p in dir_path.glob(pattern)
        if p.is_file() and p.suffix.lower() in {".csv", ".json"}
    )

    all_records: List[RawFileRecord] = []
    for file_p in files:
        all_records.extend(extract_records_from_file(file_p))

    logger.info(
        "Extracted %d total records across %d files in %s",
        len(all_records),
        len(files),
        dir_path,
    )
    return all_records