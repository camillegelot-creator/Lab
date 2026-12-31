import os
from datetime import timedelta
from decimal import Decimal

from flask import Flask, g, render_template, request
from flask_login import current_user

from .extensions import csrf, db, login_manager, migrate
from .i18n import (
    DEFAULT_LOCALE,
    LOCALE_COOKIE,
    SUPPORTED_LOCALES,
    I18nExtension,
    translate_static,
    translate_text,
)
from .schemas import ENTRY_TYPES, EXPENSE_CATEGORIES, IMPORT_PROFILES
from .tags import TAG_COLORS, default_tag_color, tag_color_key


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.jinja_env.add_extension(I18nExtension)
    app.jinja_env.globals["_"] = translate_text
    app.jinja_env.globals["__static"] = translate_static
    app.jinja_env.filters["tr"] = translate_text
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", ""),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "sqlite:///lab.db"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        UPLOAD_FOLDER=os.environ.get("UPLOAD_FOLDER", ""),
        MAX_CONTENT_LENGTH=16 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=env_bool("SESSION_COOKIE_SECURE"),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    if not app.config["UPLOAD_FOLDER"]:
        app.config["UPLOAD_FOLDER"] = os.path.join(app.instance_path, "uploads")
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    if not app.config["SECRET_KEY"]:
        raise RuntimeError("SECRET_KEY doit être défini avant de démarrer l’application.")

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    login_manager.login_view = "auth.login"

    @app.before_request
    def select_locale():
        cookie_locale = request.cookies.get(LOCALE_COOKIE)
        if cookie_locale in SUPPORTED_LOCALES:
            g.locale = cookie_locale
        elif request.path.startswith("/api/"):
            g.locale = request.accept_languages.best_match(
                sorted(SUPPORTED_LOCALES), default=DEFAULT_LOCALE
            )
        else:
            g.locale = DEFAULT_LOCALE

    from .models import User

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    from . import auth, cli
    from .routes import (
        account,
        admin,
        api,
        catalog,
        exports,
        grants,
        imports,
        language,
        main,
        orders,
        protocols,
        suggestions,
    )

    app.register_blueprint(auth.bp)
    app.register_blueprint(language.bp)
    app.register_blueprint(account.bp)
    app.register_blueprint(api.bp)
    csrf.exempt(api.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(catalog.bp)
    app.register_blueprint(orders.bp)
    app.register_blueprint(grants.bp)
    app.register_blueprint(protocols.bp)
    app.register_blueprint(imports.bp)
    app.register_blueprint(suggestions.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(exports.bp)
    cli.init_app(app)

    @app.template_filter("datefr")
    def datefr(value):
        return value.strftime("%d/%m/%Y") if value else "—"

    @app.template_filter("datetimefr")
    def datetimefr(value):
        return value.strftime("%d/%m/%Y %H:%M") if value else "—"

    @app.template_filter("money")
    def money(value):
        if value is None:
            return "—"
        return f"{Decimal(value):,.2f} €".replace(",", " ")

    @app.context_processor
    def template_globals():
        entry_types = {
            key: {**meta, "label": translate_text(meta["label"])}
            for key, meta in ENTRY_TYPES.items()
        }
        import_profiles = {
            key: {
                **meta,
                "label": translate_text(meta["label"]),
                "description": translate_text(meta["description"]),
            }
            for key, meta in IMPORT_PROFILES.items()
        }
        return {
            "entry_types": entry_types,
            "expense_categories": {
                key: translate_text(label) for key, label in EXPENSE_CATEGORIES.items()
            },
            "import_profiles": import_profiles,
            "tag_colors": {
                key: {**meta, "label": translate_text(meta["label"])}
                for key, meta in TAG_COLORS.items()
            },
            "default_tag_color": default_tag_color(current_user),
            "tag_color_key": tag_color_key,
            "locale": g.locale,
        }

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", code=403, message="Accès refusé."), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404, message="Page introuvable."), 404

    return app
