from collections import Counter
from copy import deepcopy

from flask_login import current_user
from sqlalchemy import Date, Integer, Numeric

from .extensions import db
from .models import (
    CatalogEntry,
    GrantAccount,
    Order,
    OrderAdminInfo,
    OrderLine,
    PhysicalUnit,
    Protocol,
    StorageLocation,
    utcnow,
)
from .schemas import CORRECTION_PROFILE, validate_catalog_data
from .utils import (
    json_safe,
    multiple_product_signals,
    normalize_key,
    parse_date_value,
    parse_decimal,
    record_audit,
)

TARGET_MODELS = {
    "catalog_entry": CatalogEntry,
    "storage_location": StorageLocation,
    "physical_unit": PhysicalUnit,
    "order": Order,
    "protocol": Protocol,
}
APPLY_PRIORITY = {
    "storage_location": 0,
    "catalog_entry": 1,
    "protocol": 2,
    "physical_unit": 3,
    "order": 4,
}
COMMON_CATALOG_FIELDS = (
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
)
CORRECTION_CLEARABLE_FIELDS = set(COMMON_CATALOG_FIELDS) - {"entry_type", "name"}
CORRECTION_METADATA_FIELDS = (
    "correction_profile",
    "correction_target_id",
    "clear_fields",
    "clear_attributes",
)


def is_catalog_correction(data):
    return data.get("correction_profile") == CORRECTION_PROFILE


def correction_entry_data(entry):
    data = {field: deepcopy(getattr(entry, field)) for field in COMMON_CATALOG_FIELDS}
    data["attributes"] = deepcopy(entry.attributes or {})
    return data


def merge_catalog_correction(entry, patch):
    before = correction_entry_data(entry)
    merged = deepcopy(before)
    for field in COMMON_CATALOG_FIELDS:
        if field in patch and patch[field] not in (None, "", []):
            merged[field] = deepcopy(patch[field])
    attributes = merged["attributes"]
    for key, value in (patch.get("attributes") or {}).items():
        if value not in (None, "", []):
            attributes[key] = deepcopy(value)
    clear_fields = set(patch.get("clear_fields") or [])
    if not clear_fields <= CORRECTION_CLEARABLE_FIELDS:
        raise ValueError("Effacement de champ interdit dans la correction.")
    for field in clear_fields:
        merged[field] = ""
    for key in patch.get("clear_attributes") or []:
        attributes.pop(key, None)
    for field in CORRECTION_METADATA_FIELDS:
        merged[field] = deepcopy(patch.get(field))
    validate_catalog_data(merged)
    return merged, before


def by_source_key(model, source_key):
    if not source_key:
        return None
    return db.session.scalar(db.select(model).where(model.source_key == source_key))


def attribute_value(entry, key):
    return normalize_key((entry.attributes or {}).get(key, ""))


def natural_catalog_matches(item):
    data = item.data
    name = normalize_key(data.get("name"))
    entry_type = data.get("entry_type")
    candidates = [
        entry
        for entry in db.session.scalars(
            db.select(CatalogEntry).where(CatalogEntry.entry_type == entry_type)
        )
        if normalize_key(entry.name) == name
    ]
    attributes = data.get("attributes") or {}
    for key in ("bank_number", "legacy_id"):
        expected = normalize_key(attributes.get(key))
        if expected:
            narrowed = [entry for entry in candidates if attribute_value(entry, key) == expected]
            return narrowed
    for field in ("supplier_ref", "manufacturer_ref", "catalog_url", "benchling_url"):
        expected = normalize_key(data.get(field))
        if expected:
            narrowed = [
                entry for entry in candidates if normalize_key(getattr(entry, field)) == expected
            ]
            if not narrowed:
                return []
            candidates = narrowed
    expected_supplier = normalize_key(data.get("supplier"))
    if expected_supplier:
        narrowed = [
            entry for entry in candidates if normalize_key(entry.supplier) == expected_supplier
        ]
        if narrowed:
            candidates = narrowed
    expected_reference = normalize_key(attributes.get("reference_raw"))
    if expected_reference:
        narrowed = [
            entry
            for entry in candidates
            if attribute_value(entry, "reference_raw") == expected_reference
        ]
        if narrowed:
            candidates = narrowed
    return candidates


def classify_catalog_correction(item, target_id_counts):
    patch = deepcopy(item.data)
    target_id = patch.get("correction_target_id") or ""
    target = db.session.get(CatalogEntry, target_id) if target_id else None
    action = "update" if target else "conflict"
    message = item.message
    payload_data = patch
    payload_extra = {}
    if not target_id:
        action = "conflict"
        message = "UUID Lab cible manquant ; aucune création autorisée."
    elif target is None:
        action = "conflict"
        message = "Fiche cible introuvable ; aucune création autorisée."
    elif target_id_counts[target_id] > 1:
        action = "conflict"
        message = "UUID Lab dupliqué dans ce lot ; arbitrage manuel requis."
    elif target.entry_type != patch.get("entry_type"):
        action = "conflict"
        message = "Le type de fiche ne correspond pas à la cible UUID."
    elif patch.get("correction_error"):
        action = "conflict"
        message = patch["correction_error"]
    else:
        try:
            payload_data, before = merge_catalog_correction(target, patch)
            payload_extra = {
                "correction_patch": json_safe(patch),
                "correction_before": json_safe(before),
            }
        except ValueError as error:
            action = "conflict"
            message = str(error)
    return {
        "row_number": item.row_number,
        "action": action,
        "target_type": "catalog_entry",
        "target_id": target.id if target else None,
        "source_key": target.source_key if target else item.source_key,
        "payload": {"data": json_safe(payload_data), **payload_extra},
        "message": message,
    }


def classify_items(items):
    batch_keys = {item.source_key for item in items}
    source_key_counts = Counter(item.source_key for item in items if item.source_key)
    correction_target_id_counts = Counter(
        item.data.get("correction_target_id")
        for item in items
        if is_catalog_correction(item.data) and item.data.get("correction_target_id")
    )
    classified = []
    for item in items:
        if is_catalog_correction(item.data):
            classified.append(classify_catalog_correction(item, correction_target_id_counts))
            continue
        duplicate_source = bool(item.source_key) and source_key_counts[item.source_key] > 1
        model = TARGET_MODELS[item.target_type]
        target = by_source_key(model, item.source_key)
        message = item.message
        ambiguous = False
        if item.target_type == "catalog_entry" and not target:
            matches = natural_catalog_matches(item)
            if len(matches) == 1:
                target = matches[0]
            elif len(matches) > 1:
                ambiguous = True
                message = "Plusieurs fiches existantes correspondent ; arbitrage manuel requis."
        action = "update" if target else "create"
        if ambiguous:
            action = "conflict"
        if duplicate_source:
            action = "conflict"
            message = "Identifiant source dupliqué dans ce lot ; arbitrage manuel requis."
        data = item.data
        if item.target_type == "catalog_entry" and not data.get("name"):
            action = "conflict"
            message = "Nom obligatoire manquant."
        if item.target_type == "protocol" and not data.get("title"):
            action = "conflict"
            message = "Titre de protocole manquant."
        if item.target_type == "order" and not data.get("lines"):
            action = "conflict"
            message = "Commande sans ligne produit."
        if item.target_type == "catalog_entry":
            signals = multiple_product_signals(data.get("name", ""))
            if len(signals) >= 2:
                action = "conflict"
                signals_text = ", ".join(signals)
                message = (
                    "Une ligne = un produit : le nom semble contenir plusieurs produits "
                    f"({signals_text}) ; créer une fiche par produit."
                )
        if item.target_type == "order":
            for line_index, line_data in enumerate(data.get("lines") or [], start=1):
                if len(multiple_product_signals(line_data.get("product_name", ""))) >= 2:
                    action = "conflict"
                    message = (
                        f"Une ligne = un produit : la ligne {line_index} semble contenir "
                        "plusieurs produits ; découper la ligne avant import."
                    )
                    break
        for field, parent_type in (
            ("parent_source_key", "catalog_entry"),
            ("location_source_key", "storage_location"),
        ):
            parent_key = data.get(field)
            if not parent_key:
                continue
            if item.target_type == "storage_location" and field == "parent_source_key":
                parent_type = "storage_location"
            parent_model = TARGET_MODELS[parent_type]
            if parent_key not in batch_keys and not by_source_key(parent_model, parent_key):
                action = "conflict"
                message = f"Parent {parent_key} introuvable dans la base ou dans cet import."
        if item.target_type == "storage_location":
            parent_key = data.get("parent_source_key")
            if (
                parent_key
                and parent_key not in batch_keys
                and not by_source_key(StorageLocation, parent_key)
            ):
                action = "conflict"
                message = f"Emplacement parent {parent_key} introuvable."
        classified.append(
            {
                "row_number": item.row_number,
                "action": action,
                "target_type": item.target_type,
                "target_id": target.id if target else None,
                "source_key": item.source_key,
                "payload": {"data": json_safe(data)},
                "message": message,
            }
        )
    conflict_keys = {
        row["source_key"] for row in classified if row["action"] == "conflict" and row["source_key"]
    }
    for row in classified:
        data = row["payload"]["data"]
        parent_keys = {
            data.get("parent_source_key"),
            data.get("location_source_key"),
        }
        if row["action"] != "conflict" and parent_keys & conflict_keys:
            row["action"] = "conflict"
            row["message"] = "Une fiche parente de ce lot est en conflit ; arbitrage manuel requis."
    return classified


def column_value(model, field, value):
    column = model.__table__.columns.get(field)
    if column is None:
        return None
    if isinstance(column.type, Date):
        return parse_date_value(value)
    if isinstance(column.type, Numeric):
        return parse_decimal(value)
    if isinstance(column.type, Integer) and value not in (None, ""):
        return int(value)
    return value


def model_values(model, data, excluded=()):
    values = {}
    for field in model.__table__.columns.keys():
        if field in {"id", "created_at", "updated_at", "confirmed_at"} or field in excluded:
            continue
        if field not in data:
            continue
        values[field] = column_value(model, field, data[field])
    return values


def update_nonempty(target, data, fields):
    for field in fields:
        if field not in data:
            continue
        value = data[field]
        if value in (None, "", []):
            continue
        setattr(target, field, column_value(type(target), field, value))


def update_catalog(entry, data):
    update_nonempty(entry, data, COMMON_CATALOG_FIELDS)
    incoming = data.get("attributes") or {}
    attributes = dict(entry.attributes or {})
    for key, value in incoming.items():
        if value not in (None, "", []):
            attributes[key] = value
    entry.attributes = attributes


def resolve_grant(reference):
    expected = normalize_key(reference)
    if not expected:
        return None
    matches = [
        grant
        for grant in db.session.scalars(db.select(GrantAccount))
        if expected in {normalize_key(grant.code), normalize_key(grant.name)}
    ]
    return matches[0] if len(matches) == 1 else None


def resolve_line_entry(data):
    if data.get("catalog_source_key"):
        return by_source_key(CatalogEntry, data["catalog_source_key"])
    name = normalize_key(data.get("product_name"))
    candidates = [
        entry
        for entry in db.session.scalars(db.select(CatalogEntry))
        if normalize_key(entry.name) == name
    ]
    for field in ("supplier_ref", "catalog_url"):
        expected = normalize_key(data.get(field))
        if expected:
            narrowed = [
                entry for entry in candidates if normalize_key(getattr(entry, field)) == expected
            ]
            if narrowed:
                candidates = narrowed
    return candidates[0] if len(candidates) == 1 else None


def apply_order(row, data, actor_id=None):
    order = db.session.get(Order, row.target_id) if row.action == "update" else None
    if order is None:
        created_by_id = actor_id if actor_id is not None else current_user.id
        order = Order(source_key=row.source_key, created_by_id=created_by_id)
        db.session.add(order)
    values = model_values(
        Order,
        data,
        excluded=("source_key", "created_by_id", "grant_account_id"),
    )
    for field, value in values.items():
        if row.action == "create" or value not in (None, ""):
            setattr(order, field, value)
    order.source_key = row.source_key
    order.grant_account = resolve_grant(data.get("grant_reference", ""))
    if data.get("lines"):
        order.lines.clear()
        for line_data in data["lines"]:
            values = model_values(
                OrderLine,
                line_data,
                excluded=("id", "order_id", "catalog_entry_id"),
            )
            line = OrderLine(**values)
            order.lines.append(line)
            db.session.add(line)
            line.catalog_entry = resolve_line_entry(line_data)
    admin_data = data.get("admin_info") or {}
    if admin_data:
        info = order.admin_info or OrderAdminInfo(order=order)
        for field, value in model_values(
            OrderAdminInfo, admin_data, excluded=("id", "order_id")
        ).items():
            setattr(info, field, value)
        db.session.add(info)
    db.session.flush()
    return order


def apply_row(row, actor_id=None):
    data = row.payload.get("data") or {}
    correction = is_catalog_correction(data)
    if correction:
        target_id = data.get("correction_target_id") or ""
        target = db.session.get(CatalogEntry, target_id) if target_id else None
        if (
            row.target_type != "catalog_entry"
            or row.action != "update"
            or not target_id
            or row.target_id != target_id
            or target is None
            or row.source_key != target.source_key
        ):
            raise ValueError(
                "La cible UUID de la correction a changé ; nouvelle prévisualisation requise."
            )
    if row.target_type == "order":
        return apply_order(row, data, actor_id=actor_id)
    if row.target_type == "protocol" and row.action == "create" and data.get("version"):
        expected_title = normalize_key(data.get("title"))
        expected_version = int(data["version"])
        version_conflict = any(
            normalize_key(protocol.title) == expected_title and protocol.version >= expected_version
            for protocol in db.session.scalars(db.select(Protocol))
        )
        if version_conflict:
            raise ValueError(
                f"Une version {expected_version} ou ultérieure de ce protocole existe déjà ; "
                "créer une nouvelle prévisualisation."
            )
    model = TARGET_MODELS[row.target_type]
    target = db.session.get(model, row.target_id) if row.action == "update" else None
    if target is None:
        target = model(source_key=row.source_key)
        db.session.add(target)
    if row.action == "create" and hasattr(target, "created_by_id"):
        target.created_by_id = actor_id if actor_id is not None else current_user.id
    if row.target_type == "catalog_entry":
        if row.action == "create":
            values = model_values(
                CatalogEntry,
                data,
                excluded=("source_key", "created_by_id", "attributes"),
            )
            for field, value in values.items():
                setattr(target, field, value)
            target.attributes = data.get("attributes") or {}
        else:
            update_catalog(target, data)
            if correction:
                for field in data.get("clear_fields") or []:
                    setattr(target, field, "")
                attributes = dict(target.attributes or {})
                for key in data.get("clear_attributes") or []:
                    attributes.pop(key, None)
                target.attributes = attributes
        if row.action == "create" or (not target.source_key and not correction):
            target.source_key = row.source_key
    elif row.target_type == "storage_location":
        values = model_values(
            StorageLocation,
            data,
            excluded=("source_key", "parent_id"),
        )
        for field, value in values.items():
            if row.action == "create" or value not in (None, ""):
                setattr(target, field, value)
        parent_key = data.get("parent_source_key")
        parent_id = data.get("parent_id")
        parent = (
            db.session.get(StorageLocation, parent_id)
            if parent_id
            else by_source_key(StorageLocation, parent_key)
            if parent_key
            else None
        )
        if (parent_key or parent_id) and parent is None:
            raise ValueError(f"Emplacement parent introuvable : {parent_key or parent_id}")
        if parent_key or parent_id or row.action == "create":
            target.parent = parent
        if row.action == "create" or not target.source_key:
            target.source_key = row.source_key
    elif row.target_type == "physical_unit":
        values = model_values(
            PhysicalUnit,
            data,
            excluded=(
                "source_key",
                "catalog_entry_id",
                "storage_location_id",
                "created_at",
                "updated_at",
            ),
        )
        for field, value in values.items():
            if row.action == "create" or value not in (None, ""):
                setattr(target, field, value)
        parent_key = data.get("parent_source_key")
        parent_id = data.get("catalog_entry_id")
        location_key = data.get("location_source_key")
        location_id = data.get("storage_location_id")
        catalog_entry = (
            db.session.get(CatalogEntry, parent_id)
            if parent_id
            else by_source_key(CatalogEntry, parent_key)
            if parent_key
            else None
        )
        location = (
            db.session.get(StorageLocation, location_id)
            if location_id
            else by_source_key(StorageLocation, location_key)
            if location_key
            else None
        )
        if (parent_key or parent_id) and catalog_entry is None:
            raise ValueError(f"Fiche catalogue parente introuvable : {parent_key or parent_id}")
        if (location_key or location_id) and location is None:
            raise ValueError(f"Emplacement parent introuvable : {location_key or location_id}")
        if parent_key or parent_id or row.action == "create":
            target.catalog_entry = catalog_entry
        if location_key or location_id or row.action == "create":
            target.storage_location = location
        if row.action == "create" or not target.source_key:
            target.source_key = row.source_key
    elif row.target_type == "protocol":
        values = model_values(Protocol, data, excluded=("source_key", "created_by_id"))
        for field, value in values.items():
            if row.action == "create" or value not in (None, ""):
                setattr(target, field, value)
        entries = None
        if "entry_ids" in data:
            entry_ids = list(dict.fromkeys(data.get("entry_ids") or []))
            entries = (
                db.session.scalars(
                    db.select(CatalogEntry).where(CatalogEntry.id.in_(entry_ids))
                ).all()
                if entry_ids
                else []
            )
            if len(entries) != len(entry_ids):
                raise ValueError("Une fiche catalogue liée au protocole est introuvable.")
        elif "entry_names" in data or row.action == "create":
            entries = []
            for name in data.get("entry_names", []):
                expected = normalize_key(name)
                matches = [
                    entry
                    for entry in db.session.scalars(db.select(CatalogEntry))
                    if normalize_key(entry.name) == expected
                ]
                if len(matches) == 1:
                    entries.append(matches[0])
        if entries is not None:
            target.entries = entries
        if row.action == "create" or not target.source_key:
            target.source_key = row.source_key
    else:
        raise ValueError(f"Type d’import non pris en charge : {row.target_type}")
    db.session.flush()
    return target


def apply_batch(batch, actor_id=None):
    from .import_review import assert_batch_ready

    rows = sorted(
        batch.rows,
        key=lambda row: (APPLY_PRIORITY.get(row.target_type, 99), row.row_number, row.id),
    )
    assert_batch_ready(batch)
    for row in rows:
        if row.review_status == "ignored" or row.action not in {"create", "update"}:
            continue
        target = apply_row(row, actor_id=actor_id)
        row.target_id = target.id
        row.message = "Importé. " + row.message
        record_audit(
            f"import.{row.target_type}",
            row.target_type,
            target.id,
            {"batch_id": batch.id, "source_key": row.source_key},
            user_id=actor_id,
        )
    batch.status = "confirmed"
    batch.confirmed_at = utcnow()
    db.session.flush()
