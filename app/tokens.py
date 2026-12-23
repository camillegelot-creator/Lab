import hashlib
import secrets
from datetime import timedelta

from .extensions import db
from .models import ApiToken, utcnow
from .utils import clean_text


def hash_api_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_api_token(user, name, expires_days=90):
    name = clean_text(name)
    if not name:
        raise ValueError("Le nom du jeton est obligatoire.")
    if len(name) > 100:
        raise ValueError("Le nom du jeton ne peut pas dépasser 100 caractères.")
    if isinstance(expires_days, bool) or not isinstance(expires_days, int):
        raise ValueError("La durée de validité doit être un nombre entier de jours.")
    if not 1 <= expires_days <= 365:
        raise ValueError("La durée de validité doit être comprise entre 1 et 365 jours.")
    raw_token = f"lab_{secrets.token_urlsafe(32)}"
    token = ApiToken(
        user=user,
        name=name,
        token_prefix=raw_token[:12],
        token_hash=hash_api_token(raw_token),
        expires_at=utcnow() + timedelta(days=expires_days),
    )
    db.session.add(token)
    return raw_token, token
