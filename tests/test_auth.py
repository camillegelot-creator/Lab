from app.extensions import db
from app.models import User

from .conftest import PASSWORD, USERS


def test_anonymous_is_redirected_to_login(client):
    response = client.get("/")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_login_rejects_invalid_password(client):
    response = client.post("/login", data={"email": USERS["admin"], "password": "incorrect"})
    assert response.status_code == 200
    assert "Identifiants invalides" in response.get_data(as_text=True)


def test_login_ignores_external_next_url(client):
    response = client.post(
        "/login",
        data={
            "email": USERS["admin"],
            "password": PASSWORD,
            "next": "https://example.com/steal",
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"] == "/"


def test_role_permissions(admin_client, editor_client, viewer_client):
    assert viewer_client.get("/").status_code == 200
    assert viewer_client.get("/orders").status_code == 403
    assert viewer_client.get("/grants").status_code == 403
    assert viewer_client.get("/admin/users").status_code == 403
    assert editor_client.get("/orders").status_code == 200
    assert editor_client.get("/grants").status_code == 403
    assert admin_client.get("/grants").status_code == 200
    assert admin_client.get("/admin/users").status_code == 200


def test_inactive_user_cannot_login(app, client):
    with app.app_context():
        user = db.session.scalar(db.select(User).where(User.email == USERS["viewer"]))
        user.active = False
        db.session.commit()
    response = client.post("/login", data={"email": USERS["viewer"], "password": PASSWORD})
    assert response.status_code == 200
    assert "compte désactivé" in response.get_data(as_text=True)
