from .extensions import db
from .models import CatalogTag

TAG_COLORS = {
    "green": {"label": "Vert", "background": "#047857", "foreground": "#ffffff"},
    "blue": {"label": "Bleu", "background": "#1d4ed8", "foreground": "#ffffff"},
    "violet": {"label": "Violet", "background": "#6d28d9", "foreground": "#ffffff"},
    "orange": {"label": "Orange", "background": "#9a3412", "foreground": "#ffffff"},
    "rose": {"label": "Rose", "background": "#be123c", "foreground": "#ffffff"},
    "cyan": {"label": "Cyan", "background": "#0e7490", "foreground": "#ffffff"},
    "slate": {"label": "Ardoise", "background": "#475569", "foreground": "#ffffff"},
}


def default_tag_color(user):
    colors = tuple(TAG_COLORS)
    user_id = getattr(user, "id", None) or 0
    return colors[user_id % len(colors)]


def tag_color_key(value):
    return value if value in TAG_COLORS else "slate"


def validate_tag_text(value):
    text = "" if value is None else str(value).strip()
    if not text:
        raise ValueError("Le texte du tag est obligatoire.")
    if len(text) > 120:
        raise ValueError("Le tag ne peut pas dépasser 120 caractères.")
    return text


def validate_tag_color(value, user):
    color = "" if value is None else str(value).strip()
    color = color or default_tag_color(user)
    if color not in TAG_COLORS:
        raise ValueError("Couleur de tag invalide.")
    return color


def ensure_unique_tag(entry_id, author_id, text, exclude_id=None):
    statement = db.select(CatalogTag.id).where(
        CatalogTag.catalog_entry_id == entry_id,
        CatalogTag.author_id == author_id,
        CatalogTag.text == text,
    )
    if exclude_id is not None:
        statement = statement.where(CatalogTag.id != exclude_id)
    if db.session.scalar(statement.limit(1)):
        raise ValueError("Vous avez déjà ce tag sur cette fiche.")


def own_tag_suggestions(user_id):
    return db.session.scalars(
        db.select(CatalogTag.text)
        .where(CatalogTag.author_id == user_id)
        .distinct()
        .order_by(CatalogTag.text)
    ).all()
