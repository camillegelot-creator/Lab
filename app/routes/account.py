from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from ..models import ApiToken, utcnow
from ..security import viewer_required
from ..tokens import issue_api_token
from ..utils import clean_text, record_audit

bp = Blueprint("account", __name__, url_prefix="/account")


def render_tokens(new_token=None, status=200):
    tokens = db.session.scalars(
        db.select(ApiToken)
        .where(ApiToken.user_id == current_user.id)
        .order_by(ApiToken.created_at.desc())
    ).all()
    return (
        render_template("account/tokens.html", tokens=tokens, new_token=new_token),
        status,
    )


@bp.get("/api-tokens")
@viewer_required
def list_api_tokens():
    return render_tokens()


@bp.post("/api-tokens")
@viewer_required
def create_api_token():
    try:
        raw_token, token = issue_api_token(
            current_user,
            clean_text(request.form.get("name")),
            request.form.get("expires_days", 90, type=int),
        )
        db.session.flush()
        record_audit("api_token.create", "api_token", token.id, {"name": token.name})
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        flash(str(error), "error")
        return render_tokens(status=400)
    return render_tokens(new_token=raw_token, status=201)


@bp.post("/api-tokens/<int:token_id>/revoke")
@viewer_required
def revoke_api_token(token_id):
    token = db.session.scalar(
        db.select(ApiToken).where(
            ApiToken.id == token_id,
            ApiToken.user_id == current_user.id,
        )
    )
    if token is None:
        abort(404)
    if token.revoked_at is None:
        token.revoked_at = utcnow()
        record_audit("api_token.revoke", "api_token", token.id, {"name": token.name})
        db.session.commit()
        flash("Jeton révoqué. Il ne peut plus être utilisé par l’API.", "success")
    return redirect(url_for("account.list_api_tokens"))
