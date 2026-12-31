from copy import deepcopy

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_

from ..categories import category_suggestions, category_variant
from ..extensions import db
from ..i18n import localized_attribute_fields
from ..models import CatalogEntry, CatalogTag, PhysicalUnit, Protocol, StorageLocation
from ..schemas import ATTRIBUTE_FIELDS, ENTRY_TYPES, validate_catalog_data
from ..search import apply_catalog_filters
from ..security import admin_required, editor_required, viewer_required
from ..tags import (
    ensure_unique_tag,
    own_tag_suggestions,
    validate_tag_color,
    validate_tag_text,
)
from ..utils import clean_text, multiline_text, normalize_key, parse_date_value, record_audit

bp = Blueprint("catalog", __name__, url_prefix="/catalog")


def entry_or_404(entry_id):
    return db.get_or_404(CatalogEntry, entry_id)


def parse_entry_form(form, entry_type=None):
    entry_type = entry_type or clean_text(form.get("entry_type"))
    attributes = {}
    for field in ATTRIBUTE_FIELDS.get(entry_type, []):
        value = form.get(field["name"], "")
        if field.get("kind") == "date":
            raw_value = value
            value = parse_date_value(value)
            if raw_value and not value:
                raise ValueError(f"Date invalide pour {field['label']}.")
            value = value.isoformat() if value else ""
        else:
            value = clean_text(value) if field.get("kind") != "textarea" else multiline_text(value)
        if field.get("kind") == "select" and value not in field.get("options", []):
            raise ValueError(f"Valeur invalide pour {field['label']}.")
        attributes[field["name"]] = value
    data = {
        "entry_type": entry_type,
        "name": clean_text(form.get("name")),
        "aliases": multiline_text(form.get("aliases")),
        "category": clean_text(form.get("category")),
        "supplier": clean_text(form.get("supplier")),
        "supplier_ref": clean_text(form.get("supplier_ref")),
        "manufacturer": clean_text(form.get("manufacturer")),
        "manufacturer_ref": clean_text(form.get("manufacturer_ref")),
        "catalog_url": clean_text(form.get("catalog_url")),
        "benchling_url": clean_text(form.get("benchling_url")),
        "legacy_location": clean_text(form.get("legacy_location")),
        "notes": multiline_text(form.get("notes")),
        "attributes": attributes,
    }
    return validate_catalog_data(data)


def apply_data(entry, data):
    for key, value in data.items():
        setattr(entry, key, value)


def selected_protocols(form):
    ids = request.form.getlist("protocol_ids")
    if not ids:
        return []
    return db.session.scalars(db.select(Protocol).where(Protocol.id.in_(ids))).all()


def flash_category_variant(variant):
    if variant:
        flash(f"Variante de catégorie détectée : {variant}.", "warning")


@bp.get("")
@viewer_required
def list_entries():
    query = clean_text(request.args.get("q", ""))
    entry_type = clean_text(request.args.get("type", ""))
    tag_filter = request.args.get("tag", "").strip()
    mine_only = request.args.get("mine") == "1"
    page = max(request.args.get("page", 1, type=int), 1)
    statement = apply_catalog_filters(
        db.select(CatalogEntry),
        query=query,
        entry_type=entry_type,
        tag_filter=tag_filter,
        mine_only=mine_only,
        user_id=current_user.id,
    )
    pagination = db.paginate(
        statement.order_by(CatalogEntry.name), page=page, per_page=50, error_out=False
    )
    return render_template(
        "catalog/list.html",
        pagination=pagination,
        query=query,
        entry_type=entry_type,
        tag_filter=tag_filter,
        mine_only=mine_only,
    )


@bp.route("/new", methods=["GET", "POST"])
@editor_required
def create_entry():
    if request.method == "POST":
        try:
            data = parse_entry_form(request.form)
            variant = category_variant(data["category"], category_suggestions())
            entry = CatalogEntry(created_by_id=current_user.id, **data)
            entry.protocols = selected_protocols(request.form)
            db.session.add(entry)
            db.session.flush()
            record_audit("catalog.create", "catalog_entry", entry.id, {"name": entry.name})
            db.session.commit()
            flash("Fiche créée.", "success")
            flash_category_variant(variant)
            return redirect(url_for("catalog.detail_entry", entry_id=entry.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
    return render_template(
        "catalog/form.html",
        entry=None,
        attribute_fields=localized_attribute_fields(),
        category_suggestions=category_suggestions(),
        protocols=db.session.scalars(db.select(Protocol).order_by(Protocol.title)).all(),
    )


@bp.get("/<entry_id>")
@viewer_required
def detail_entry(entry_id):
    entry = entry_or_404(entry_id)
    return render_template(
        "catalog/detail.html",
        entry=entry,
        attribute_fields=localized_attribute_fields(),
        own_tag_suggestions=own_tag_suggestions(current_user.id),
        medium_entry=medium_entry_for(entry),
    )


def medium_entry_for(entry):
    if entry.entry_type != "cell_line":
        return None
    attributes = entry.attributes or {}
    medium_ref = normalize_key(attributes.get("culture_medium_ref", ""))
    medium_name = normalize_key(attributes.get("culture_medium", ""))
    if not medium_ref and not medium_name:
        return None
    candidates = list(
        db.session.scalars(
            db.select(CatalogEntry).where(CatalogEntry.entry_type == "product")
        )
    )
    if medium_ref:
        for candidate in candidates:
            if normalize_key(candidate.supplier_ref) == medium_ref:
                return candidate
    if medium_name:
        for candidate in candidates:
            if normalize_key(candidate.name) == medium_name:
                return candidate
    return None


@bp.route("/<entry_id>/edit", methods=["GET", "POST"])
@editor_required
def edit_entry(entry_id):
    entry = entry_or_404(entry_id)
    if request.method == "POST":
        try:
            previous_type = entry.entry_type
            previous_attributes = deepcopy(entry.attributes)
            previous_category_key = normalize_key(entry.category)
            requested_type = clean_text(request.form.get("entry_type")) or previous_type
            if requested_type not in ENTRY_TYPES:
                raise ValueError("Type de fiche inconnu.")
            type_changed = requested_type != previous_type
            if type_changed and current_user.role != "admin":
                raise ValueError("Seul un administrateur peut changer le type de fiche.")
            if type_changed and request.form.get("confirm_type_change") != "1":
                raise ValueError("Confirmez le changement de type avant d’enregistrer.")
            before = {
                "name": entry.name,
                "supplier": entry.supplier,
                "supplier_ref": entry.supplier_ref,
                "legacy_location": entry.legacy_location,
                "entry_type": previous_type,
            }
            data = parse_entry_form(request.form, requested_type)
            variant = ""
            if normalize_key(data["category"]) != previous_category_key:
                variant = category_variant(data["category"], category_suggestions())
            apply_data(entry, data)
            entry.protocols = selected_protocols(request.form)
            details = {"before": before, "after": {key: data.get(key) for key in before}}
            if type_changed:
                details["previous_attributes"] = previous_attributes
            record_audit(
                "catalog.type_change" if type_changed else "catalog.update",
                "catalog_entry",
                entry.id,
                details,
            )
            db.session.commit()
            flash(
                (
                    "Fiche mise à jour et type modifié. Vérifiez les attributs de la fiche."
                    if type_changed
                    else "Fiche mise à jour."
                ),
                "success",
            )
            flash_category_variant(variant)
            return redirect(url_for("catalog.detail_entry", entry_id=entry.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
    return render_template(
        "catalog/form.html",
        entry=entry,
        attribute_fields=localized_attribute_fields(),
        category_suggestions=category_suggestions(),
        own_tag_suggestions=own_tag_suggestions(current_user.id),
        protocols=db.session.scalars(db.select(Protocol).order_by(Protocol.title)).all(),
    )


def tag_redirect(entry_id):
    edit_url = url_for("catalog.edit_entry", entry_id=entry_id)
    if request.form.get("next") == edit_url:
        return redirect(edit_url)
    return redirect(url_for("catalog.detail_entry", entry_id=entry_id))


def owned_tag_or_404(tag_id):
    tag = db.get_or_404(CatalogTag, tag_id)
    if tag.author_id != current_user.id:
        abort(403)
    return tag


@bp.post("/<entry_id>/tags")
@viewer_required
def create_tag(entry_id):
    entry = entry_or_404(entry_id)
    try:
        text = validate_tag_text(request.form.get("text"))
        color = validate_tag_color(request.form.get("color"), current_user)
        ensure_unique_tag(entry.id, current_user.id, text)
        tag = CatalogTag(
            catalog_entry_id=entry.id,
            author_id=current_user.id,
            text=text,
            color=color,
        )
        db.session.add(tag)
        db.session.flush()
        record_audit(
            "catalog_tag.create",
            "catalog_entry",
            entry.id,
            {"tag_id": tag.id, "text": tag.text, "color": tag.color},
        )
        db.session.commit()
        flash("Tag ajouté.", "success")
    except ValueError as error:
        db.session.rollback()
        flash(str(error), "error")
    return tag_redirect(entry_id)


@bp.post("/tags/<tag_id>/edit")
@viewer_required
def edit_tag(tag_id):
    tag = owned_tag_or_404(tag_id)
    entry_id = tag.catalog_entry_id
    try:
        text = validate_tag_text(request.form.get("text"))
        color = validate_tag_color(request.form.get("color"), current_user)
        ensure_unique_tag(entry_id, current_user.id, text, exclude_id=tag.id)
        before = {"text": tag.text, "color": tag.color}
        tag.text = text
        tag.color = color
        record_audit(
            "catalog_tag.update",
            "catalog_entry",
            entry_id,
            {"tag_id": tag.id, "before": before, "after": {"text": text, "color": color}},
        )
        db.session.commit()
        flash("Tag mis à jour.", "success")
    except ValueError as error:
        db.session.rollback()
        flash(str(error), "error")
    return tag_redirect(entry_id)


@bp.post("/tags/<tag_id>/delete")
@viewer_required
def delete_tag(tag_id):
    tag = owned_tag_or_404(tag_id)
    entry_id = tag.catalog_entry_id
    record_audit(
        "catalog_tag.delete",
        "catalog_entry",
        entry_id,
        {"tag_id": tag.id, "text": tag.text, "color": tag.color},
    )
    db.session.delete(tag)
    db.session.commit()
    flash("Tag supprimé.", "success")
    return tag_redirect(entry_id)


@bp.route("/<entry_id>/units/new", methods=["GET", "POST"])
@editor_required
def create_unit(entry_id):
    entry = entry_or_404(entry_id)
    if request.method == "POST":
        try:
            unit = PhysicalUnit(catalog_entry_id=entry.id)
            apply_unit_form(unit, request.form)
            db.session.add(unit)
            db.session.flush()
            record_audit("unit.create", "physical_unit", unit.id, {"entry": entry.name})
            db.session.commit()
            flash("Unité physique ajoutée.", "success")
            return redirect(url_for("catalog.detail_entry", entry_id=entry.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
    return render_template(
        "catalog/unit_form.html",
        entry=entry,
        unit=None,
        locations=location_choices(),
        entries=[entry],
    )


@bp.route("/units/<unit_id>/edit", methods=["GET", "POST"])
@editor_required
def edit_unit(unit_id):
    unit = db.get_or_404(PhysicalUnit, unit_id)
    if request.method == "POST":
        try:
            apply_unit_form(unit, request.form, allow_zero=True)
            record_audit("unit.update", "physical_unit", unit.id)
            db.session.commit()
            flash("Unité mise à jour.", "success")
            if unit.catalog_entry_id:
                return redirect(url_for("catalog.detail_entry", entry_id=unit.catalog_entry_id))
            return redirect(url_for("catalog.list_units"))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
    return render_template(
        "catalog/unit_form.html",
        entry=unit.catalog_entry,
        unit=unit,
        locations=location_choices(),
        entries=db.session.scalars(db.select(CatalogEntry).order_by(CatalogEntry.name)).all(),
    )


@bp.post("/units/<unit_id>/delete")
@editor_required
def delete_unit(unit_id):
    unit = db.get_or_404(PhysicalUnit, unit_id)
    entry_id = unit.catalog_entry_id
    record_audit(
        "unit.delete",
        "physical_unit",
        unit.id,
        {
            "entry_id": entry_id,
            "entry": unit.catalog_entry.name if unit.catalog_entry else "",
            "label": unit.label or unit.legacy_name,
            "quantity": unit.quantity,
            "unit": unit.unit,
        },
    )
    db.session.delete(unit)
    db.session.commit()
    if entry_id:
        flash("Unité physique supprimée. La fiche catalogue a été conservée.", "success")
        return redirect(url_for("catalog.detail_entry", entry_id=entry_id))
    flash("Unité physique supprimée.", "success")
    return redirect(url_for("catalog.list_units"))


def apply_unit_form(unit, form, allow_zero=False):
    minimum = 0 if allow_zero else 1
    quantity = form.get("quantity", 1, type=int)
    if quantity is None or quantity < minimum:
        message = (
            "La quantité doit être un entier positif ou nul."
            if allow_zero
            else "La quantité doit être un entier positif."
        )
        raise ValueError(message)
    expiry = parse_date_value(form.get("expiry_date"))
    if form.get("expiry_date") and not expiry:
        raise ValueError("Date de péremption invalide.")
    status = clean_text(form.get("status")) or "active"
    if status not in {"active", "needs_review", "consumed", "archived"}:
        raise ValueError("Statut d’unité invalide.")
    entry_id = clean_text(form.get("catalog_entry_id"))
    location_id = clean_text(form.get("storage_location_id"))
    if entry_id and not db.session.get(CatalogEntry, entry_id):
        raise ValueError("Fiche catalogue invalide.")
    if location_id and not db.session.get(StorageLocation, location_id):
        raise ValueError("Emplacement invalide.")
    unit.catalog_entry_id = entry_id or None
    unit.storage_location_id = location_id or None
    unit.legacy_name = clean_text(form.get("legacy_name"))
    unit.label = clean_text(form.get("label"))
    unit.position = clean_text(form.get("position"))
    unit.lot = clean_text(form.get("lot"))
    unit.quantity = quantity
    unit.unit = clean_text(form.get("unit")) or "tube"
    unit.expiry_date = expiry
    unit.status = status
    unit.legacy_location = clean_text(form.get("legacy_location"))
    unit.notes = multiline_text(form.get("notes"))


def location_choices():
    return db.session.scalars(db.select(StorageLocation).order_by(StorageLocation.name)).all()


@bp.get("/units")
@viewer_required
def list_units():
    query = clean_text(request.args.get("q", ""))
    statement = db.select(PhysicalUnit)
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            or_(
                PhysicalUnit.label.ilike(pattern),
                PhysicalUnit.legacy_name.ilike(pattern),
                PhysicalUnit.lot.ilike(pattern),
                PhysicalUnit.legacy_location.ilike(pattern),
            )
        )
    units = db.session.scalars(statement.order_by(PhysicalUnit.updated_at.desc()).limit(200)).all()
    return render_template("catalog/units.html", units=units, query=query)


@bp.get("/locations")
@viewer_required
def list_locations():
    locations = location_choices()
    return render_template("catalog/locations.html", locations=locations)


@bp.route("/locations/new", methods=["GET", "POST"])
@editor_required
def create_location():
    if request.method == "POST":
        name = clean_text(request.form.get("name"))
        location_type = clean_text(request.form.get("location_type")) or "other"
        if not name:
            flash("Le nom de l’emplacement est obligatoire.", "error")
        elif location_type not in {
            "room",
            "freezer",
            "rack",
            "box",
            "position",
            "nitrogen",
            "other",
        }:
            flash("Type d’emplacement invalide.", "error")
        else:
            parent_id = clean_text(request.form.get("parent_id"))
            parent = db.session.get(StorageLocation, parent_id) if parent_id else None
            if parent_id and not parent:
                flash("Emplacement parent invalide.", "error")
            else:
                location = StorageLocation(
                    name=name,
                    location_type=location_type,
                    parent=parent,
                    temperature=clean_text(request.form.get("temperature")),
                    format=clean_text(request.form.get("format")),
                    notes=multiline_text(request.form.get("notes")),
                )
                db.session.add(location)
                db.session.flush()
                record_audit("location.create", "storage_location", location.id, {"name": name})
                db.session.commit()
                flash("Emplacement créé.", "success")
                return redirect(url_for("catalog.list_locations"))
    return render_template("catalog/location_form.html", locations=location_choices())


@bp.post("/<entry_id>/delete")
@admin_required
def delete_entry(entry_id):
    entry = entry_or_404(entry_id)
    if entry.order_lines:
        flash(
            "Impossible de supprimer une fiche reliée à des commandes ; archivez-la plutôt.",
            "error",
        )
        return redirect(url_for("catalog.detail_entry", entry_id=entry.id))
    record_audit("catalog.delete", "catalog_entry", entry.id, {"name": entry.name})
    db.session.delete(entry)
    db.session.commit()
    flash("Fiche supprimée.", "success")
    return redirect(url_for("catalog.list_entries"))
