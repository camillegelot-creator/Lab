from urllib.parse import urlparse

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_user, logout_user

from .extensions import db
from .models import User
from .utils import clean_text, record_audit

bp = Blueprint("auth", __name__)


def safe_next_url(value):
    if not value:
        return ""
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/"):
        return ""
    return value


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        email = clean_text(request.form.get("email")).lower()
        password = request.form.get("password", "")
        user = db.session.scalar(db.select(User).where(User.email == email))
        if user and user.active and user.check_password(password):
            login_user(user, remember=False)
            record_audit("auth.login", "user", user.id)
            db.session.commit()
            destination = safe_next_url(request.form.get("next"))
            return redirect(destination or url_for("main.dashboard"))
        flash("Identifiants invalides ou compte désactivé.", "error")
    return render_template("login.html", next=request.args.get("next", ""))


@bp.post("/logout")
def logout():
    if current_user.is_authenticated:
        record_audit("auth.logout", "user", current_user.id)
        db.session.commit()
    logout_user()
    return redirect(url_for("auth.login"))
