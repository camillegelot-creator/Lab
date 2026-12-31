from app.extensions import db
from app.models import Order


def test_order_expense_category_form_filter_detail_and_export(admin_client, app):
    response = admin_client.post(
        "/orders/new",
        data={
            "year": "2026",
            "order_number": "MISSION-1",
            "ordered_by": "CG",
            "expense_category": "missions",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Frais de mission" in response.get_data(as_text=True)
    response = admin_client.post(
        "/orders/new",
        data={
            "year": "2026",
            "order_number": "SERVICE-1",
            "ordered_by": "CG",
            "expense_category": "prestations",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        orders = db.session.scalars(db.select(Order)).all()
        assert {order.expense_category for order in orders} == {"missions", "prestations"}

    filtered = admin_client.get("/orders?category=missions").get_data(as_text=True)
    assert "MISSION-1" in filtered
    assert "SERVICE-1" not in filtered
    assert admin_client.get("/orders?category=unknown").status_code == 400

    exported = admin_client.get("/exports/orders.csv").get_data(as_text=True)
    assert "expense_category" in exported
    assert "missions" in exported
    assert "prestations" in exported


def test_order_form_rejects_unknown_expense_category(admin_client, app):
    response = admin_client.post(
        "/orders/new",
        data={"order_number": "INVALID-1", "expense_category": "unknown"},
    )
    assert response.status_code == 200
    assert "Catégorie de dépense invalide" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.scalars(db.select(Order)).all() == []


def test_order_category_labels_are_available_in_english(admin_client):
    admin_client.post("/language", data={"locale": "en", "next": "/"})
    response = admin_client.get("/orders/new")
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Expense category" in text
    assert "Mission expenses" in text
    assert "Operations" in text
    assert "Services" in text
    assert "Unclassified" in text
