import os
import uuid

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from werkzeug.utils import secure_filename

from ..extensions import db
from ..i18n import localized_attribute_fields
from ..import_review import (
    REVIEW_TARGET_TYPES,
    ReviewRequiredError,
    catalog_entry_data,
    classify_excel_items,
    duplicate_candidates,
    flag_row,
    ignore_row,
    order_data,
    order_lines_text,
    reference_display,
    row_data,
    split_row,
    update_row_from_form,
    validate_row,
)
from ..import_service import apply_batch
from ..importers import parse_import
from ..models import CatalogEntry, ImportBatch, ImportRow, Order
from ..schemas import CORRECTION_PROFILE, IMPORT_PROFILES
from ..security import admin_required, editor_required
from ..utils import clean_text, record_audit

bp = Blueprint("imports", __name__, url_prefix="/imports")


def batch_or_404(batch_id):
    return db.get_or_404(ImportBatch, batch_id)


def can_view_batch(batch):
    profile = IMPORT_PROFILES[batch.profile]
    if profile["sensitive"]:
        return current_user.role == "admin"
    return current_user.role == "admin" or batch.created_by_id == current_user.id


@bp.get("")
@editor_required
def list_imports():
    batches = db.session.scalars(
        db.select(ImportBatch).order_by(ImportBatch.created_at.desc()).limit(100)
    ).all()
    batches = [batch for batch in batches if can_view_batch(batch)]
    return render_template("imports/list.html", batches=batches)


@bp.route("/new", methods=["GET", "POST"])
@editor_required
def create_import():
    if request.method == "POST":
        profile = clean_text(request.form.get("profile"))
        if profile not in IMPORT_PROFILES:
            flash("Profil d’import inconnu.", "error")
            return render_template("imports/new.html"), 400
        if IMPORT_PROFILES[profile].get("api_only"):
            flash("Ce profil est uniquement disponible via l’API agent.", "error")
            return render_template("imports/new.html"), 400
        if IMPORT_PROFILES[profile]["sensitive"] and current_user.role != "admin":
            abort(403)
        upload = request.files.get("file")
        if not upload or not upload.filename:
            flash("Sélectionnez un classeur Excel.", "error")
            return render_template("imports/new.html"), 400
        filename = secure_filename(upload.filename)
        if not filename.lower().endswith(".xlsx"):
            flash("Seul le format .xlsx est accepté.", "error")
            return render_template("imports/new.html"), 400
        destination = os.path.join(app_upload_folder(), f"{uuid.uuid4().hex}-{filename}")
        upload.save(destination)
        try:
            items, warnings = parse_import(profile, destination)
            classified = classify_excel_items(items, profile)
            batch = ImportBatch(
                filename=filename,
                profile=profile,
                file_path=destination,
                warnings=warnings,
                created_by_id=current_user.id,
            )
            db.session.add(batch)
            db.session.flush()
            for row in classified:
                db.session.add(ImportRow(batch=batch, **row))
            record_audit("import.preview", "import_batch", batch.id, {"profile": profile})
            db.session.commit()
            flash("Prévisualisation créée. Vérifiez-la avant de confirmer.", "success")
            return redirect(url_for("imports.detail_import", batch_id=batch.id))
        except ValueError as error:
            db.session.rollback()
            if os.path.exists(destination):
                os.remove(destination)
            flash(str(error), "error")
    return render_template("imports/new.html")


def app_upload_folder():
    from flask import current_app

    return current_app.config["UPLOAD_FOLDER"]


@bp.get("/<batch_id>")
@editor_required
def detail_import(batch_id):
    batch = batch_or_404(batch_id)
    if not can_view_batch(batch):
        abort(403)
    rows = db.session.scalars(
        db.select(ImportRow).where(ImportRow.batch_id == batch.id).order_by(ImportRow.id)
    ).all()
    return render_template("imports/detail.html", batch=batch, rows=rows)


def review_row_or_404(batch_id, row_id):
    batch = batch_or_404(batch_id)
    if not can_view_batch(batch):
        abort(403)
    if batch.profile == "agent":
        abort(404)
    row = db.get_or_404(ImportRow, row_id)
    if row.batch_id != batch.id or row.target_type not in REVIEW_TARGET_TYPES:
        abort(404)
    return batch, row


def review_candidates(row):
    candidates = duplicate_candidates(row, row.batch.rows, include_target=True)
    if (
        row.batch.profile != CORRECTION_PROFILE
        and row.action == "update"
        and row.target_id
        and not any(
            candidate["origin"] == "database" and candidate["id"] == row.target_id
            for candidate in candidates
        )
    ):
        model = CatalogEntry if row.target_type == "catalog_entry" else Order
        target = db.session.get(model, row.target_id)
        if target is not None:
            data = (
                catalog_entry_data(target)
                if row.target_type == "catalog_entry"
                else order_data(target)
            )
            candidates.insert(
                0,
                {
                    "key": f"database:{target.id}",
                    "id": target.id,
                    "name": target.name if row.target_type == "catalog_entry" else target.reference,
                    "reference": reference_display(data, row.target_type),
                    "origin": "database",
                    "target_id": target.id,
                },
            )
    return candidates


@bp.get("/<batch_id>/rows/<int:row_id>/review")
@admin_required
def review_row(batch_id, row_id):
    batch, row = review_row_or_404(batch_id, row_id)
    if batch.status != "pending":
        flash("Cet import a déjà été traité.", "error")
        return redirect(url_for("imports.detail_import", batch_id=batch.id))
    return render_template(
        "imports/review.html",
        batch=batch,
        row=row,
        data=row_data(row),
        candidates=review_candidates(row),
        order_lines=order_lines_text(row) if row.target_type == "order" else "",
        attribute_fields=localized_attribute_fields().get(row_data(row).get("entry_type"), []),
    )


@bp.post("/<batch_id>/rows/<int:row_id>/review/<action>")
@admin_required
def review_row_action(batch_id, row_id, action):
    if action not in {"validate", "edit", "split", "ignore", "flag"}:
        abort(404)
    batch, row = review_row_or_404(batch_id, row_id)
    if batch.status != "pending":
        flash("Cet import a déjà été traité.", "error")
        return redirect(url_for("imports.detail_import", batch_id=batch.id))
    if row.review_status == "ignored" and action != "ignore":
        flash("Une ligne ignorée ne peut pas être validée ou modifiée.", "error")
        return redirect(url_for("imports.review_row", batch_id=batch.id, row_id=row.id))
    try:
        if action == "validate":
            details = validate_row(row, request.form, current_user.id)
            message = "Ligne validée."
        elif action == "edit":
            before, after = update_row_from_form(row, request.form, current_user.id)
            details = {"before": before, "after": after}
            message = "Modifications enregistrées. Validez la ligne avant de confirmer l’import."
        elif action == "split":
            new_rows, details = split_row(row, request.form, current_user.id)
            message = "Scission enregistrée. Validez chaque nouvelle ligne avant de confirmer."
        elif action == "ignore":
            details = ignore_row(row, current_user.id, request.form.get("review_note"))
            message = "Ligne ignorée. Elle ne sera pas écrite lors de la confirmation."
        else:
            details = {"after": flag_row(row, current_user.id, request.form.get("review_note"))}
            message = "Ligne marquée à vérifier."
        record_audit(
            f"import.review.{action}",
            "import_row",
            row.id,
            {
                "batch_id": batch.id,
                "row_number": row.row_number,
                "source_sheet": row.source_sheet,
                "source_reference": row.source_reference,
                "original_reference": row.original_reference,
                "result": details,
            },
        )
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        flash(str(error), "error")
        return redirect(url_for("imports.review_row", batch_id=batch.id, row_id=row.id))
    flash(message, "success")
    if action == "split":
        return redirect(url_for("imports.review_row", batch_id=batch.id, row_id=new_rows[0].id))
    if action in {"validate", "ignore"}:
        next_row = db.session.scalar(
            db.select(ImportRow)
            .where(ImportRow.batch_id == batch.id, ImportRow.review_status == "pending")
            .order_by(ImportRow.id)
            .limit(1)
        )
        if next_row is not None:
            return redirect(url_for("imports.review_row", batch_id=batch.id, row_id=next_row.id))
    if action in {"edit", "flag"}:
        return redirect(url_for("imports.review_row", batch_id=batch.id, row_id=row.id))
    return redirect(url_for("imports.detail_import", batch_id=batch.id))


@bp.post("/<batch_id>/confirm")
@admin_required
def confirm_import(batch_id):
    batch = batch_or_404(batch_id)
    if batch.status != "pending":
        flash("Cet import a déjà été traité.", "error")
        return redirect(url_for("imports.detail_import", batch_id=batch.id))
    try:
        apply_batch(batch)
        record_audit(
            "import.confirm",
            "import_batch",
            batch.id,
            {"profile": batch.profile, "summary": batch.summary},
        )
        db.session.commit()
        flash("Import confirmé et appliqué.", "success")
    except ReviewRequiredError as error:
        db.session.rollback()
        flash(str(error), "error")
    except Exception as error:
        db.session.rollback()
        batch = db.session.get(ImportBatch, batch_id)
        batch.status = "failed"
        db.session.commit()
        flash(f"Import annulé sans écriture partielle : {error}", "error")
    return redirect(url_for("imports.detail_import", batch_id=batch.id))


@bp.post("/<batch_id>/reject")
@admin_required
def reject_import(batch_id):
    batch = batch_or_404(batch_id)
    if batch.status == "pending":
        batch.status = "rejected"
        record_audit("import.reject", "import_batch", batch.id)
        db.session.commit()
        flash("Import rejeté. Aucune donnée métier n’a été modifiée.", "success")
    return redirect(url_for("imports.detail_import", batch_id=batch.id))
