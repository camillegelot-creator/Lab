from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from ..models import Suggestion
from ..security import viewer_required
from ..utils import multiline_text, record_audit

bp = Blueprint("suggestions", __name__, url_prefix="/suggestions")


@bp.get("")
@viewer_required
def list_suggestions():
    suggestions = db.session.scalars(
        db.select(Suggestion).order_by(Suggestion.created_at.desc()).limit(300)
    ).all()
    return render_template("suggestions/list.html", suggestions=suggestions)


@bp.post("")
@viewer_required
def create_suggestion():
    content = multiline_text(request.form.get("content"))
    if not content:
        flash("La suggestion est obligatoire.", "error")
    elif len(content) > 5000:
        flash("La suggestion ne peut pas dépasser 5000 caractères.", "error")
    else:
        suggestion = Suggestion(author_id=current_user.id, content=content)
        db.session.add(suggestion)
        db.session.flush()
        record_audit("suggestion.create", "suggestion", suggestion.id)
        db.session.commit()
        flash("Suggestion ajoutée.", "success")
    return redirect(url_for("suggestions.list_suggestions"))
