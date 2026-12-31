from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from ..models import CatalogEntry, Protocol
from ..security import editor_required, viewer_required
from ..utils import clean_text, multiline_text, record_audit

bp = Blueprint("protocols", __name__, url_prefix="/protocols")


def protocol_or_404(protocol_id):
    return db.get_or_404(Protocol, protocol_id)


def entry_choices():
    return db.session.scalars(db.select(CatalogEntry).order_by(CatalogEntry.name)).all()


def selected_entries():
    ids = request.form.getlist("entry_ids")
    if not ids:
        return []
    return db.session.scalars(db.select(CatalogEntry).where(CatalogEntry.id.in_(ids))).all()


@bp.get("")
@viewer_required
def list_protocols():
    protocols = db.session.scalars(
        db.select(Protocol).order_by(Protocol.title, Protocol.version.desc())
    ).all()
    return render_template("protocols/list.html", protocols=protocols)


@bp.route("/new", methods=["GET", "POST"])
@editor_required
def create_protocol():
    if request.method == "POST":
        title = clean_text(request.form.get("title"))
        if not title:
            flash("Le titre est obligatoire.", "error")
        else:
            protocol = Protocol(
                title=title,
                content=multiline_text(request.form.get("content")),
                version=1,
                created_by_id=current_user.id,
                entries=selected_entries(),
            )
            db.session.add(protocol)
            db.session.flush()
            record_audit("protocol.create", "protocol", protocol.id, {"title": title})
            db.session.commit()
            flash("Protocole créé.", "success")
            return redirect(url_for("protocols.detail_protocol", protocol_id=protocol.id))
    return render_template("protocols/form.html", protocol=None, entries=entry_choices())


@bp.get("/<protocol_id>")
@viewer_required
def detail_protocol(protocol_id):
    protocol = protocol_or_404(protocol_id)
    history = db.session.scalars(
        db.select(Protocol)
        .where(Protocol.title == protocol.title)
        .order_by(Protocol.version.desc())
    ).all()
    return render_template("protocols/detail.html", protocol=protocol, history=history)


@bp.route("/<protocol_id>/edit", methods=["GET", "POST"])
@editor_required
def edit_protocol(protocol_id):
    previous = protocol_or_404(protocol_id)
    if request.method == "POST":
        title = clean_text(request.form.get("title"))
        if not title:
            flash("Le titre est obligatoire.", "error")
        else:
            protocol = Protocol(
                title=title,
                content=multiline_text(request.form.get("content")),
                version=previous.version + 1,
                created_by_id=current_user.id,
                entries=selected_entries(),
            )
            db.session.add(protocol)
            db.session.flush()
            record_audit(
                "protocol.version",
                "protocol",
                protocol.id,
                {"previous": previous.id, "version": protocol.version},
            )
            db.session.commit()
            flash(f"Version {protocol.version} créée.", "success")
            return redirect(url_for("protocols.detail_protocol", protocol_id=protocol.id))
    return render_template("protocols/form.html", protocol=previous, entries=entry_choices())
