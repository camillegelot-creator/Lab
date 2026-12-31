import pytest

from app.extensions import db
from app.models import (
    AuditEvent,
    CatalogEntry,
    Order,
    OrderLine,
    PhysicalUnit,
    Protocol,
)


@pytest.fixture
def convertible_entry(app):
    with app.app_context():
        entry = CatalogEntry(
            entry_type="product",
            source_key="synthetic-source",
            name="Synthetic entry",
            category="Consommables",
            supplier="Synthetic supplier",
            supplier_ref="SYN-001",
            attributes={"packaging": "1 tube", "legacy_note": "audit"},
        )
        protocol = Protocol(title="Synthetic protocol", content="Content", version=1)
        entry.protocols.append(protocol)
        unit = PhysicalUnit(
            catalog_entry=entry,
            label="Synthetic unit",
            quantity=1,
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
            quantity="1",
        )
        db.session.add_all([entry, protocol, unit, order, line])
        db.session.commit()
        return {
            "entry_id": entry.id,
            "unit_id": unit.id,
            "order_id": order.id,
            "line_id": line.id,
            "protocol_id": protocol.id,
        }


def test_type_fixed_list_is_admin_only(admin_client, editor_client, convertible_entry):
    url = f"/catalog/{convertible_entry['entry_id']}/edit"
    admin = admin_client.get(url).get_data(as_text=True)
    assert '<select id="entry_type" name="entry_type">' in admin
    for entry_type in ("product", "antibody", "plasmid", "cell_line"):
        assert f'value="{entry_type}"' in admin
    assert 'name="confirm_type_change"' in admin
    assert "Le type se choisit dans cette liste fixe." in admin

    editor = editor_client.get(url).get_data(as_text=True)
    assert '<select id="entry_type" name="entry_type">' not in editor
    assert '<input type="hidden" name="entry_type" value="product">' in editor
    assert 'name="confirm_type_change"' not in editor


def test_type_change_requires_explicit_confirmation(admin_client, app, convertible_entry):
    entry_id = convertible_entry["entry_id"]
    response = admin_client.post(
        f"/catalog/{entry_id}/edit",
        data={"entry_type": "antibody", "name": "Synthetic entry"},
    )
    assert response.status_code == 200
    assert "Confirmez le changement de type avant d’enregistrer." in response.get_data(as_text=True)
    with app.app_context():
        entry = db.session.get(CatalogEntry, entry_id)
        assert entry.entry_type == "product"
        assert entry.attributes == {"packaging": "1 tube", "legacy_note": "audit"}
        assert (
            db.session.scalars(
                db.select(AuditEvent).where(AuditEvent.action == "catalog.type_change")
            ).all()
            == []
        )


def test_editor_cannot_bypass_type_confirmation(editor_client, app, convertible_entry):
    entry_id = convertible_entry["entry_id"]
    response = editor_client.post(
        f"/catalog/{entry_id}/edit",
        data={
            "entry_type": "antibody",
            "confirm_type_change": "1",
            "name": "Synthetic entry",
        },
    )
    assert response.status_code == 200
    assert "Seul un administrateur peut changer le type de fiche." in response.get_data(
        as_text=True
    )
    with app.app_context():
        assert db.session.get(CatalogEntry, entry_id).entry_type == "product"


def test_unknown_type_is_rejected(admin_client, app, convertible_entry):
    entry_id = convertible_entry["entry_id"]
    response = admin_client.post(
        f"/catalog/{entry_id}/edit",
        data={
            "entry_type": "unknown",
            "confirm_type_change": "1",
            "name": "Synthetic entry",
        },
    )
    assert response.status_code == 200
    assert "Type de fiche inconnu." in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(CatalogEntry, entry_id).entry_type == "product"


def test_admin_type_change_preserves_identity_relations_and_audit(
    admin_client, app, convertible_entry
):
    entry_id = convertible_entry["entry_id"]
    response = admin_client.post(
        f"/catalog/{entry_id}/edit",
        data={
            "entry_type": "antibody",
            "confirm_type_change": "1",
            "name": "Synthetic converted entry",
            "category": "Anticorps primaire",
            "supplier": "Synthetic supplier",
            "supplier_ref": "SYN-001",
            "target": "p53",
            "species": "Human",
            "reference_raw": "SYN-REF-001",
            "protocol_ids": [convertible_entry["protocol_id"]],
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert "Fiche mise à jour et type modifié." in response.get_data(as_text=True)

    with app.app_context():
        entry = db.session.get(CatalogEntry, entry_id)
        assert entry.entry_type == "antibody"
        assert entry.id == entry_id
        assert entry.source_key == "synthetic-source"
        assert entry.attributes["target"] == "p53"
        assert entry.attributes["species"] == "Human"
        assert "packaging" not in entry.attributes
        assert "legacy_note" not in entry.attributes
        assert (
            db.session.get(PhysicalUnit, convertible_entry["unit_id"]).catalog_entry_id == entry_id
        )
        assert db.session.get(OrderLine, convertible_entry["line_id"]).catalog_entry_id == entry_id
        assert [protocol.id for protocol in entry.protocols] == [convertible_entry["protocol_id"]]

        event = db.session.scalar(
            db.select(AuditEvent).where(AuditEvent.action == "catalog.type_change")
        )
        assert event.target_id == entry_id
        assert event.details["before"]["entry_type"] == "product"
        assert event.details["after"]["entry_type"] == "antibody"
        assert event.details["previous_attributes"] == {
            "packaging": "1 tube",
            "legacy_note": "audit",
        }


def test_type_change_still_enforces_plasmid_benchling_rule(admin_client, app):
    with app.app_context():
        entry = CatalogEntry(
            entry_type="plasmid",
            name="Synthetic plasmid",
            benchling_url="https://benchling.com/example",
            attributes={"bank_number": "1"},
        )
        db.session.add(entry)
        db.session.commit()
        entry_id = entry.id

    response = admin_client.post(
        f"/catalog/{entry_id}/edit",
        data={
            "entry_type": "product",
            "confirm_type_change": "1",
            "name": "Synthetic plasmid",
            "benchling_url": "https://benchling.com/example",
        },
    )
    assert response.status_code == 200
    assert "Un lien Benchling est réservé aux plasmides." in response.get_data(as_text=True)
    with app.app_context():
        entry = db.session.get(CatalogEntry, entry_id)
        assert entry.entry_type == "plasmid"
        assert entry.benchling_url == "https://benchling.com/example"
        assert entry.attributes == {"bank_number": "1"}
