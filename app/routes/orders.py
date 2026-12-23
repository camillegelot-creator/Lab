from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_

from ..extensions import db
from ..models import CatalogEntry, GrantAccount, Order, OrderAdminInfo, OrderLine
from ..schemas import EXPENSE_CATEGORIES, parse_expense_category
from ..security import admin_required, editor_required
from ..utils import (
    clean_text,
    multiline_text,
    parse_date_value,
    parse_decimal,
    record_audit,
)

bp = Blueprint("orders", __name__, url_prefix="/orders")


def order_or_404(order_id):
    return db.get_or_404(Order, order_id)


def grant_choices():
    return db.session.scalars(db.select(GrantAccount).order_by(GrantAccount.name)).all()


def entry_choices():
    return db.session.scalars(db.select(CatalogEntry).order_by(CatalogEntry.name)).all()


def parse_order_form(form, order):
    year = form.get("year", type=int)
    ordered_on = parse_date_value(form.get("ordered_on"))
    received_on = parse_date_value(form.get("received_on"))
    if form.get("ordered_on") and not ordered_on:
        raise ValueError("Date de commande invalide.")
    if form.get("received_on") and not received_on:
        raise ValueError("Date de réception invalide.")
    total = parse_decimal(form.get("declared_total"))
    if form.get("declared_total") and total is None:
        raise ValueError("Montant de commande invalide.")
    grant_id = clean_text(form.get("grant_account_id"))
    if grant_id and not db.session.get(GrantAccount, grant_id):
        raise ValueError("Compte/grant invalide.")
    expense_category = parse_expense_category(form.get("expense_category"))
    order.lab_code = clean_text(form.get("lab_code"))
    order.year = year
    order.order_number = clean_text(form.get("order_number"))
    order.ordered_by = clean_text(form.get("ordered_by"))
    order.supplier = clean_text(form.get("supplier"))
    order.ordered_on = ordered_on
    order.received_on = received_on
    order.status = clean_text(form.get("status")) or "unknown"
    order.declared_total = total
    order.notes = multiline_text(form.get("notes"))
    order.grant_reference = clean_text(form.get("grant_reference"))
    order.expense_category = expense_category
    order.grant_account_id = grant_id or None


@bp.get("")
@editor_required
def list_orders():
    query = clean_text(request.args.get("q", ""))
    year = request.args.get("year", type=int)
    category = clean_text(request.args.get("category", ""))
    if category and category not in EXPENSE_CATEGORIES:
        abort(400)
    statement = db.select(Order)
    if year:
        statement = statement.where(Order.year == year)
    if category:
        statement = statement.where(Order.expense_category == category)
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            or_(
                Order.lab_code.ilike(pattern),
                Order.order_number.ilike(pattern),
                Order.supplier.ilike(pattern),
                Order.ordered_by.ilike(pattern),
            )
        )
    orders = db.session.scalars(statement.order_by(Order.ordered_on.desc()).limit(300)).all()
    years = db.session.scalars(
        db.select(Order.year).where(Order.year.is_not(None)).distinct().order_by(Order.year.desc())
    ).all()
    return render_template(
        "orders/list.html",
        orders=orders,
        query=query,
        year=year,
        years=years,
        category=category,
    )


@bp.route("/new", methods=["GET", "POST"])
@editor_required
def create_order():
    if request.method == "POST":
        try:
            order = Order(created_by_id=current_user.id)
            parse_order_form(request.form, order)
            db.session.add(order)
            db.session.flush()
            record_audit("order.create", "order", order.id, {"reference": order.reference})
            db.session.commit()
            flash("Commande créée.", "success")
            return redirect(url_for("orders.detail_order", order_id=order.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
    return render_template("orders/form.html", order=None, grants=grant_choices())


@bp.get("/<order_id>")
@editor_required
def detail_order(order_id):
    order = order_or_404(order_id)
    return render_template("orders/detail.html", order=order, entries=entry_choices())


@bp.route("/<order_id>/edit", methods=["GET", "POST"])
@editor_required
def edit_order(order_id):
    order = order_or_404(order_id)
    if request.method == "POST":
        try:
            parse_order_form(request.form, order)
            record_audit("order.update", "order", order.id, {"reference": order.reference})
            db.session.commit()
            flash("Commande mise à jour.", "success")
            return redirect(url_for("orders.detail_order", order_id=order.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
    return render_template("orders/form.html", order=order, grants=grant_choices())


@bp.post("/<order_id>/lines")
@editor_required
def create_line(order_id):
    order = order_or_404(order_id)
    product_name = multiline_text(request.form.get("product_name"))
    if not product_name:
        flash("Le nom du produit est obligatoire.", "error")
        return redirect(url_for("orders.detail_order", order_id=order.id))
    entry_id = clean_text(request.form.get("catalog_entry_id"))
    entry = db.session.get(CatalogEntry, entry_id) if entry_id else None
    if entry_id and not entry:
        flash("Fiche catalogue invalide.", "error")
        return redirect(url_for("orders.detail_order", order_id=order.id))
    unit_price = parse_decimal(request.form.get("unit_price"))
    total_price = parse_decimal(request.form.get("total_price"))
    for label, raw_value, parsed_value in (
        ("Prix unitaire", request.form.get("unit_price"), unit_price),
        ("Prix total", request.form.get("total_price"), total_price),
    ):
        if raw_value and parsed_value is None:
            flash(f"{label} invalide.", "error")
            return redirect(url_for("orders.detail_order", order_id=order.id))
    line = OrderLine(
        order=order,
        catalog_entry=entry,
        product_name=product_name,
        quantity=clean_text(request.form.get("quantity")),
        unit_price=unit_price,
        total_price=total_price,
        notes=multiline_text(request.form.get("notes")),
    )
    db.session.add(line)
    record_audit("order_line.create", "order", order.id, {"product": product_name})
    db.session.commit()
    flash("Ligne ajoutée.", "success")
    return redirect(url_for("orders.detail_order", order_id=order.id))


@bp.route("/<order_id>/admin", methods=["GET", "POST"])
@admin_required
def edit_admin_info(order_id):
    order = order_or_404(order_id)
    info = order.admin_info or OrderAdminInfo()
    if request.method == "POST":
        info.order = order
        info.billing_name = multiline_text(request.form.get("billing_name"))
        info.billing_address = multiline_text(request.form.get("billing_address"))
        info.billing_vat = clean_text(request.form.get("billing_vat"))
        info.billing_siret = clean_text(request.form.get("billing_siret"))
        info.shipping_name = multiline_text(request.form.get("shipping_name"))
        info.shipping_address = multiline_text(request.form.get("shipping_address"))
        info.notes = multiline_text(request.form.get("notes"))
        db.session.add(info)
        record_audit("order_admin.update", "order", order.id)
        db.session.commit()
        flash("Informations administratives enregistrées.", "success")
        return redirect(url_for("orders.detail_order", order_id=order.id))
    record_audit("order_admin.view", "order", order.id)
    db.session.commit()
    return render_template("orders/admin.html", order=order, info=info)
