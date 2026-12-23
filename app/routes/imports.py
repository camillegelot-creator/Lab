import os
import uuid

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from werkzeug.utils import secure_filename

from ..extensions import db
from ..import_service import apply_batch, classify_items
from ..importers import parse_import
from ..models import ImportBatch, ImportRow
from ..schemas import IMPORT_PROFILES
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
            classified = classify_items(items)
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
