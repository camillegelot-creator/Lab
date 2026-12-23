import re
from copy import deepcopy

from .extensions import db
from .importers import ImportItem, hashed_key
from .models import CatalogEntry, ImportRow, Order, utcnow
from .schemas import (
    ATTRIBUTE_FIELDS,
    CORRECTION_PROFILE,
    parse_expense_category,
    validate_catalog_data,
)
from .utils import clean_text, multiline_text, normalize_key, parse_date_value

REVIEW_TARGET_TYPES = {"catalog_entry", "order"}
MANUAL_REASONS = {"manual_flag", "manual_edit", "manual_split"}
COMMON_CATALOG_FIELDS = {
    "name": clean_text,
    "aliases": multiline_text,
    "category": clean_text,
    "supplier": clean_text,
    "supplier_ref": clean_text,
    "manufacturer": clean_text,
    "manufacturer_ref": clean_text,
    "catalog_url": clean_text,
    "benchling_url": clean_text,
    "legacy_location": clean_text,
    "notes": multiline_text,
}


class ReviewRequiredError(ValueError):
    def __init__(self, row_id, message):
        super().__init__(message)
        self.row_id = row_id


class DuplicateDetectedError(ReviewRequiredError):
    pass


def value(row, key, default=None):
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def row_data(row):
    return (value(row, "payload", {}) or {}).get("data") or {}


def row_id(row):
    return value(row, "id")


def same_row(first, second):
    if first is second:
        return True
    first_id = row_id(first)
    second_id = row_id(second)
    return first_id is not None and second_id is not None and first_id == second_id


def display_name(row):
    data = row_data(row)
    for key in ("name", "product_name", "title", "label", "legacy_name"):
        if data.get(key):
            return str(data[key])
    if value(row, "target_type") == "order":
        names = [
            clean_text(line.get("product_name"))
            for line in data.get("lines") or []
            if clean_text(line.get("product_name"))
        ]
        if names:
            return " | ".join(names)
    return clean_text(value(row, "source_key"))


def reference_values(data, target_type="catalog_entry"):
    if target_type == "order":
        values = [data.get("order_number"), data.get("lab_code")]
        values.extend(line.get("supplier_ref") for line in data.get("lines") or [])
    else:
        attributes = data.get("attributes") or {}
        values = [
            data.get("supplier_ref"),
            data.get("manufacturer_ref"),
            data.get("catalog_url"),
            data.get("benchling_url"),
            attributes.get("reference_raw"),
            attributes.get("source_reference"),
            attributes.get("bank_number"),
            attributes.get("legacy_id"),
        ]
    return {normalize_key(item) for item in values if normalize_key(item)}


def has_reference(data):
    attributes = data.get("attributes") or {}
    values = [
        data.get("supplier_ref"),
        data.get("manufacturer_ref"),
        attributes.get("reference_raw"),
        attributes.get("source_reference"),
        attributes.get("bank_number"),
        attributes.get("legacy_id"),
    ]
    return any(clean_text(item) for item in values)


def reference_display(data, target_type="catalog_entry"):
    if target_type == "order":
        parts = [clean_text(data.get("lab_code")), clean_text(data.get("order_number"))]
        parts.extend(
            clean_text(line.get("supplier_ref"))
            for line in data.get("lines") or []
            if clean_text(line.get("supplier_ref"))
        )
        return " · ".join(dict.fromkeys(part for part in parts if part))
    attributes = data.get("attributes") or {}
    for item in (
        data.get("supplier_ref"),
        data.get("manufacturer_ref"),
        attributes.get("reference_raw"),
        attributes.get("source_reference"),
        attributes.get("bank_number"),
        attributes.get("legacy_id"),
        data.get("catalog_url"),
        data.get("benchling_url"),
    ):
        if clean_text(item):
            return clean_text(item)
    return ""


def name_values(data):
    values = [data.get("name")]
    values.extend(multiline_text(data.get("aliases")).splitlines())
    return {normalize_key(item) for item in values if normalize_key(item)}


def catalog_entry_data(entry):
    return {
        "entry_type": entry.entry_type,
        "name": entry.name,
        "aliases": entry.aliases,
        "supplier_ref": entry.supplier_ref,
        "manufacturer_ref": entry.manufacturer_ref,
        "catalog_url": entry.catalog_url,
        "benchling_url": entry.benchling_url,
        "attributes": entry.attributes or {},
    }


def order_data(order):
    return {
        "year": order.year,
        "lab_code": order.lab_code,
        "order_number": order.order_number,
        "supplier": order.supplier,
        "lines": [
            {"product_name": line.product_name, "supplier_ref": line.supplier_ref}
            for line in order.lines
        ],
    }


def identity_match(data, other, target_type):
    if target_type == "catalog_entry":
        if normalize_key(data.get("entry_type")) != normalize_key(other.get("entry_type")):
            return False
        if name_values(data) & name_values(other):
            return True
        return bool(reference_values(data) & reference_values(other))
    year = clean_text(data.get("year"))
    other_year = clean_text(other.get("year"))
    if year or other_year:
        if year != other_year:
            return False
    if normalize_key(data.get("supplier")) != normalize_key(other.get("supplier")):
        return False
    number = normalize_key(data.get("order_number"))
    other_number = normalize_key(other.get("order_number"))
    code = normalize_key(data.get("lab_code"))
    other_code = normalize_key(other.get("lab_code"))
    if number or other_number:
        return bool(number and number == other_number)
    if code or other_code:
        return bool(code and code == other_code)
    names = {
        normalize_key(line.get("product_name"))
        for line in data.get("lines") or []
        if normalize_key(line.get("product_name"))
    }
    other_names = {
        normalize_key(line.get("product_name"))
        for line in other.get("lines") or []
        if normalize_key(line.get("product_name"))
    }
    references = reference_values(data, "order")
    other_references = reference_values(other, "order")
    return bool(
        names and names == other_names and (not references or references & other_references)
    )


def duplicate_candidates(row, batch_rows=None, include_target=False, entries=None, orders=None):
    data = row_data(row)
    target_type = value(row, "target_type")
    if target_type not in REVIEW_TARGET_TYPES:
        return []
    target_id = value(row, "target_id")
    source_key = value(row, "source_key", "")
    manual_split = "manual_split" in (value(row, "review_reasons", []) or [])
    candidates = []
    seen = set()

    def add(key, identifier, name, reference, origin, candidate_target_id=None):
        if key in seen:
            return
        seen.add(key)
        candidates.append(
            {
                "key": key,
                "id": str(identifier),
                "name": name,
                "reference": reference,
                "origin": origin,
                "target_id": candidate_target_id,
            }
        )

    if target_type == "catalog_entry":
        entries = (
            entries if entries is not None else db.session.scalars(db.select(CatalogEntry)).all()
        )
        for entry in entries:
            if entry.id == target_id and (
                not include_target or (entry.source_key == source_key and not manual_split)
            ):
                continue
            other = catalog_entry_data(entry)
            if (source_key and entry.source_key == source_key) or identity_match(
                data, other, target_type
            ):
                add(
                    f"database:{entry.id}",
                    entry.id,
                    entry.name,
                    reference_display(other, target_type),
                    "database",
                    entry.id,
                )
    else:
        orders = orders if orders is not None else db.session.scalars(db.select(Order)).all()
        for order in orders:
            if order.id == target_id and (
                not include_target or (order.source_key == source_key and not manual_split)
            ):
                continue
            other = order_data(order)
            if (source_key and order.source_key == source_key) or identity_match(
                data, other, target_type
            ):
                add(
                    f"database:{order.id}",
                    order.id,
                    order.reference,
                    reference_display(other, target_type),
                    "database",
                    order.id,
                )

    for other_row in batch_rows or []:
        if same_row(row, other_row):
            continue
        if value(other_row, "review_status") == "ignored":
            continue
        if value(other_row, "target_type") != target_type:
            continue
        other_data = row_data(other_row)
        other_source_key = value(other_row, "source_key", "")
        if (source_key and source_key == other_source_key) or identity_match(
            data, other_data, target_type
        ):
            other_id = row_id(other_row)
            key_part = other_id or f"{other_source_key}:{value(other_row, 'row_number')}"
            add(
                f"batch:{key_part}",
                other_id or key_part,
                display_name(other_row),
                reference_display(other_data, target_type),
                "batch",
                value(other_row, "target_id"),
            )
    return candidates


def label_review_reasons(raw_value):
    text = multiline_text(raw_value)
    if not text:
        return set()
    reasons = set()
    if re.search(r"\s+(?:et|&|\+)\s+|;", text, re.IGNORECASE) or "\n" in text:
        reasons.add("multiple_products")
    if re.search(
        r"^\s*\d+\s*(?:kits?|box|boites?|boîtes?|tubes?|packs?|rouleaux|plaques|flacons?|rxn|mg|ml|µl|ug)\b",
        text,
        re.IGNORECASE,
    ) or re.search(r"\*\s*\d+\b", text):
        reasons.add("quantity_in_name")
    if text.count("(") != text.count(")") or text.endswith(("-", ",", "/", "…", "...")):
        reasons.add("truncated_label")
    if re.search(r"non précisés?|détails non précisés|noms non précisés", text, re.IGNORECASE):
        reasons.add("unspecified_contents")
    if text.count(",") >= 2:
        reasons.add("complex_label")
    return reasons


def review_reasons_for_data(data, target_type, message=""):
    reasons = set()
    if message:
        reasons.add("parser_flag")
    if target_type == "catalog_entry":
        if not has_reference(data):
            reasons.add("missing_reference")
        reasons.update(label_review_reasons(data.get("name")))
    elif target_type == "order":
        if not clean_text(data.get("expense_category")):
            reasons.add("missing_expense_category")
        if data.get("expense_category_error"):
            reasons.add("invalid_expense_category")
        for line in data.get("lines") or []:
            reasons.update(label_review_reasons(line.get("product_name")))
    return reasons


def add_reason(row, reason):
    if value(row, "review_status") == "ignored":
        return
    reasons = set(value(row, "review_reasons", []) or [])
    reasons.add(reason)
    if isinstance(row, dict):
        row["review_reasons"] = sorted(reasons)
        row["review_status"] = "pending"
    else:
        row.review_reasons = sorted(reasons)
        row.review_status = "pending"


def classify_excel_items(items, profile):
    from .import_service import classify_items

    classified = classify_items(items)
    entries = db.session.scalars(db.select(CatalogEntry)).all()
    orders = db.session.scalars(db.select(Order)).all()
    for item, row in zip(items, classified, strict=True):
        data = row_data(row) if profile == CORRECTION_PROFILE else item.data
        reference = reference_display(data, item.target_type)
        row.update(
            {
                "source_sheet": item.source_sheet,
                "source_reference": reference,
                "original_reference": reference,
                "original_payload": deepcopy(row["payload"]),
                "review_status": "not_required",
                "review_reasons": [],
                "duplicate_resolution": "",
                "approved_duplicate_ids": [],
            }
        )
        if item.target_type not in REVIEW_TARGET_TYPES:
            continue
        reasons = review_reasons_for_data(data, item.target_type, item.message)
        if row["action"] == "conflict":
            reasons.add("parser_flag")
        if reasons:
            row["review_reasons"] = sorted(reasons)
            row["review_status"] = "pending"
    for row in classified:
        if row["target_type"] not in REVIEW_TARGET_TYPES:
            continue
        candidates = duplicate_candidates(
            row,
            classified,
            include_target=True,
            entries=entries,
            orders=orders,
        )
        if candidates:
            add_reason(row, "possible_duplicate")
    return classified


def refresh_row_classification(row, preserve_create=False):
    from .import_service import classify_items

    payload = deepcopy(row.payload)
    data = deepcopy(payload.get("correction_patch") or row_data(row))
    if not preserve_create:
        item = ImportItem(
            row.target_type,
            row.source_key,
            row.row_number,
            data,
            row.message,
            source_sheet=row.source_sheet,
        )
        classified = classify_items([item])[0]
        for key in ("action", "target_id", "target_type", "source_key", "message"):
            setattr(row, key, classified[key])
        if data.get("correction_profile") == CORRECTION_PROFILE:
            row.payload = classified["payload"]
        else:
            row.payload = {**row.payload, "data": data}
    else:
        row.payload = {**row.payload, "data": data}
    current_data = row_data(row)
    row.source_reference = reference_display(current_data, row.target_type)
    reasons = review_reasons_for_data(current_data, row.target_type, row.message)
    if duplicate_candidates(row, row.batch.rows, include_target=True):
        reasons.add("possible_duplicate")
    manual_reasons = set(row.review_reasons or []) & MANUAL_REASONS
    row.review_reasons = sorted(reasons | manual_reasons)
    row.duplicate_resolution = ""
    row.approved_duplicate_ids = []
    if row.review_status != "ignored":
        row.review_status = "pending" if row.review_reasons else "not_required"


def assert_catalog_corrections_ready(batch):
    rows = list(batch.rows)
    seen_target_ids = {}
    for row in rows:
        target_id = row_data(row).get("correction_target_id") or ""
        if target_id and target_id in seen_target_ids:
            raise ReviewRequiredError(
                row.id,
                "UUID Lab dupliqué dans ce lot ; aucune correction ne peut être confirmée.",
            )
        if target_id:
            seen_target_ids[target_id] = row
    for row in rows:
        if row.review_status == "ignored":
            continue
        data = row_data(row)
        target_id = data.get("correction_target_id") or ""
        target = db.session.get(CatalogEntry, target_id) if target_id else None
        if (
            row.action != "update"
            or not target_id
            or row.target_id != target_id
            or target is None
            or not row.payload.get("correction_patch")
            or row.source_key != target.source_key
            or target.entry_type != data.get("entry_type")
        ):
            raise ReviewRequiredError(
                row.id,
                "La cible UUID de la correction a changé ou a été supprimée ; "
                "nouvelle prévisualisation requise.",
            )


def assert_batch_ready(batch):
    if batch.profile == "agent":
        return
    pending = [row for row in batch.rows if row.review_status == "pending"]
    if pending:
        raise ReviewRequiredError(
            pending[0].id,
            "Des lignes sont en attente de vérification manuelle avant l’import.",
        )
    rows = list(batch.rows)
    if batch.profile == CORRECTION_PROFILE:
        assert_catalog_corrections_ready(batch)
    entries = db.session.scalars(db.select(CatalogEntry)).all()
    orders = db.session.scalars(db.select(Order)).all()
    for row in rows:
        if row.review_status == "ignored" or row.action not in {"create", "update"}:
            continue
        if row.target_type not in REVIEW_TARGET_TYPES:
            continue
        if (
            not row.original_payload
            and row.review_status == "not_required"
            and batch.profile != CORRECTION_PROFILE
        ):
            continue
        if row.duplicate_resolution == "distinct" and row.action != "create":
            raise DuplicateDetectedError(
                row.id,
                "La résolution distincte exige une création ; vérifiez à nouveau la ligne.",
            )
        if row.duplicate_resolution == "linked":
            model = CatalogEntry if row.target_type == "catalog_entry" else Order
            if (
                row.action != "update"
                or not row.target_id
                or db.session.get(model, row.target_id) is None
            ):
                raise DuplicateDetectedError(
                    row.id,
                    "La liaison à une fiche existante doit être vérifiée à nouveau.",
                )
        candidates = duplicate_candidates(
            row,
            rows,
            include_target=False,
            entries=entries,
            orders=orders,
        )
        if not candidates:
            continue
        approved = set(row.approved_duplicate_ids or [])
        unresolved = [candidate for candidate in candidates if candidate["key"] not in approved]
        if row.duplicate_resolution not in {"distinct", "linked"} or unresolved:
            raise DuplicateDetectedError(
                row.id,
                "Un doublon possible est apparu après la prévisualisation ; "
                "vérifiez la ligne avant de confirmer.",
            )


def append_alias(data, raw_value):
    alias = clean_text(raw_value)
    if not alias:
        return
    aliases = [
        line.strip() for line in multiline_text(data.get("aliases")).splitlines() if line.strip()
    ]
    if normalize_key(alias) not in {normalize_key(item) for item in aliases}:
        aliases.append(alias)
    data["aliases"] = "\n".join(aliases)


def catalog_data_from_form(row, form):
    data = deepcopy(row_data(row))
    old_name = data.get("name", "")
    for field, cleaner in COMMON_CATALOG_FIELDS.items():
        if field in form:
            data[field] = cleaner(form.get(field))
    attributes = deepcopy(data.get("attributes") or {})
    for field in ATTRIBUTE_FIELDS.get(data.get("entry_type"), []):
        name = field["name"]
        if name not in form:
            continue
        raw_value = form.get(name)
        if field.get("kind") == "date":
            parsed = parse_date_value(raw_value)
            if raw_value and not parsed:
                raise ValueError(f"Date invalide pour {field['label']}.")
            attributes[name] = parsed.isoformat() if parsed else ""
        else:
            cleaned = clean_text(raw_value)
            if field.get("kind") == "select" and cleaned not in field.get("options", []):
                raise ValueError(f"Valeur invalide pour {field['label']}.")
            attributes[name] = cleaned
    data["attributes"] = attributes
    data = validate_catalog_data(data)
    if old_name and normalize_key(old_name) != normalize_key(data.get("name")):
        append_alias(data, old_name)
    return data


def parse_order_lines(raw_value, existing_lines, source_row, preserve_prices=False):
    lines = []
    for index, raw_line in enumerate(multiline_text(raw_value).splitlines()):
        parts = [clean_text(part) for part in raw_line.split("|")]
        name = parts[0] if parts else ""
        if not name:
            continue
        existing = deepcopy(existing_lines[index]) if index < len(existing_lines) else {}
        reference = parts[1] if len(parts) > 1 else clean_text(existing.get("supplier_ref"))
        same_identity = normalize_key(name) == normalize_key(
            existing.get("product_name")
        ) and normalize_key(reference) == normalize_key(existing.get("supplier_ref"))
        keep_metadata = preserve_prices and same_identity
        lines.append(
            {
                "product_name": name,
                "quantity": parts[2] if len(parts) > 2 else clean_text(existing.get("quantity")),
                "supplier_ref": reference,
                "catalog_url": clean_text(existing.get("catalog_url")) if keep_metadata else "",
                "unit_price": existing.get("unit_price") if keep_metadata else None,
                "total_price": existing.get("total_price") if keep_metadata else None,
                "source_row": existing.get("source_row") or source_row,
                "notes": clean_text(existing.get("notes")) if keep_metadata else "",
                "catalog_source_key": clean_text(existing.get("catalog_source_key"))
                if keep_metadata
                else "",
            }
        )
    if not lines:
        raise ValueError("Au moins une ligne de produit est obligatoire.")
    return lines


def order_lines_text(row):
    return "\n".join(
        " | ".join(
            (
                clean_text(line.get("product_name")),
                clean_text(line.get("supplier_ref")),
                clean_text(line.get("quantity")),
            )
        )
        for line in row_data(row).get("lines") or []
    )


def review_snapshot(row):
    return {
        "name": display_name(row),
        "reference": reference_display(row_data(row), value(row, "target_type")),
        "action": value(row, "action", ""),
        "target_id": value(row, "target_id"),
        "source_key": value(row, "source_key", ""),
        "review_status": value(row, "review_status", ""),
        "data": deepcopy(row_data(row)),
    }


def update_row_from_form(row, form, actor_id):
    if row.review_status == "ignored":
        raise ValueError("Une ligne ignorée ne peut pas être validée ou modifiée.")
    before = review_snapshot(row)
    preserve_create = "manual_split" in (row.review_reasons or [])
    if row.target_type == "catalog_entry":
        data = catalog_data_from_form(row, form)
    elif row.target_type == "order" and "order_lines" in form:
        data = deepcopy(row_data(row))
        if "expense_category" in form:
            data["expense_category"] = parse_expense_category(form.get("expense_category"))
            data["expense_category_error"] = False
        data["lines"] = parse_order_lines(
            form.get("order_lines"),
            data.get("lines") or [],
            row.row_number,
            preserve_prices=True,
        )
    else:
        raise ValueError("Ce type de ligne ne peut pas être modifié dans l’écran de revue.")
    row.payload = {**row.payload, "data": data}
    if row.batch.profile == CORRECTION_PROFILE:
        row.payload["correction_patch"] = deepcopy(data)
    refresh_row_classification(row, preserve_create=preserve_create)
    add_reason(row, "manual_edit")
    mark_reviewed(row, "pending", actor_id, form.get("review_note"))
    return before, review_snapshot(row)


def ensure_create_source_key(row):
    model = CatalogEntry if row.target_type == "catalog_entry" else Order
    existing = db.session.scalar(db.select(model).where(model.source_key == row.source_key))
    batch_collision = any(
        not same_row(row, other)
        and other.review_status != "ignored"
        and other.source_key == row.source_key
        for other in row.batch.rows
    )
    if existing or batch_collision:
        previous = row.source_key
        row.source_key = hashed_key("manual_distinct", row.batch_id, row.id, previous)
        return previous, row.source_key
    return None


def ensure_review_data_valid(row):
    data = deepcopy(row_data(row))
    if row.target_type == "catalog_entry":
        validate_catalog_data(data)
    elif row.target_type == "order":
        parse_expense_category(data.get("expense_category"))
        if not data.get("lines"):
            raise ValueError("Corrigez le conflit ou ignorez la ligne avant de la valider.")


def validate_row(row, form, actor_id):
    if row.review_status == "ignored":
        raise ValueError("Une ligne ignorée ne peut pas être validée ou modifiée.")
    before = review_snapshot(row)
    preserve_create = "manual_split" in (row.review_reasons or [])
    refresh_row_classification(row, preserve_create=preserve_create)
    candidates = duplicate_candidates(row, row.batch.rows, include_target=True)
    if row.batch.profile == CORRECTION_PROFILE:
        target_id = row_data(row).get("correction_target_id") or ""
        if candidates:
            raise ReviewRequiredError(
                row.id,
                "Un doublon possible bloque cette correction par UUID ; corrigez la fiche "
                "concurrente ou ignorez cette ligne, sans création ni changement de cible.",
            )
        if row.action != "update" or not target_id or row.target_id != target_id:
            raise ReviewRequiredError(
                row.id,
                "Cette correction doit conserver sa cible UUID existante.",
            )
    resolution = clean_text(form.get("resolution"))
    source_key_change = None
    if candidates:
        ensure_review_data_valid(row)
        if resolution == "distinct" and form.get("confirm_distinct") == "on":
            row.action = "create"
            row.target_id = None
            row.duplicate_resolution = "distinct"
            row.approved_duplicate_ids = [candidate["key"] for candidate in candidates]
            source_key_change = ensure_create_source_key(row)
        elif resolution == "link":
            target_id = clean_text(form.get("target_id"))
            model = CatalogEntry if row.target_type == "catalog_entry" else Order
            selected = next(
                (
                    candidate
                    for candidate in candidates
                    if candidate["origin"] == "database" and candidate["id"] == target_id
                ),
                None,
            )
            current_target = (
                row.action == "update"
                and row.target_id == target_id
                and db.session.get(model, target_id) is not None
            )
            has_batch_candidates = any(candidate["origin"] == "batch" for candidate in candidates)
            if has_batch_candidates or (selected is None and not current_target):
                raise ValueError("Sélectionnez la fiche existante proposée pour la liaison.")
            row.action = "update"
            row.target_id = target_id
            row.duplicate_resolution = "linked"
            row.approved_duplicate_ids = [
                candidate["key"]
                for candidate in candidates
                if candidate["origin"] == "database" and candidate["id"] != target_id
            ]
        else:
            raise ReviewRequiredError(
                row.id,
                "Choisissez une liaison à la fiche existante ou confirmez "
                "explicitement une fiche distincte.",
            )
    else:
        if row.action not in {"create", "update"}:
            raise ValueError("Corrigez le conflit ou ignorez la ligne avant de la valider.")
        ensure_review_data_valid(row)
        row.duplicate_resolution = ""
        row.approved_duplicate_ids = []
    mark_reviewed(row, "approved", actor_id, form.get("review_note"))
    details = {
        "before": before,
        "after": review_snapshot(row),
        "resolution": row.duplicate_resolution,
        "target_id": row.target_id,
        "candidate_ids": [candidate["key"] for candidate in candidates],
        "approved_duplicate_ids": row.approved_duplicate_ids,
        "reasons": row.review_reasons,
    }
    if source_key_change:
        details["source_key_before"], details["source_key_after"] = source_key_change
    return details


def ignore_row(row, actor_id, note=""):
    before = review_snapshot(row)
    row.duplicate_resolution = ""
    row.approved_duplicate_ids = []
    mark_reviewed(row, "ignored", actor_id, note)
    return {"before": before, "after": review_snapshot(row)}


def flag_row(row, actor_id, note=""):
    if row.review_status == "ignored":
        return review_snapshot(row)
    add_reason(row, "manual_flag")
    mark_reviewed(row, "pending", actor_id, note)
    return review_snapshot(row)


def split_specifications(raw_value):
    specifications = []
    for raw_line in multiline_text(raw_value).splitlines():
        parts = [clean_text(part) for part in raw_line.split("|")]
        if parts and parts[0]:
            specifications.append(parts)
    if len(specifications) < 2:
        raise ValueError(
            "Saisissez au moins deux produits, un par ligne, pour effectuer une scission."
        )
    return specifications


def manual_source_key(row, data, index):
    if row.batch.profile == "products_cg":
        base = hashed_key(
            "products_cg",
            data.get("name"),
            data.get("supplier"),
            data.get("supplier_ref"),
        )
    else:
        base = hashed_key(
            "manual_split",
            row.source_key,
            str(index),
            normalize_key(data.get("name")),
            normalize_key(data.get("supplier_ref")),
        )
    if any(not same_row(row, other) and other.source_key == base for other in row.batch.rows):
        return hashed_key("manual_split", base, str(index))
    return base


def split_row(row, form, actor_id):
    if row.batch.profile == CORRECTION_PROFILE:
        raise ValueError("La scission est désactivée pour les corrections par UUID.")
    if row.review_status == "ignored":
        raise ValueError("Une ligne ignorée ne peut pas être validée ou modifiée.")
    if row.action != "create":
        raise ValueError(
            "La scission est réservée aux nouvelles lignes ; ne modifiez pas une fiche existante."
        )
    specifications = split_specifications(form.get("split_items"))
    before = review_snapshot(row)
    note = multiline_text(form.get("review_note"))
    if row.target_type == "order":
        data = deepcopy(row_data(row))
        if "expense_category" in form:
            data["expense_category"] = parse_expense_category(form.get("expense_category"))
            data["expense_category_error"] = False
        data["lines"] = parse_order_lines(
            form.get("split_items"),
            data.get("lines") or [],
            row.row_number,
            preserve_prices=False,
        )
        data["declared_total"] = ""
        row.payload = {**row.payload, "data": data}
        refresh_row_classification(row, preserve_create=True)
        add_reason(row, "manual_split")
        mark_reviewed(row, "pending", actor_id, note)
        return [row], {"before": before, "after": review_snapshot(row), "new_row_ids": [row.id]}
    if row.target_type != "catalog_entry":
        raise ValueError("La scission concerne les fiches catalogue et les lignes de commande.")
    original_data = deepcopy(row_data(row))
    original_payload = deepcopy(row.original_payload or row.payload)
    original_reference = row.original_reference or row.source_reference
    mark_reviewed(row, "ignored", actor_id, note)
    row.duplicate_resolution = ""
    row.approved_duplicate_ids = []
    new_rows = []
    for index, parts in enumerate(specifications, 1):
        data = deepcopy(original_data)
        data["name"] = parts[0]
        data["supplier_ref"] = parts[1] if len(parts) > 1 else ""
        attributes = deepcopy(data.get("attributes") or {})
        if len(parts) > 2:
            attributes["packaging"] = parts[2]
        data["attributes"] = attributes
        data = validate_catalog_data(data)
        new_row = ImportRow(
            batch=row.batch,
            row_number=row.row_number,
            action="create",
            target_type=row.target_type,
            target_id=None,
            source_key="",
            payload={"data": data},
            message="Scission manuelle ; validation requise.",
            review_status="pending",
            review_reasons=["manual_split"],
            source_sheet=row.source_sheet,
            source_reference=reference_display(data, row.target_type),
            original_reference=original_reference,
            original_payload=deepcopy(original_payload),
            review_note=note,
        )
        db.session.add(new_row)
        new_row.source_key = manual_source_key(row, data, index)
        new_rows.append(new_row)
    db.session.flush()
    for new_row in new_rows:
        reasons = review_reasons_for_data(row_data(new_row), new_row.target_type)
        if duplicate_candidates(new_row, row.batch.rows, include_target=True):
            reasons.add("possible_duplicate")
        new_row.review_reasons = sorted(reasons | {"manual_split"})
        new_row.review_status = "pending"
    return new_rows, {
        "before": before,
        "original_after": review_snapshot(row),
        "after": [review_snapshot(new_row) for new_row in new_rows],
        "new_row_ids": [new_row.id for new_row in new_rows],
    }


def mark_reviewed(row, status, actor_id, note=""):
    if status not in {"not_required", "pending", "approved", "ignored"}:
        raise ValueError("Statut de revue invalide.")
    row.review_status = status
    row.reviewed_by_id = actor_id
    row.reviewed_at = utcnow()
    row.review_note = multiline_text(note)
