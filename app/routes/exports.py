import csv
import io
import json

from flask import Blueprint, Response, request
from sqlalchemy import or_

from ..extensions import db
from ..models import AuditEvent, CatalogEntry, GrantAccount, Order, PhysicalUnit
from ..security import admin_required, viewer_required
from ..utils import clean_text

bp = Blueprint("exports", __name__, url_prefix="/exports")


def csv_response(filename, fieldnames, rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return Response(
        "\ufeff" + output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@bp.get("/catalog.csv")
@viewer_required
def catalog_csv():
    query = clean_text(request.args.get("q", ""))
    statement = db.select(CatalogEntry)
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            or_(CatalogEntry.name.ilike(pattern), CatalogEntry.aliases.ilike(pattern))
        )
    fields = [
        "id",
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
        "created_at",
        "updated_at",
    ]
    rows = []
    for entry in db.session.scalars(statement.order_by(CatalogEntry.name)):
        row = {field: getattr(entry, field) for field in fields}
        row["attributes"] = json.dumps(entry.attributes, ensure_ascii=False)
        rows.append(row)
    return csv_response("catalog.csv", fields, rows)


@bp.get("/units.csv")
@viewer_required
def units_csv():
    fields = [
        "id",
        "catalog_entry_id",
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
    ]
    rows = []
    for unit in db.session.scalars(db.select(PhysicalUnit)):
        row = {field: getattr(unit, field) for field in fields}
        row["location_path"] = unit.location_path
        rows.append(row)
    return csv_response("units.csv", fields + ["location_path"], rows)


@bp.get("/orders.csv")
@admin_required
def orders_csv():
    fields = [
        "id",
        "year",
        "lab_code",
        "order_number",
        "ordered_by",
        "supplier",
        "ordered_on",
        "received_on",
        "status",
        "declared_total",
        "grant_reference",
        "notes",
    ]
    rows = [
        {field: getattr(order, field) for field in fields}
        for order in db.session.scalars(db.select(Order).order_by(Order.ordered_on))
    ]
    return csv_response("orders.csv", fields, rows)


@bp.get("/grants.csv")
@admin_required
def grants_csv():
    fields = [
        "id",
        "name",
        "code",
        "funder",
        "manager",
        "eligible_from",
        "eligible_until",
        "allowed_categories",
        "restrictions",
        "initial_budget",
        "reference_balance",
        "reference_date",
        "reference_source",
        "manual_adjustment",
        "estimated_balance",
        "notes",
    ]
    rows = []
    for grant in db.session.scalars(db.select(GrantAccount).order_by(GrantAccount.name)):
        row = {field: getattr(grant, field) for field in fields}
        row["allowed_categories"] = json.dumps(grant.allowed_categories, ensure_ascii=False)
        row["estimated_balance"] = grant.estimated_balance
        rows.append(row)
    return csv_response("grants.csv", fields, rows)


@bp.get("/audit.csv")
@admin_required
def audit_csv():
    fields = ["id", "created_at", "user_id", "action", "target_type", "target_id", "details"]
    rows = []
    for event in db.session.scalars(db.select(AuditEvent).order_by(AuditEvent.created_at)):
        row = {field: getattr(event, field) for field in fields}
        row["details"] = json.dumps(event.details, ensure_ascii=False)
        rows.append(row)
    return csv_response("audit.csv", fields, rows)
