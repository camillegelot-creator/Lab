from flask import Blueprint, render_template, request
from flask_login import current_user

from ..extensions import db
from ..models import CatalogEntry, ImportBatch, PhysicalUnit
from ..search import apply_catalog_filters
from ..security import viewer_required
from ..utils import clean_text

bp = Blueprint("main", __name__)


@bp.get("/")
@viewer_required
def dashboard():
    query = clean_text(request.args.get("q", ""))
    entry_type = clean_text(request.args.get("type", ""))
    tag_filter = request.args.get("tag", "").strip()
    mine_only = request.args.get("mine") == "1"
    statement = apply_catalog_filters(
        db.select(CatalogEntry),
        query=query,
        entry_type=entry_type,
        tag_filter=tag_filter,
        mine_only=mine_only,
        user_id=current_user.id,
    )
    entries = db.session.scalars(statement.order_by(CatalogEntry.updated_at.desc()).limit(50)).all()
    counts = {
        row.entry_type: row.count
        for row in db.session.execute(
            db.select(CatalogEntry.entry_type, db.func.count(CatalogEntry.id)).group_by(
                CatalogEntry.entry_type
            )
        )
    }
    pending_imports = 0
    if current_user.role == "admin":
        pending_imports = db.session.scalar(
            db.select(db.func.count(ImportBatch.id)).where(ImportBatch.status == "pending")
        )
    unit_count = db.session.scalar(db.select(db.func.count(PhysicalUnit.id)))
    return render_template(
        "dashboard.html",
        entries=entries,
        counts=counts,
        query=query,
        entry_type=entry_type,
        tag_filter=tag_filter,
        mine_only=mine_only,
        pending_imports=pending_imports,
        unit_count=unit_count,
    )
