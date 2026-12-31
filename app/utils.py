import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from flask_login import current_user

from .extensions import db
from .models import AuditEvent


def clean_text(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def multiline_text(value):
    if value is None:
        return ""
    return str(value).strip()


def normalize_key(value):
    value = unicodedata.normalize("NFKD", clean_text(value))
    value = value.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "", value)


def parse_date_value(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = clean_text(value)
    for fmt in (
        "%Y-%m-%d",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%d/%m/%Y",
        "%d/%m/%y",
        "%d-%m-%Y",
    ):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def parse_decimal(value):
    if value in (None, ""):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | float):
        return Decimal(str(value))
    text = clean_text(value).replace("€", "").replace("$", "")
    text = text.replace(" ", "").replace(",", ".")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def clean_url(value):
    text = clean_text(value)
    if not text:
        return ""
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("URL invalide : seuls les liens http/https sont acceptés.")
    return text


def split_product_lines(value):
    if value is None:
        return []
    return [line.strip(" \t-•") for line in str(value).splitlines() if line.strip(" \t-•")]


MULTI_PRODUCT_SEPARATOR_RE = re.compile(
    r"\s+avec\s+|\s+with\s+|\s+and\s+|\s*[+&;]\s*|\s+-\s+|\s+/\s+", re.IGNORECASE
)
MULTI_PRODUCT_QUANTITY_RE = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:µl|ul|ml|cl|dl|l|µg|ug|mg|g|kg|x)\b", re.IGNORECASE
)
MULTI_PRODUCT_CAPS_RE = re.compile(r"\b(?:[A-Z]{3,}\s+){2,}[A-Z]{3,}")


def multiple_product_signals(name):
    """Signaux indiquant qu'un libellé semble contenir plusieurs produits.

    Règle appliquée : une ligne = un produit.
    """
    text = clean_text(name)
    if not text:
        return []
    signals = []
    if len(MULTI_PRODUCT_SEPARATOR_RE.findall(text)) >= 2:
        signals.append("séparateurs multiples")
    if len(MULTI_PRODUCT_QUANTITY_RE.findall(text)) >= 3:
        signals.append("conditionnements multiples")
    if MULTI_PRODUCT_CAPS_RE.search(text):
        signals.append("séquence en capitales")
    if len(text) > 80:
        signals.append("libellé très long")
    return signals


def looks_like_multiple_products(name):
    return len(multiple_product_signals(name)) >= 2


def json_safe(value):
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_safe(item) for item in value]
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def record_audit(action, target_type="", target_id="", details=None, user_id=None):
    if user_id is None:
        user_id = current_user.id if current_user.is_authenticated else None
    event = AuditEvent(
        user_id=user_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        details=json_safe(details or {}),
    )
    db.session.add(event)
    return event
