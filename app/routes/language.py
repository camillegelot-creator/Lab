from urllib.parse import urlparse

from flask import Blueprint, abort, current_app, g, redirect, request

from ..i18n import DEFAULT_LOCALE, LOCALE_COOKIE, SUPPORTED_LOCALES

bp = Blueprint("language", __name__)


def safe_next_url(value):
    if not value:
        return "/"
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc or not value.startswith("/"):
        return "/"
    return value


@bp.post("/language")
def set_language():
    locale = request.form.get("locale", DEFAULT_LOCALE)
    if locale not in SUPPORTED_LOCALES:
        abort(400)
    response = redirect(safe_next_url(request.form.get("next")))
    response.set_cookie(
        LOCALE_COOKIE,
        locale,
        max_age=365 * 24 * 60 * 60,
        httponly=True,
        secure=current_app.config["SESSION_COOKIE_SECURE"],
        samesite="Lax",
        path="/",
    )
    g.locale = locale
    return response
