from app.extensions import db
from app.models import CatalogEntry, PhysicalUnit, Protocol, StorageLocation


def test_admin_creates_and_searches_plasmid(admin_client, app):
    response = admin_client.post(
        "/catalog/new",
        data={
            "entry_type": "plasmid",
            "name": "pTest-GFP",
            "aliases": "pTest",
            "supplier": "VectorBuilder",
            "supplier_ref": "VB123",
            "benchling_url": "https://benchling.com/example",
            "bank_number": "742",
            "sequencing_status": "completed",
            "sequencing_provider": "Eurofins",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        entry = db.session.scalar(db.select(CatalogEntry).where(CatalogEntry.name == "pTest-GFP"))
        assert entry.entry_type == "plasmid"
        assert entry.attributes["sequencing_provider"] == "Eurofins"
        assert entry.benchling_url == "https://benchling.com/example"
    assert b"pTest-GFP" in admin_client.get("/?q=pTest").data


def test_search_finds_json_identifiers_in_catalog_dashboard_and_export(admin_client, app):
    with app.app_context():
        db.session.add_all(
            [
                CatalogEntry(
                    entry_type="cell_line",
                    name="Cell line target",
                    attributes={"legacy_id": "67"},
                ),
                CatalogEntry(
                    entry_type="plasmid",
                    name="Plasmid target",
                    attributes={"bank_number": "742"},
                ),
                CatalogEntry(entry_type="product", name="Unrelated", attributes={}),
            ]
        )
        db.session.commit()

    for url in ("/catalog?q=67", "/?q=67", "/catalog?q=6", "/?q=6"):
        response = admin_client.get(url)
        assert response.status_code == 200, url
        assert b"Cell line target" in response.data, url
        assert b"Unrelated" not in response.data, url
    for url in ("/catalog?q=742", "/?q=742"):
        response = admin_client.get(url)
        assert b"Plasmid target" in response.data, url
        assert b"Unrelated" not in response.data, url
    exported = admin_client.get("/exports/catalog.csv?q=67").get_data(as_text=True)
    assert "Cell line target" in exported
    assert "Unrelated" not in exported


def test_viewer_cannot_create_entry(viewer_client):
    response = viewer_client.post(
        "/catalog/new", data={"entry_type": "product", "name": "Forbidden"}
    )
    assert response.status_code == 403


def test_unit_position_and_location_are_editable(admin_client, app):
    with app.app_context():
        entry = CatalogEntry(entry_type="cell_line", name="Line1", attributes={})
        location = StorageLocation(name="Box1", location_type="box")
        db.session.add_all([entry, location])
        db.session.commit()
        entry_id = entry.id
        location_id = location.id
    response = admin_client.post(
        f"/catalog/{entry_id}/units/new",
        data={
            "catalog_entry_id": entry_id,
            "storage_location_id": location_id,
            "position": "B2",
            "quantity": 1,
            "unit": "tube",
            "status": "active",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        unit = db.session.scalar(db.select(PhysicalUnit))
        assert unit.position == "B2"
        assert unit.location_path.endswith("Box1 / B2")


def test_protocol_edit_preserves_previous_version(admin_client, app):
    with app.app_context():
        protocol = Protocol(title="Dilution", content="Version 1", version=1)
        db.session.add(protocol)
        db.session.commit()
        protocol_id = protocol.id
    response = admin_client.post(
        f"/protocols/{protocol_id}/edit",
        data={"title": "Dilution", "content": "Version 2"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        versions = db.session.scalars(
            db.select(Protocol).where(Protocol.title == "Dilution").order_by(Protocol.version)
        ).all()
        assert [item.version for item in versions] == [1, 2]
        assert versions[0].content == "Version 1"
        assert versions[1].content == "Version 2"


def test_catalog_export_excludes_admin_fields(admin_client):
    response = admin_client.get("/exports/catalog.csv")
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert "billing_address" not in text
    assert "shipping_address" not in text
    assert "reference_balance" not in text
