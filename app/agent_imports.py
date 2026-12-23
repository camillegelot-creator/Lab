from .extensions import db
from .import_service import classify_items
from .importers import ImportItem, hashed_key
from .models import CatalogEntry, PhysicalUnit, Protocol, StorageLocation
from .schemas import ATTRIBUTE_FIELDS, ENTRY_TYPES
from .utils import clean_text, clean_url, json_safe, multiline_text, normalize_key, parse_date_value

AGENT_PROFILE = "agent"
AGENT_TARGET_TYPES = {"catalog_entry", "storage_location", "physical_unit", "protocol"}
CATALOG_FIELDS = {
    "entry_type",
    "name",
    "aliases",
    "category",
    "supplier",
    "supplier_ref",
    "manufacturer",
    "manufacturer_ref",
    "catalog_url",
    "benchling_url",
    "legacy_location",
    "notes",
    "attributes",
}
LOCATION_FIELDS = {
    "name",
    "location_type",
    "parent_source_key",
    "parent_id",
    "temperature",
    "format",
    "notes",
}
UNIT_FIELDS = {
    "parent_source_key",
    "catalog_entry_id",
    "location_source_key",
    "storage_location_id",
    "legacy_name",
    "label",
    "position",
    "lot",
    "quantity",
    "unit",
    "expiry_date",
    "status",
    "legacy_location",
    "notes",
}
PROTOCOL_FIELDS = {"title", "content", "entry_names", "entry_ids"}
LOCATION_TYPES = {"room", "freezer", "rack", "box", "position", "nitrogen", "other"}
UNIT_STATUSES = {"active", "needs_review", "consumed", "archived"}
AGENT_BLOCKED_ATTRIBUTES = {"source_orders", "last_order"}
MULTILINE_FIELDS = {"aliases", "notes", "content", "verification", "origin_date", "culture_notes"}


def require_object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} doit être un objet JSON.")
    return value


def reject_unknown_fields(data, allowed, label):
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise ValueError(f"Champs non autorisés pour {label} : {', '.join(unknown)}.")


def clean_field(field, value):
    if value is None:
        return ""
    if isinstance(value, dict | list):
        raise ValueError(f"Le champ {field} doit être une valeur simple.")
    if field in MULTILINE_FIELDS:
        return multiline_text(value)
    return clean_text(value)


def clean_string_list(value, field):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"Le champ {field} doit être une liste de textes.")
    return [clean_text(item) for item in value if clean_text(item)]


def latest_protocol_version(title):
    expected = normalize_key(title)
    versions = [
        protocol.version
        for protocol in db.session.scalars(db.select(Protocol))
        if normalize_key(protocol.title) == expected
    ]
    return max(versions, default=0)


def normalize_catalog(data):
    reject_unknown_fields(data, CATALOG_FIELDS, "une fiche catalogue")
    entry_type = clean_text(data.get("entry_type"))
    if entry_type not in ENTRY_TYPES:
        raise ValueError("Type de fiche catalogue invalide.")
    normalized = {
        field: clean_field(field, data[field])
        for field in CATALOG_FIELDS
        if field in data and field != "attributes"
    }
    normalized["entry_type"] = entry_type
    raw_attributes = data.get("attributes") or {}
    require_object(raw_attributes, "attributes")
    allowed_attributes = {
        field["name"] for field in ATTRIBUTE_FIELDS.get(entry_type, [])
    } - AGENT_BLOCKED_ATTRIBUTES
    if entry_type == "plasmid":
        allowed_attributes = {
            field for field in allowed_attributes if not field.startswith("sequencing_")
        }
    reject_unknown_fields(raw_attributes, allowed_attributes, "les attributs agent")
    normalized["attributes"] = {
        key: clean_field(key, value) for key, value in raw_attributes.items()
    }
    for field in ("catalog_url", "benchling_url"):
        if normalized.get(field):
            normalized[field] = clean_url(normalized[field])
    if entry_type != "plasmid" and normalized.get("benchling_url"):
        raise ValueError("Un lien Benchling est réservé aux plasmides.")
    return normalized


def normalize_location(data):
    reject_unknown_fields(data, LOCATION_FIELDS, "un emplacement")
    normalized = {
        field: clean_field(field, data[field]) for field in LOCATION_FIELDS if field in data
    }
    location_type = normalized.get("location_type", "other")
    if location_type not in LOCATION_TYPES:
        raise ValueError("Type d’emplacement invalide.")
    normalized["location_type"] = location_type
    return normalized


def normalize_unit(data):
    reject_unknown_fields(data, UNIT_FIELDS, "une unité physique")
    normalized = {
        field: clean_field(field, data[field])
        for field in UNIT_FIELDS
        if field in data and field not in {"quantity", "expiry_date"}
    }
    quantity = data.get("quantity", 1)
    if isinstance(quantity, bool):
        raise ValueError("La quantité doit être un entier positif.")
    try:
        quantity = int(quantity)
    except (TypeError, ValueError) as error:
        raise ValueError("La quantité doit être un entier positif.") from error
    if quantity < 1:
        raise ValueError("La quantité doit être un entier positif.")
    normalized["quantity"] = quantity
    expiry = parse_date_value(data.get("expiry_date"))
    if data.get("expiry_date") and not expiry:
        raise ValueError("Date de péremption invalide.")
    normalized["expiry_date"] = expiry.isoformat() if expiry else ""
    status = normalized.get("status") or "active"
    if status not in UNIT_STATUSES:
        raise ValueError("Statut d’unité invalide.")
    normalized["status"] = status
    return normalized


def normalize_protocol(data, item):
    reject_unknown_fields(data, PROTOCOL_FIELDS, "un protocole")
    normalized = {
        field: clean_field(field, data[field]) for field in ("title", "content") if field in data
    }
    has_names = "entry_names" in data
    has_ids = "entry_ids" in data
    if has_names and has_ids:
        raise ValueError("Utiliser entry_names ou entry_ids, pas les deux pour un protocole.")
    entry_ids = []
    if has_ids:
        entry_ids = clean_string_list(data["entry_ids"], "entry_ids")
        for entry_id in entry_ids:
            if not db.session.get(CatalogEntry, entry_id):
                item.related.append(f"Fiche catalogue {entry_id} introuvable.")
    elif has_names:
        names = clean_string_list(data["entry_names"], "entry_names")
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        for name in names:
            expected = normalize_key(name)
            matches = [entry for entry in entries if normalize_key(entry.name) == expected]
            if len(matches) != 1:
                item.related.append(
                    f"Lien catalogue ambigu ou introuvable pour « {name} » ; utiliser entry_ids."
                )
            else:
                entry_ids.append(matches[0].id)
    normalized["entry_ids"] = entry_ids
    title = normalized.get("title", "")
    normalized["version"] = latest_protocol_version(title) + 1 if title else 1
    return normalized


def source_key_for(item):
    data = item.data
    if item.target_type == "catalog_entry":
        return hashed_key(
            "agent_catalog",
            normalize_key(data.get("entry_type")),
            normalize_key(data.get("name")),
            normalize_key(data.get("supplier")),
            normalize_key(data.get("supplier_ref")),
            normalize_key(data.get("manufacturer_ref")),
        )
    if item.target_type == "storage_location":
        return hashed_key(
            "agent_location",
            normalize_key(data.get("name")),
            normalize_key(data.get("location_type")),
            normalize_key(data.get("parent_source_key") or data.get("parent_id")),
        )
    if item.target_type == "physical_unit":
        return hashed_key(
            "agent_unit",
            normalize_key(data.get("parent_source_key") or data.get("catalog_entry_id")),
            normalize_key(data.get("location_source_key") or data.get("storage_location_id")),
            normalize_key(data.get("position")),
            normalize_key(data.get("label") or data.get("legacy_name")),
        )
    return hashed_key(
        "agent_protocol",
        normalize_key(data.get("title")),
        data.get("version", 1),
    )


def normalize_agent_items(raw_items):
    if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= 100:
        raise ValueError("items doit contenir entre 1 et 100 éléments.")
    items = []
    for row_number, raw_item in enumerate(raw_items, 1):
        require_object(raw_item, f"items[{row_number}]")
        reject_unknown_fields(
            raw_item, {"target_type", "source_key", "data"}, f"items[{row_number}]"
        )
        target_type = clean_text(raw_item.get("target_type"))
        if target_type not in AGENT_TARGET_TYPES:
            raise ValueError(f"Type de cible agent non autorisé : {target_type or 'vide'}.")
        data = require_object(raw_item.get("data"), f"items[{row_number}].data")
        item = ImportItem(target_type, "", row_number, {})
        if target_type == "catalog_entry":
            item.data = normalize_catalog(data)
        elif target_type == "storage_location":
            item.data = normalize_location(data)
        elif target_type == "physical_unit":
            item.data = normalize_unit(data)
        else:
            item.data = normalize_protocol(data, item)
        source_key = clean_text(raw_item.get("source_key"))
        if len(source_key) > 255:
            raise ValueError("source_key ne peut pas dépasser 255 caractères.")
        item.source_key = source_key or source_key_for(item)
        items.append(item)
    return items


def related_catalog_entry(item, items):
    data = item.data
    entry_id = data.get("catalog_entry_id")
    if entry_id:
        return db.session.get(CatalogEntry, entry_id)
    source_key = data.get("parent_source_key")
    if source_key:
        existing = db.session.scalar(
            db.select(CatalogEntry).where(CatalogEntry.source_key == source_key)
        )
        if existing:
            return existing
        for candidate in items:
            if candidate.target_type == "catalog_entry" and candidate.source_key == source_key:
                return candidate
    return None


def location_cycle(target, parent):
    seen = set()
    while parent:
        if target and parent.id == target.id:
            return True
        if parent.id in seen:
            return True
        seen.add(parent.id)
        parent = parent.parent
    return False


def validate_agent_classification(item, row, items):
    messages = list(item.related)
    data = item.data
    target = None
    if row.get("target_id"):
        model = {
            "catalog_entry": CatalogEntry,
            "storage_location": StorageLocation,
            "physical_unit": PhysicalUnit,
            "protocol": Protocol,
        }[item.target_type]
        target = db.session.get(model, row["target_id"])
    if item.target_type == "catalog_entry" and target:
        if target.entry_type != data.get("entry_type"):
            messages.append("Le type d’une fiche existante ne peut pas être changé par l’agent.")
    if item.target_type == "protocol" and row.get("action") == "update":
        messages.append(
            "Un protocole agent crée une nouvelle version au lieu d’écraser l’existante."
        )
    if item.target_type == "physical_unit":
        parent = related_catalog_entry(item, items)
        if target and target.catalog_entry:
            parent = target.catalog_entry
        if row.get("action") == "create" and parent is None:
            messages.append("Une fiche lignée parente est obligatoire pour créer un tube agent.")
        if isinstance(parent, CatalogEntry) and parent.entry_type != "cell_line":
            messages.append("Les tubes structurés hors lignées cellulaires sont différés.")
        elif parent is not None and not isinstance(parent, CatalogEntry):
            if parent.data.get("entry_type") != "cell_line":
                messages.append("Les tubes structurés hors lignées cellulaires sont différés.")
        location_id = data.get("storage_location_id")
        if location_id and not db.session.get(StorageLocation, location_id):
            messages.append(f"Emplacement {location_id} introuvable.")
        entry_id = data.get("catalog_entry_id")
        if entry_id and not db.session.get(CatalogEntry, entry_id):
            messages.append(f"Fiche catalogue {entry_id} introuvable.")
    if item.target_type == "storage_location":
        parent = None
        if data.get("parent_id"):
            parent = db.session.get(StorageLocation, data["parent_id"])
            if parent is None:
                messages.append(f"Emplacement parent {data['parent_id']} introuvable.")
        elif data.get("parent_source_key"):
            parent = db.session.scalar(
                db.select(StorageLocation).where(
                    StorageLocation.source_key == data["parent_source_key"]
                )
            )
        if parent and location_cycle(target, parent):
            messages.append("La hiérarchisation créée une boucle d’emplacements.")
    if messages:
        row["action"] = "conflict"
        row["message"] = " ".join(message for message in messages if message)
    return row


def classify_agent_items(items):
    classified = classify_items(items)
    return [
        validate_agent_classification(item, row, items)
        for item, row in zip(items, classified, strict=True)
    ]


def agent_row_payload(row):
    return {
        "row_number": row.row_number,
        "action": row.action,
        "target_type": row.target_type,
        "source_key": row.source_key,
        "data": json_safe((row.payload or {}).get("data") or {}),
        "message": row.message,
    }
