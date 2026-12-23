import json
import uuid

import pytest
from openpyxl import Workbook

from app.agent_imports import normalize_catalog
from app.extensions import db
from app.models import CatalogEntry, ImportBatch
from app.schemas import CORRECTION_PROFILE, CORRECTION_SHEET

HEADERS = [
    "id",
    "entry_type",
    "name",
    "aliases",
    "category",
    "supplier",
    "supplier_ref",
    "manufacturer",
    "manufacturer_ref",
    "catalog_url",
    "benchling_url",
    "legacy_location",
    "notes",
    "attributes_json",
    "clear_fields",
    "clear_attributes",
]


def correction_workbook(path, rows, include_other_sheets=False):
    workbook = Workbook()
    ws = workbook.active
    ws.title = CORRECTION_SHEET
    ws.append(HEADERS)
    for row in rows:
        values = dict(row)
        if isinstance(values.get("attributes_json"), dict):
            values["attributes_json"] = json.dumps(values["attributes_json"])
        if isinstance(values.get("clear_fields"), list):
            values["clear_fields"] = ", ".join(values["clear_fields"])
        if isinstance(values.get("clear_attributes"), list):
            values["clear_attributes"] = ", ".join(values["clear_attributes"])
        ws.append([values.get(header, "") for header in HEADERS])
    if include_other_sheets:
        manual = workbook.create_sheet("À vérifier manuellement")
        manual.append(HEADERS)
        manual.append([str(uuid.uuid4()), "product", "Must not be imported"])
        workbook.create_sheet("Journal").append(["not an import row"])
    workbook.save(path)
    return path


def existing_entry(**values):
    entry = CatalogEntry(
        entry_type=values.pop("entry_type", "product"),
        name=values.pop("name", "Old name"),
        source_key=values.pop("source_key", "legacy:stable"),
        attributes=values.pop("attributes", {}),
        **values,
    )
    db.session.add(entry)
    db.session.commit()
    return entry


def confirm(admin_client, batch_id):
    return admin_client.post(f"/imports/{batch_id}/confirm", follow_redirects=True)


def review_action(admin_client, batch_id, row_id, action, data=None):
    return admin_client.post(
        f"/imports/{batch_id}/rows/{row_id}/review/{action}",
        data=data or {},
        follow_redirects=True,
    )


def test_correction_updates_uuid_preserves_blanks_source_key_and_explicit_clears(
    app, admin_client, batch_factory, tmp_path
):
    with app.app_context():
        entry = existing_entry(
            category="Kits",
            supplier="Supplier",
            supplier_ref="KEEP",
            notes="Obsolete note",
            attributes={"packaging": "old", "obsolete_attr": "remove", "source_orders": "CMD1"},
        )
        entry_id = entry.id
    path = correction_workbook(
        tmp_path / "correction.xlsx",
        [
            {
                "id": entry_id,
                "entry_type": "product",
                "name": "New name",
                "attributes_json": {"packaging": "new"},
                "clear_fields": ["notes"],
                "clear_attributes": ["obsolete_attr"],
            }
        ],
        include_other_sheets=True,
    )
    batch_id = batch_factory(CORRECTION_PROFILE, path, manual_review=True)
    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        assert len(batch.rows) == 1
        row = batch.rows[0]
        assert row.action == "update"
        assert row.target_id == entry_id
        assert row.source_key == "legacy:stable"
        assert row.review_status == "not_required"
        assert row.payload["correction_before"]["name"] == "Old name"
        assert row.payload["correction_patch"]["name"] == "New name"

    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    with app.app_context():
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        assert len(entries) == 1
        entry = db.session.get(CatalogEntry, entry_id)
        assert entry.name == "New name"
        assert entry.category == "Kits"
        assert entry.supplier == "Supplier"
        assert entry.supplier_ref == "KEEP"
        assert entry.notes == ""
        assert entry.source_key == "legacy:stable"
        assert entry.attributes == {"packaging": "new", "source_orders": "CMD1"}
        assert db.session.get(ImportBatch, batch_id).status == "confirmed"


@pytest.mark.parametrize("kind", ["missing", "unknown", "wrong_type", "duplicate"])
def test_invalid_or_ambiguous_uuid_never_creates(app, admin_client, batch_factory, tmp_path, kind):
    with app.app_context():
        entry = existing_entry(supplier_ref="KEEP")
        entry_id = entry.id
    target_id = {
        "missing": "",
        "unknown": str(uuid.uuid4()),
        "wrong_type": entry_id,
        "duplicate": entry_id,
    }[kind]
    row = {
        "id": target_id,
        "entry_type": "antibody" if kind == "wrong_type" else "product",
        "name": "Changed",
        "supplier_ref": "NEW",
    }
    rows = [row, dict(row)] if kind == "duplicate" else [row]
    path = correction_workbook(tmp_path / f"{kind}.xlsx", rows)
    batch_id = batch_factory(CORRECTION_PROFILE, path, manual_review=True)
    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        assert all(row.action == "conflict" for row in batch.rows)
        assert all(row.review_status == "pending" for row in batch.rows)

    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    with app.app_context():
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        assert len(entries) == 1
        assert entries[0].id == entry_id
        assert entries[0].name == "Old name"
        assert entries[0].supplier_ref == "KEEP"
        assert db.session.get(ImportBatch, batch_id).status == "pending"


def test_intended_target_is_not_its_own_duplicate(app, batch_factory, tmp_path):
    with app.app_context():
        entry = existing_entry(name="Same", supplier_ref="REF")
        entry_id = entry.id
    path = correction_workbook(
        tmp_path / "self.xlsx",
        [{"id": entry_id, "entry_type": "product", "name": "Same", "supplier_ref": "REF"}],
    )
    batch_id = batch_factory(CORRECTION_PROFILE, path, manual_review=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.action == "update"
        assert row.target_id == entry_id
        assert "possible_duplicate" not in row.review_reasons


def test_review_edit_preserves_target_and_ignores_target_id_form_injection(
    app, admin_client, batch_factory, tmp_path
):
    with app.app_context():
        entry = existing_entry(supplier_ref="")
        other = existing_entry(name="Other", source_key="legacy:other", supplier_ref="OTHER")
        entry_id = entry.id
        other_id = other.id
    path = correction_workbook(
        tmp_path / "edit.xlsx",
        [{"id": entry_id, "entry_type": "product", "name": "Old name"}],
    )
    batch_id = batch_factory(CORRECTION_PROFILE, path, manual_review=True)
    with app.app_context():
        row_id = db.session.get(ImportBatch, batch_id).rows[0].id

    response = review_action(
        admin_client,
        batch_id,
        row_id,
        "edit",
        {"name": "Edited", "supplier_ref": "NEW", "correction_target_id": other_id},
    )
    assert response.status_code == 200
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.action == "update"
        assert row.target_id == entry_id
        assert row.source_key == "legacy:stable"
        assert row.payload["data"]["correction_target_id"] == entry_id
        assert row.payload["data"]["name"] == "Edited"

    review_action(admin_client, batch_id, row_id, "validate")
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert db.session.get(CatalogEntry, entry_id).name == "Edited"
        assert db.session.get(CatalogEntry, entry_id).supplier_ref == "NEW"
        assert db.session.get(CatalogEntry, other_id).name == "Other"
        assert len(db.session.scalars(db.select(CatalogEntry)).all()) == 2


def test_duplicate_cannot_be_validated_as_distinct_or_split(
    app, admin_client, batch_factory, tmp_path
):
    with app.app_context():
        entry = existing_entry(name="Target", supplier_ref="SAME")
        other = existing_entry(name="Competitor", source_key="legacy:other", supplier_ref="SAME")
        entry_id = entry.id
        other_id = other.id
    path = correction_workbook(
        tmp_path / "duplicate-review.xlsx",
        [{"id": entry_id, "entry_type": "product", "name": "Target"}],
    )
    batch_id = batch_factory(CORRECTION_PROFILE, path, manual_review=True)
    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        row_id = batch.rows[0].id
        assert "possible_duplicate" in batch.rows[0].review_reasons

    response = review_action(
        admin_client,
        batch_id,
        row_id,
        "validate",
        {"resolution": "distinct", "confirm_distinct": "on", "target_id": other_id},
    )
    assert "Un doublon possible bloque cette correction par UUID" in response.get_data(as_text=True)
    response = review_action(
        admin_client,
        batch_id,
        row_id,
        "split",
        {"split_items": "A | REF-A\nB | REF-B"},
    )
    assert "La scission est désactivée pour les corrections par UUID" in response.get_data(
        as_text=True
    )
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        assert batch.status == "pending"
        assert len(batch.rows) == 1
        assert db.session.get(CatalogEntry, entry_id).name == "Target"
        assert len(db.session.scalars(db.select(CatalogEntry)).all()) == 2


@pytest.mark.parametrize("late_change", ["duplicate", "deleted", "source_key"])
def test_late_target_or_duplicate_change_blocks_confirmation(
    app, admin_client, batch_factory, tmp_path, late_change
):
    with app.app_context():
        entry = existing_entry(supplier_ref="OLD")
        entry_id = entry.id
    path = correction_workbook(
        tmp_path / f"late-{late_change}.xlsx",
        [
            {
                "id": entry_id,
                "entry_type": "product",
                "name": "New name",
                "supplier_ref": "NEW",
            }
        ],
    )
    batch_id = batch_factory(CORRECTION_PROFILE, path, manual_review=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.review_status == "not_required"
        target = db.session.get(CatalogEntry, entry_id)
        if late_change == "duplicate":
            db.session.add(
                CatalogEntry(
                    entry_type="product",
                    name="New name",
                    source_key="late:duplicate",
                    attributes={},
                )
            )
        elif late_change == "deleted":
            db.session.delete(target)
        else:
            target.source_key = "late:changed"
        db.session.commit()

    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).status == "pending"
        if late_change == "deleted":
            assert db.session.get(CatalogEntry, entry_id) is None
        else:
            assert db.session.get(CatalogEntry, entry_id).name == "Old name"
        assert (
            len(db.session.scalars(db.select(CatalogEntry)).all())
            == {
                "duplicate": 2,
                "deleted": 0,
                "source_key": 1,
            }[late_change]
        )


def test_non_plasmid_benchling_correction_is_a_conflict(app, admin_client, batch_factory, tmp_path):
    with app.app_context():
        entry = existing_entry()
        entry_id = entry.id
    path = correction_workbook(
        tmp_path / "benchling.xlsx",
        [
            {
                "id": entry_id,
                "entry_type": "product",
                "name": "Old name",
                "benchling_url": "https://benchling.com/example",
            }
        ],
    )
    batch_id = batch_factory(CORRECTION_PROFILE, path, manual_review=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.action == "conflict"
        assert "Benchling" in row.message
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert db.session.get(CatalogEntry, entry_id).benchling_url == ""
        assert db.session.get(ImportBatch, batch_id).status == "pending"


def test_benchling_validation_applies_to_forms_and_agent(admin_client, app):
    response = admin_client.post(
        "/catalog/new",
        data={
            "entry_type": "product",
            "name": "Product with sequence link",
            "benchling_url": "https://benchling.com/example",
        },
        follow_redirects=True,
    )
    assert "Un lien Benchling est réservé aux plasmides" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.scalars(db.select(CatalogEntry)).all() == []

    with pytest.raises(ValueError, match="Benchling"):
        normalize_catalog(
            {
                "entry_type": "product",
                "name": "Product",
                "benchling_url": "https://benchling.com/example",
            }
        )
    normalized = normalize_catalog(
        {
            "entry_type": "plasmid",
            "name": "Plasmid",
            "benchling_url": "https://benchling.com/example",
        }
    )
    assert normalized["benchling_url"] == "https://benchling.com/example"
