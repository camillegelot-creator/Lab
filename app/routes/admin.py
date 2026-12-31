from flask import Blueprint, flash, redirect, render_template, request, url_for

from ..categories import category_inventory
from ..extensions import db
from ..models import AuditEvent, User
from ..security import admin_required
from ..utils import clean_text, record_audit

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.get("/users")
@admin_required
def list_users():
    users = db.session.scalars(db.select(User).order_by(User.email)).all()
    return render_template("admin/users.html", users=users)


@bp.post("/users")
@admin_required
def create_user():
    email = clean_text(request.form.get("email")).lower()
    name = clean_text(request.form.get("name"))
    role = clean_text(request.form.get("role"))
    password = request.form.get("password", "")
    if not email or not name or role not in {"admin", "editor", "viewer"}:
        flash("E-mail, nom et rôle valide sont obligatoires.", "error")
        return redirect(url_for("admin.list_users"))
    if len(password) < 12:
        flash("Le mot de passe doit contenir au moins 12 caractères.", "error")
        return redirect(url_for("admin.list_users"))
    if db.session.scalar(db.select(User).where(User.email == email)):
        flash("Cet e-mail est déjà utilisé.", "error")
        return redirect(url_for("admin.list_users"))
    user = User(email=email, name=name, role=role, active=True)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    record_audit("user.create", "user", user.id, {"email": email, "role": role})
    db.session.commit()
    flash("Utilisateur créé.", "success")
    return redirect(url_for("admin.list_users"))


@bp.post("/users/<int:user_id>")
@admin_required
def update_user(user_id):
    user = db.get_or_404(User, user_id)
    role = clean_text(request.form.get("role"))
    if role not in {"admin", "editor", "viewer"}:
        flash("Rôle invalide.", "error")
        return redirect(url_for("admin.list_users"))
    user.role = role
    user.active = bool(request.form.get("active"))
    password = request.form.get("password", "")
    if password:
        if len(password) < 12:
            flash("Le nouveau mot de passe doit contenir au moins 12 caractères.", "error")
            return redirect(url_for("admin.list_users"))
        user.set_password(password)
    record_audit("user.update", "user", user.id, {"role": role, "active": user.active})
    db.session.commit()
    flash("Utilisateur mis à jour.", "success")
    return redirect(url_for("admin.list_users"))


@bp.get("/categories")
@admin_required
def list_categories():
    inventory, uncategorized = category_inventory()
    return render_template(
        "admin/categories.html",
        inventory=inventory,
        uncategorized=uncategorized,
    )


@bp.get("/audit")
@admin_required
def audit():
    events = db.session.scalars(
        db.select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(300)
    ).all()
    return render_template("admin/audit.html", events=events)
