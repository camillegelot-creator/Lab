from flask import Blueprint, render_template, request
from flask_login import current_user
from sqlalchemy import or_

from ..extensions import db
from ..models import CatalogEntry, ImportBatch, PhysicalUnit
from ..security import viewer_required
from ..utils import clean_text

bp = Blueprint("main", __name__)


@bp.get("/")
@viewer_required
def dashboard():
    query = clean_text(request.args.get("q", ""))
    entry_type = clean_text(request.args.get("type", ""))
    statement = db.select(CatalogEntry)
    if entry_type:
        statement = statement.where(CatalogEntry.entry_type == entry_type)
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            or_(
                CatalogEntry.name.ilike(pattern),
                CatalogEntry.aliases.ilike(pattern),
                CatalogEntry.supplier.ilike(pattern),
                CatalogEntry.supplier_ref.ilike(pattern),
                CatalogEntry.manufacturer_ref.ilike(pattern),
                CatalogEntry.category.ilike(pattern),
            )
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
        pending_imports=pending_imports,
        unit_count=unit_count,
    )
