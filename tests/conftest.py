import pytest

from app import create_app
from app.extensions import db
from app.import_review import classify_excel_items
from app.import_service import classify_items
from app.importers import parse_import
from app.models import ImportBatch, ImportRow, User
from app.tokens import issue_api_token

PASSWORD = "test-password-123"
USERS = {
    "admin": "admin@example.org",
    "editor": "editor@example.org",
    "viewer": "viewer@example.org",
}


@pytest.fixture
def app(tmp_path):
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.db'}",
            "UPLOAD_FOLDER": str(tmp_path / "uploads"),
            "WTF_CSRF_ENABLED": False,
        }
    )
    with application.app_context():
        db.create_all()
        for role, email in USERS.items():
            user = User(email=email, name=role.capitalize(), role=role, active=True)
            user.set_password(PASSWORD)
            db.session.add(user)
        db.session.commit()
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def client_for(app):
    def login(role):
        client = app.test_client()
        response = client.post(
            "/login",
            data={"email": USERS[role], "password": PASSWORD},
            follow_redirects=False,
        )
        assert response.status_code == 302
        return client

    return login


@pytest.fixture
def admin_client(client_for):
    return client_for("admin")


@pytest.fixture
def editor_client(client_for):
    return client_for("editor")


@pytest.fixture
def viewer_client(client_for):
    return client_for("viewer")


@pytest.fixture
def api_token_factory(app):
    def create(role="editor", expires_days=90):
        with app.app_context():
            user = db.session.scalar(db.select(User).where(User.email == USERS[role]))
            raw_token, _ = issue_api_token(user, f"Test {role}", expires_days)
            db.session.commit()
            return raw_token

    return create


@pytest.fixture
def editor_token(api_token_factory):
    return api_token_factory("editor")


@pytest.fixture
def admin_token(api_token_factory):
    return api_token_factory("admin")


@pytest.fixture
def viewer_token(api_token_factory):
    return api_token_factory("viewer")


@pytest.fixture
def batch_factory(app):
    def create(profile, path, email=USERS["admin"], manual_review=False):
        with app.app_context():
            user = db.session.scalar(db.select(User).where(User.email == email))
            items, warnings = parse_import(profile, path)
            classified = (
                classify_excel_items(items, profile) if manual_review else classify_items(items)
            )
            batch = ImportBatch(
                filename=path.name,
                profile=profile,
                file_path=str(path),
                warnings=warnings,
                created_by_id=user.id,
            )
            db.session.add(batch)
            db.session.flush()
            for row in classified:
                db.session.add(ImportRow(batch=batch, **row))
            db.session.commit()
            return batch.id

    return create
