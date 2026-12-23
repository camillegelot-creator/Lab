import hashlib
import json

from .agent_imports import AGENT_BLOCKED_ATTRIBUTES
from .schemas import ATTRIBUTE_FIELDS
from .utils import json_safe


def canonical_hash(value):
    serialized = json.dumps(
        json_safe(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def preview_digest(batch):
    rows = sorted(batch.rows, key=lambda row: (row.row_number, row.id))
    return canonical_hash(
        {
            "profile": batch.profile,
            "rows": [
                {
                    "row_number": row.row_number,
                    "action": row.action,
                    "target_type": row.target_type,
                    "source_key": row.source_key,
                    "data": (row.payload or {}).get("data") or {},
                }
                for row in rows
            ],
        }
    )


def agent_attributes(entry):
    allowed = {field["name"] for field in ATTRIBUTE_FIELDS.get(entry.entry_type, [])}
    allowed -= AGENT_BLOCKED_ATTRIBUTES
    if entry.entry_type == "plasmid":
        allowed = {field for field in allowed if not field.startswith("sequencing_")}
    return {
        key: value
        for key, value in (entry.attributes or {}).items()
        if key in allowed and value not in (None, "", [])
    }


def serialize_catalog_entry(entry):
    return {
        "id": entry.id,
        "source_key": entry.source_key,
        "entry_type": entry.entry_type,
        "name": entry.name,
        "aliases": entry.aliases,
        "category": entry.category,
        "supplier": entry.supplier,
        "supplier_ref": entry.supplier_ref,
        "manufacturer": entry.manufacturer,
        "manufacturer_ref": entry.manufacturer_ref,
        "catalog_url": entry.catalog_url,
        "benchling_url": entry.benchling_url,
        "legacy_location": entry.legacy_location,
        "notes": entry.notes,
        "attributes": agent_attributes(entry),
    }


def serialize_location(location):
    return {
        "id": location.id,
        "source_key": location.source_key,
        "name": location.name,
        "location_type": location.location_type,
        "parent_id": location.parent_id,
        "full_name": location.full_name,
        "temperature": location.temperature,
        "format": location.format,
        "notes": location.notes,
    }


def serialize_unit(unit):
    return {
        "id": unit.id,
        "source_key": unit.source_key,
        "catalog_entry_id": unit.catalog_entry_id,
        "catalog_entry_name": unit.catalog_entry.name if unit.catalog_entry else "",
        "storage_location_id": unit.storage_location_id,
        "location_path": unit.location_path,
        "legacy_name": unit.legacy_name,
        "label": unit.label,
        "position": unit.position,
        "lot": unit.lot,
        "quantity": unit.quantity,
        "unit": unit.unit,
        "expiry_date": unit.expiry_date.isoformat() if unit.expiry_date else None,
        "status": unit.status,
        "legacy_location": unit.legacy_location,
        "notes": unit.notes,
    }


def serialize_protocol(protocol):
    return {
        "id": protocol.id,
        "source_key": protocol.source_key,
        "title": protocol.title,
        "content": protocol.content,
        "version": protocol.version,
        "entry_ids": [entry.id for entry in protocol.entries],
        "entry_names": [entry.name for entry in protocol.entries],
        "created_at": protocol.created_at.isoformat(),
        "updated_at": protocol.updated_at.isoformat(),
    }


def serialize_batch(batch):
    rows = sorted(batch.rows, key=lambda row: row.id)
    return {
        "id": batch.id,
        "profile": batch.profile,
        "filename": batch.filename,
        "status": batch.status,
        "warnings": batch.warnings,
        "summary": batch.summary,
        "preview_digest": preview_digest(batch),
        "created_by_id": batch.created_by_id,
        "created_at": batch.created_at.isoformat(),
        "confirmed_at": batch.confirmed_at.isoformat() if batch.confirmed_at else None,
        "rows": [
            {
                "row_number": row.row_number,
                "action": row.action,
                "target_type": row.target_type,
                "target_id": row.target_id,
                "source_key": row.source_key,
                "display_name": row.display_name,
                "message": row.message,
                "data": json_safe((row.payload or {}).get("data") or {}),
            }
            for row in rows
        ],
    }
