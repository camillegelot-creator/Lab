import pytest

from app.extensions import db
from app.models import (
    AuditEvent,
    CatalogEntry,
    CatalogTag,
    Order,
    OrderLine,
    PhysicalUnit,
    User,
)


@pytest.fixture
def physical_unit(app):
    with app.app_context():
        entry = CatalogEntry(
            entry_type="product",
            name="Synthetic parent entry",
            category="Consommables",
            attributes={},
        )
        unit = PhysicalUnit(
            catalog_entry=entry,
            label="Synthetic tube",
            quantity=3,
            unit="tube",
            status="active",
        )
        order = Order(
            lab_code="SYN",
            year=2026,
            order_number="001",
            ordered_by="Synthetic user",
            status="ordered",
        )
        line = OrderLine(
            order=order,
            catalog_entry=entry,
            product_name=entry.name,
            quantity="2",
        )
        author = db.session.scalar(db.select(User).where(User.email == "admin@example.org"))
        tag = CatalogTag(
            catalog_entry=entry,
            author_id=author.id,
            text="Manip PCR",
            color="green",
        )
        db.session.add_all([entry, unit, order, line, tag])
        db.session.commit()
        return {
            "entry_id": entry.id,
            "unit_id": unit.id,
            "order_id": order.id,
            "line_id": line.id,
            "tag_id": tag.id,
        }


def test_editor_can_zero_quantity_without_deleting_unit_or_parent(
    editor_client, app, physical_unit
):
    unit_id = physical_unit["unit_id"]
    entry_id = physical_unit["entry_id"]
    response = editor_client.post(
        f"/catalog/units/{unit_id}/edit",
        data={
            "catalog_entry_id": entry_id,
            "quantity": "0",
            "unit": "tube",
            "status": "active",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Unité mise à jour." in response.get_data(as_text=True)

    with app.app_context():
        assert db.session.get(PhysicalUnit, unit_id).quantity == 0
        assert db.session.get(CatalogEntry, entry_id) is not None
        assert db.session.get(OrderLine, physical_unit["line_id"]) is not None
        assert db.session.get(CatalogTag, physical_unit["tag_id"]) is not None

    form = editor_client.get(f"/catalog/units/{unit_id}/edit").get_data(as_text=True)
    assert 'min="0"' in form
    assert "Mets 0 pour vider la quantité sans supprimer la fiche" in form
    assert f'action="/catalog/units/{unit_id}/delete"' in form


def test_zero_is_rejected_on_creation_and_negative_quantity_on_edit(
    editor_client, app, physical_unit
):
    entry_id = physical_unit["entry_id"]
    unit_id = physical_unit["unit_id"]
    response = editor_client.post(
        f"/catalog/{entry_id}/units/new",
        data={
            "catalog_entry_id": entry_id,
            "quantity": "0",
            "unit": "tube",
            "status": "active",
        },
        follow_redirects=True,
    )
    assert "La quantité doit être un entier positif." in response.get_data(as_text=True)

    response = editor_client.post(
        f"/catalog/units/{unit_id}/edit",
        data={
            "catalog_entry_id": entry_id,
            "quantity": "-1",
            "unit": "tube",
            "status": "active",
        },
        follow_redirects=True,
    )
    assert "La quantité doit être un entier positif ou nul." in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(PhysicalUnit.id))) == 1
        assert db.session.get(PhysicalUnit, unit_id).quantity == 3


def test_editor_deletes_only_unit_and_preserves_entry_order_and_tags(
    editor_client, viewer_client, app, physical_unit
):
    unit_id = physical_unit["unit_id"]
    entry_id = physical_unit["entry_id"]
    delete_action = f'action="/catalog/units/{unit_id}/delete"'

    for url in (
        f"/catalog/{entry_id}",
        "/catalog/units",
        f"/catalog/units/{unit_id}/edit",
    ):
        text = editor_client.get(url).get_data(as_text=True)
        assert delete_action in text
        assert "Supprimer cette unité physique" in text
    assert delete_action not in viewer_client.get(f"/catalog/{entry_id}").get_data(as_text=True)
    assert viewer_client.post(f"/catalog/units/{unit_id}/delete").status_code == 403

    response = editor_client.post(
        f"/catalog/units/{unit_id}/delete",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert response.request.path == f"/catalog/{entry_id}"
    assert "Unité physique supprimée. La fiche catalogue a été conservée." in response.get_data(
        as_text=True
    )

    with app.app_context():
        assert db.session.get(PhysicalUnit, unit_id) is None
        entry = db.session.get(CatalogEntry, entry_id)
        assert entry is not None
        assert entry.units == []
        assert db.session.get(Order, physical_unit["order_id"]) is not None
        assert db.session.get(OrderLine, physical_unit["line_id"]) is not None
        assert db.session.get(CatalogTag, physical_unit["tag_id"]) is not None
        event = db.session.scalar(db.select(AuditEvent).where(AuditEvent.action == "unit.delete"))
        assert event.target_id == unit_id
        assert event.details["entry_id"] == entry_id
        assert event.details["quantity"] == 3
        assert event.details["unit"] == "tube"


def test_unit_quantity_and_deletion_are_translated(editor_client, app, physical_unit):
    unit_id = physical_unit["unit_id"]
    entry_id = physical_unit["entry_id"]
    editor_client.post("/language", data={"locale": "en", "next": f"/catalog/units/{unit_id}/edit"})

    text = editor_client.get(f"/catalog/units/{unit_id}/edit").get_data(as_text=True)
    assert "Set 0 to empty the quantity without deleting the entry" in text
    assert "Delete only this unit and its quantity" in text
    assert "Delete physical unit" in text
    assert "return confirm('Delete this physical unit? The catalog entry will be kept.')" in text

    response = editor_client.post(
        f"/catalog/units/{unit_id}/edit",
        data={
            "catalog_entry_id": entry_id,
            "quantity": "-1",
            "unit": "tube",
            "status": "active",
        },
        follow_redirects=True,
    )
    assert "Quantity must be a non-negative integer." in response.get_data(as_text=True)

    response = editor_client.post(
        f"/catalog/units/{unit_id}/delete",
        follow_redirects=True,
    )
    assert "Physical unit deleted. The catalog entry was kept." in response.get_data(as_text=True)


def test_admin_deletes_unlinked_unit_and_returns_to_list(admin_client, app):
    with app.app_context():
        unit = PhysicalUnit(label="Unlinked synthetic unit", quantity=1, unit="tube")
        db.session.add(unit)
        db.session.commit()
        unit_id = unit.id

    response = admin_client.post(
        f"/catalog/units/{unit_id}/delete",
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert response.request.path == "/catalog/units"
    assert "Unité physique supprimée." in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(PhysicalUnit, unit_id) is None
