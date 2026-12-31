import pytest

from app.extensions import db
from app.models import AuditEvent, Suggestion


@pytest.mark.parametrize("role", ["viewer", "editor", "admin"])
def test_every_role_can_add_and_read_suggestions(app, client_for, role):
    client = client_for(role)
    assert client.get("/suggestions").status_code == 200
    response = client.post(
        "/suggestions",
        data={"content": "  Improve the search\nAdd the cell-line number.  "},
        follow_redirects=True,
    )
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert "Improve the search\nAdd the cell-line number." in text
    assert role.capitalize() in text
    with app.app_context():
        suggestion = db.session.scalar(db.select(Suggestion))
        assert suggestion.content == "Improve the search\nAdd the cell-line number."
        assert suggestion.author.email == f"{role}@example.org"
        event = db.session.scalar(
            db.select(AuditEvent).where(AuditEvent.action == "suggestion.create")
        )
        assert event.user_id == suggestion.author_id
        assert event.target_id == str(suggestion.id)


def test_suggestion_validation_and_html_escaping(app, viewer_client, client):
    response = viewer_client.post("/suggestions", data={"content": "   "}, follow_redirects=True)
    assert "La suggestion est obligatoire" in response.get_data(as_text=True)
    response = viewer_client.post(
        "/suggestions", data={"content": "x" * 5001}, follow_redirects=True
    )
    assert "5000 caractères" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.scalars(db.select(Suggestion)).all() == []

    response = viewer_client.post(
        "/suggestions",
        data={"content": "<script>alert(1)</script>"},
        follow_redirects=True,
    )
    text = response.get_data(as_text=True)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text
    assert "<script>alert(1)</script>" not in text
    assert client.get("/suggestions").status_code == 302


def test_suggestions_page_is_available_in_english(viewer_client):
    viewer_client.post("/language", data={"locale": "en", "next": "/"})
    response = viewer_client.get("/suggestions")
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Improvement suggestions" in text
    assert "Add suggestion" in text
    assert "No suggestions." in text
