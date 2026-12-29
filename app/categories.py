from .extensions import db
from .models import CatalogEntry
from .utils import clean_text, normalize_key


def category_suggestions():
    values = db.session.scalars(
        db.select(CatalogEntry.category).where(CatalogEntry.category != "").distinct()
    ).all()
    labels = {clean_text(value) for value in values if clean_text(value)}
    return sorted(labels, key=lambda value: (normalize_key(value), value.casefold(), value))


def category_variant(value, suggestions):
    label = clean_text(value)
    key = normalize_key(label)
    if not key:
        return ""
    for suggestion in suggestions:
        if suggestion != label and normalize_key(suggestion) == key:
            return suggestion
    return ""


def category_inventory():
    rows = db.session.execute(
        db.select(
            CatalogEntry.category,
            CatalogEntry.entry_type,
            db.func.count(CatalogEntry.id),
        )
        .where(CatalogEntry.category != "")
        .group_by(CatalogEntry.category, CatalogEntry.entry_type)
    ).all()
    uncategorized = db.session.scalar(
        db.select(db.func.count(CatalogEntry.id)).where(CatalogEntry.category == "")
    )
    groups = {}
    for raw_label, entry_type, count in rows:
        label = clean_text(raw_label)
        if not label:
            uncategorized += count
            continue
        key = normalize_key(label) or label.casefold()
        group = groups.setdefault(
            key,
            {"key": key, "variants": {}, "types": {}, "total": 0},
        )
        variant = group["variants"].setdefault(label, {"label": label, "count": 0})
        variant["count"] += count
        group["types"][entry_type] = group["types"].get(entry_type, 0) + count
        group["total"] += count

    inventory = []
    for group in groups.values():
        variants = sorted(
            group["variants"].values(),
            key=lambda variant: (variant["label"].casefold(), variant["label"]),
        )
        group["variants"] = variants
        group["label"] = sorted(
            variants,
            key=lambda variant: (-variant["count"], variant["label"].casefold()),
        )[0]["label"]
        group["types"] = dict(sorted(group["types"].items()))
        inventory.append(group)
    inventory.sort(key=lambda group: (normalize_key(group["label"]), group["label"].casefold()))
    return inventory, uncategorized
