from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..models import GrantAccount
from ..security import admin_required
from ..utils import clean_text, multiline_text, parse_date_value, parse_decimal, record_audit

bp = Blueprint("grants", __name__, url_prefix="/grants")

CATEGORIES = ["fonctionnement", "missions", "prestations", "personnel", "equipement", "autres"]


def grant_or_404(grant_id):
    return db.get_or_404(GrantAccount, grant_id)


def parse_grant_form(form, grant):
    name = clean_text(form.get("name"))
    if not name:
        raise ValueError("Le nom du compte/grant est obligatoire.")
    eligible_from = parse_date_value(form.get("eligible_from"))
    eligible_until = parse_date_value(form.get("eligible_until"))
    reference_date = parse_date_value(form.get("reference_date"))
    for label, raw_value, parsed_value in (
        ("Date de début", form.get("eligible_from"), eligible_from),
        ("Date de fin", form.get("eligible_until"), eligible_until),
        ("Date de référence", form.get("reference_date"), reference_date),
    ):
        if raw_value and not parsed_value:
            raise ValueError(f"{label} invalide.")
    if eligible_from and eligible_until and eligible_until < eligible_from:
        raise ValueError("La date de fin doit suivre la date de début.")
    amounts = {}
    for field in ("initial_budget", "reference_balance", "manual_adjustment"):
        parsed_amount = parse_decimal(form.get(field))
        if form.get(field) and parsed_amount is None:
            raise ValueError(f"Montant invalide : {field}.")
        amounts[field] = parsed_amount or 0
    grant.name = name
    grant.code = clean_text(form.get("code"))
    grant.funder = clean_text(form.get("funder"))
    grant.manager = clean_text(form.get("manager"))
    grant.eligible_from = eligible_from
    grant.eligible_until = eligible_until
    grant.allowed_categories = [value for value in CATEGORIES if form.get(f"category_{value}")]
    grant.restrictions = multiline_text(form.get("restrictions"))
    grant.initial_budget = amounts["initial_budget"]
    grant.reference_balance = amounts["reference_balance"]
    grant.reference_date = reference_date
    grant.reference_source = clean_text(form.get("reference_source"))
    grant.manual_adjustment = amounts["manual_adjustment"]
    grant.notes = multiline_text(form.get("notes"))


@bp.get("")
@admin_required
def list_grants():
    grants = db.session.scalars(db.select(GrantAccount).order_by(GrantAccount.name)).all()
    return render_template("grants/list.html", grants=grants)


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def create_grant():
    if request.method == "POST":
        try:
            grant = GrantAccount()
            parse_grant_form(request.form, grant)
            db.session.add(grant)
            db.session.flush()
            record_audit("grant.create", "grant_account", grant.id, {"name": grant.name})
            db.session.commit()
            flash("Compte/grant créé.", "success")
            return redirect(url_for("grants.detail_grant", grant_id=grant.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
    return render_template("grants/form.html", grant=None, categories=CATEGORIES)


@bp.get("/<grant_id>")
@admin_required
def detail_grant(grant_id):
    grant = grant_or_404(grant_id)
    return render_template("grants/detail.html", grant=grant)


@bp.route("/<grant_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_grant(grant_id):
    grant = grant_or_404(grant_id)
    if request.method == "POST":
        try:
            parse_grant_form(request.form, grant)
            record_audit("grant.update", "grant_account", grant.id, {"name": grant.name})
            db.session.commit()
            flash("Compte/grant mis à jour.", "success")
            return redirect(url_for("grants.detail_grant", grant_id=grant.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")
    return render_template("grants/form.html", grant=grant, categories=CATEGORIES)
