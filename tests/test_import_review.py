import pytest
from openpyxl import Workbook

from app.extensions import db
from app.import_review import flag_row
from app.importers import hashed_key
from app.models import AuditEvent, CatalogEntry, ImportBatch, Order, User


def product_workbook(path, rows):
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Produits CG"
    for row_number, name, reference, supplier in rows:
        ws.cell(row_number, 2, "Kits et réactifs")
        ws.cell(row_number, 3, name)
        ws.cell(row_number, 4, reference)
        ws.cell(row_number, 5, supplier)
    workbook.save(path)
    return path


def order_admin_workbook(path):
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Feuille 1"
    ws.cell(4, 1, "Product A et Product B")
    ws.cell(4, 2, "https://example.com/combined")
    ws.cell(4, 3, "Supplier")
    ws.cell(4, 4, "REF-OLD")
    ws.cell(4, 5, "1 tube")
    ws.cell(4, 6, 100)
    ws.cell(4, 7, "Cam")
    ws.cell(4, 10, "Commandé")
    workbook.save(path)
    return path


def confirm(admin_client, batch_id):
    return admin_client.post(f"/imports/{batch_id}/confirm", follow_redirects=True)


def review_action(admin_client, batch_id, row_id, action, data=None):
    return admin_client.post(
        f"/imports/{batch_id}/rows/{row_id}/review/{action}",
        data=data or {},
        follow_redirects=True,
    )


def test_web_upload_uses_manual_review(app, admin_client, tmp_path):
    path = product_workbook(
        tmp_path / "web-upload.xlsx", [(6, "Product A et Product B", "", "Supplier")]
    )
    with path.open("rb") as handle:
        response = admin_client.post(
            "/imports/new",
            data={"profile": "products_cg", "file": (handle, "web-upload.xlsx")},
            content_type="multipart/form-data",
            follow_redirects=False,
        )
    assert response.status_code == 302
    batch_id = response.headers["Location"].rstrip("/").split("/")[-1]
    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        assert batch.filename == "web-upload.xlsx"
        assert batch.rows[0].review_status == "pending"
        assert batch.rows[0].source_sheet == "Produits CG"
        assert batch.rows[0].original_payload["data"]["name"] == "Product A et Product B"
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).status == "pending"
        assert db.session.scalars(db.select(CatalogEntry)).all() == []


def test_pending_review_preserves_provenance_and_blocks_writes(
    app, admin_client, editor_client, batch_factory, tmp_path
):
    label = "2 tubes Product A et Product B"
    path = product_workbook(tmp_path / "pending.xlsx", [(8, label, "", "Supplier")])
    batch_id = batch_factory("products_cg", path, manual_review=True)

    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        row = batch.rows[0]
        row_id = row.id
        assert row.review_status == "pending"
        assert {"missing_reference", "multiple_products", "quantity_in_name"} <= set(
            row.review_reasons
        )
        assert row.source_sheet == "Produits CG"
        assert row.row_number == 8
        assert row.original_display_name == label
        assert row.original_reference == ""
        assert row.original_payload["data"]["name"] == label

    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    assert "attente de vérification manuelle" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).status == "pending"
        assert db.session.scalars(db.select(CatalogEntry)).all() == []

    assert editor_client.get(f"/imports/{batch_id}/rows/{row_id}/review").status_code == 403
    response = admin_client.get(f"/imports/{batch_id}/rows/{row_id}/review")
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert "Produits CG" in text
    assert label in text
    assert "Données d’origine" in text

    response = review_action(
        admin_client, batch_id, row_id, "validate", {"review_note": "Label verified"}
    )
    assert response.status_code == 200
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.review_status == "approved"
        assert row.reviewed_by.email == "admin@example.org"
        assert row.review_note == "Label verified"
        event = db.session.scalar(
            db.select(AuditEvent).where(AuditEvent.action == "import.review.validate")
        )
        assert event.details["batch_id"] == batch_id
        assert event.details["row_number"] == 8
        assert event.details["source_sheet"] == "Produits CG"
        assert event.details["result"]["after"]["name"] == label

    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    with app.app_context():
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        assert [entry.name for entry in entries] == [label]
        assert db.session.get(ImportBatch, batch_id).status == "confirmed"


def test_edit_error_rolls_back_and_ignored_row_stays_ignored(
    app, admin_client, batch_factory, tmp_path
):
    path = product_workbook(tmp_path / "edit.xlsx", [(6, "Product A", "", "Supplier")])
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        row_id = db.session.get(ImportBatch, batch_id).rows[0].id

    response = review_action(
        admin_client,
        batch_id,
        row_id,
        "edit",
        {"name": "Changed", "catalog_url": "not-a-url"},
    )
    assert response.status_code == 200
    assert "URL invalide" in response.get_data(as_text=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.review_status == "pending"
        assert row.payload["data"]["name"] == "Product A"
        assert row.payload["data"]["catalog_url"] == ""
        assert (
            db.session.scalar(
                db.select(AuditEvent).where(AuditEvent.action == "import.review.edit")
            )
            is None
        )

    response = review_action(
        admin_client, batch_id, row_id, "ignore", {"review_note": "Ignore note"}
    )
    assert response.status_code == 200
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        admin = db.session.scalar(db.select(User).where(User.email == "admin@example.org"))
        assert row.review_status == "ignored"
        flag_row(row, admin.id, "Must not reopen")
        assert row.review_status == "ignored"
        assert row.review_note == "Ignore note"
        db.session.rollback()

    response = review_action(admin_client, batch_id, row_id, "flag")
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).rows[0].review_status == "ignored"
    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).status == "confirmed"
        assert db.session.scalars(db.select(CatalogEntry)).all() == []


def test_clean_exact_reimport_remains_idempotent(app, admin_client, batch_factory, tmp_path):
    path = product_workbook(tmp_path / "idempotent.xlsx", [(6, "Product A", "REF1", "Supplier")])
    first_batch = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        first_row = db.session.get(ImportBatch, first_batch).rows[0]
        assert first_row.review_status == "not_required"
        assert first_row.action == "create"
    assert confirm(admin_client, first_batch).status_code == 200

    second_batch = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        second_row = db.session.get(ImportBatch, second_batch).rows[0]
        assert second_row.review_status == "not_required"
        assert second_row.action == "update"
        assert second_row.target_id is not None
    assert confirm(admin_client, second_batch).status_code == 200
    with app.app_context():
        assert len(db.session.scalars(db.select(CatalogEntry)).all()) == 1
        assert db.session.get(ImportBatch, second_batch).status == "confirmed"


def test_duplicate_requires_explicit_link_and_audits_choice(
    app, admin_client, batch_factory, tmp_path
):
    with app.app_context():
        existing = CatalogEntry(
            entry_type="product",
            name="Product A",
            supplier="Supplier",
            supplier_ref="OLD",
            source_key="legacy:1",
            attributes={},
        )
        db.session.add(existing)
        db.session.commit()
        existing_id = existing.id
    path = product_workbook(tmp_path / "link.xlsx", [(6, "Product A", "REF1", "Supplier")])
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        row_id = row.id
        assert row.review_status == "pending"
        assert "possible_duplicate" in row.review_reasons

    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert len(db.session.scalars(db.select(CatalogEntry)).all()) == 1
        assert db.session.get(ImportBatch, batch_id).status == "pending"

    response = review_action(admin_client, batch_id, row_id, "validate")
    assert "Choisissez une liaison" in response.get_data(as_text=True)
    response = review_action(
        admin_client,
        batch_id,
        row_id,
        "validate",
        {"resolution": "link", "target_id": existing_id, "review_note": "Same product"},
    )
    assert response.status_code == 200
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.review_status == "approved"
        assert row.duplicate_resolution == "linked"
        assert row.target_id == existing_id
        event = db.session.scalar(
            db.select(AuditEvent).where(AuditEvent.action == "import.review.validate")
        )
        assert event.details["result"]["resolution"] == "linked"
        assert event.details["result"]["target_id"] == existing_id

    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        assert len(entries) == 1
        assert entries[0].id == existing_id
        assert entries[0].supplier_ref == "REF1"
        assert entries[0].source_key == "legacy:1"


def test_explicit_distinct_allows_intentional_duplicate(app, admin_client, batch_factory, tmp_path):
    with app.app_context():
        existing = CatalogEntry(
            entry_type="product",
            name="Product A",
            supplier="Supplier",
            supplier_ref="REF1",
            source_key="legacy:1",
            attributes={},
        )
        db.session.add(existing)
        db.session.commit()
    path = product_workbook(tmp_path / "distinct.xlsx", [(6, "Product A", "REF1", "Supplier")])
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        row_id = row.id
        assert row.action == "update"
        assert row.review_status == "pending"
        assert "possible_duplicate" in row.review_reasons

    response = review_action(
        admin_client,
        batch_id,
        row_id,
        "validate",
        {"resolution": "distinct", "confirm_distinct": "on"},
    )
    assert response.status_code == 200
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.action == "create"
        assert row.target_id is None
        assert row.duplicate_resolution == "distinct"
        assert row.approved_duplicate_ids
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        assert len(entries) == 2
        assert len({entry.source_key for entry in entries}) == 2


def test_new_duplicate_after_approval_blocks_confirmation(
    app, admin_client, batch_factory, tmp_path
):
    with app.app_context():
        existing = CatalogEntry(
            entry_type="product",
            name="Product A",
            supplier_ref="REF1",
            source_key="legacy:1",
            attributes={},
        )
        db.session.add(existing)
        db.session.commit()
    path = product_workbook(tmp_path / "late.xlsx", [(6, "Product A", "REF1", "Supplier")])
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        row_id = db.session.get(ImportBatch, batch_id).rows[0].id
    review_action(
        admin_client,
        batch_id,
        row_id,
        "validate",
        {"resolution": "distinct", "confirm_distinct": "on"},
    )
    with app.app_context():
        db.session.add(
            CatalogEntry(
                entry_type="product",
                name="Product A",
                supplier_ref="OTHER",
                source_key="late:1",
                attributes={},
            )
        )
        db.session.commit()

    response = confirm(admin_client, batch_id)
    assert "doublon possible est apparu" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).status == "pending"
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        assert len(entries) == 2
        assert {entry.source_key for entry in entries} == {"legacy:1", "late:1"}


def test_duplicate_rows_in_one_batch_require_resolution(app, admin_client, batch_factory, tmp_path):
    path = product_workbook(
        tmp_path / "batch-duplicates.xlsx",
        [(6, "Product A", "REF1", "Supplier"), (7, "Product A", "REF1", "Supplier")],
    )
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        rows = db.session.get(ImportBatch, batch_id).rows
        first_id, second_id = [row.id for row in rows]
        assert [row.action for row in rows] == ["conflict", "conflict"]
        assert all(row.review_status == "pending" for row in rows)
        assert all("possible_duplicate" in row.review_reasons for row in rows)

    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert db.session.scalars(db.select(CatalogEntry)).all() == []
        assert db.session.get(ImportBatch, batch_id).status == "pending"

    review_action(admin_client, batch_id, first_id, "ignore")
    review_action(admin_client, batch_id, second_id, "validate")
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        rows = db.session.get(ImportBatch, batch_id).rows
        assert rows[0].review_status == "ignored"
        assert rows[1].review_status == "approved"
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        assert len(entries) == 1
        assert entries[0].name == "Product A"


def test_catalog_split_creates_pending_rows_and_preserves_original(
    app, admin_client, batch_factory, tmp_path
):
    combined = "Product A et Product B"
    path = product_workbook(tmp_path / "split.xlsx", [(6, combined, "REF-COMBINED", "Supplier")])
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        original_id = db.session.get(ImportBatch, batch_id).rows[0].id

    response = review_action(
        admin_client,
        batch_id,
        original_id,
        "split",
        {
            "split_items": "Product A | REF-A | 1 tube\nProduct B | REF-B | 2 tubes",
            "review_note": "Two distinct products",
        },
    )
    assert response.status_code == 200
    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        assert len(batch.rows) == 3
        original = next(row for row in batch.rows if row.id == original_id)
        new_rows = [row for row in batch.rows if row.id != original_id]
        assert original.review_status == "ignored"
        assert all(row.review_status == "pending" for row in new_rows)
        assert all("manual_split" in row.review_reasons for row in new_rows)
        assert all(row.original_payload["data"]["name"] == combined for row in new_rows)
        assert all(row.original_reference == "REF-COMBINED" for row in new_rows)
        assert all(row.source_sheet == "Produits CG" for row in new_rows)
        assert len({row.source_key for row in new_rows}) == 2
        new_ids = [row.id for row in new_rows]
        event = db.session.scalar(
            db.select(AuditEvent).where(AuditEvent.action == "import.review.split")
        )
        assert event.details["result"]["new_row_ids"] == new_ids

    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert db.session.scalars(db.select(CatalogEntry)).all() == []
        assert db.session.get(ImportBatch, batch_id).status == "pending"

    for row_id in new_ids:
        response = review_action(admin_client, batch_id, row_id, "validate")
        assert response.status_code == 200
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        assert {entry.name for entry in entries} == {"Product A", "Product B"}
        assert all(entry.name != combined for entry in entries)


def test_order_split_clears_prices_and_preserves_provenance(
    app, admin_client, batch_factory, tmp_path
):
    path = order_admin_workbook(tmp_path / "order-split.xlsx")
    batch_id = batch_factory("order_admin", path, manual_review=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        row_id = row.id
        assert row.review_status == "pending"
        assert "multiple_products" in row.review_reasons
        assert row.original_payload["data"]["declared_total"] == "100"

    response = review_action(
        admin_client,
        batch_id,
        row_id,
        "split",
        {"split_items": "Product A | REF-A | 1\nProduct B | REF-B | 2"},
    )
    assert response.status_code == 200
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.review_status == "pending"
        assert row.original_display_name == "Product A et Product B"
        assert row.original_payload["data"]["lines"][0]["total_price"] == "100"
        assert row.payload["data"]["declared_total"] == ""
        assert len(row.payload["data"]["lines"]) == 2

    review_action(admin_client, batch_id, row_id, "validate")
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        orders = db.session.scalars(db.select(Order)).all()
        assert len(orders) == 1
        order = orders[0]
        assert order.declared_total is None
        assert len(order.lines) == 2
        assert {line.product_name for line in order.lines} == {"Product A", "Product B"}
        assert all(line.unit_price is None and line.total_price is None for line in order.lines)
        assert all(line.catalog_url == "" for line in order.lines)


@pytest.mark.parametrize(
    ("existing_name", "incoming_name", "existing_ref", "incoming_ref"),
    [
        ("Produit été", "produit ete", "OLD", "NEW"),
        ("Other", "Product A", "REF-1", "ref 1"),
    ],
)
def test_normalized_name_or_reference_is_a_duplicate(
    app,
    admin_client,
    batch_factory,
    tmp_path,
    existing_name,
    incoming_name,
    existing_ref,
    incoming_ref,
):
    with app.app_context():
        db.session.add(
            CatalogEntry(
                entry_type="product",
                name=existing_name,
                supplier="Supplier",
                supplier_ref=existing_ref,
                source_key="legacy:normalized",
                attributes={},
            )
        )
        db.session.commit()
    path = product_workbook(
        tmp_path / "normalized.xlsx", [(6, incoming_name, incoming_ref, "Supplier")]
    )
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.review_status == "pending"
        assert "possible_duplicate" in row.review_reasons
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).status == "pending"
        assert len(db.session.scalars(db.select(CatalogEntry)).all()) == 1


def test_normalized_duplicate_inside_one_batch_blocks_writes(
    app, admin_client, batch_factory, tmp_path
):
    path = product_workbook(
        tmp_path / "normalized-batch.xlsx",
        [(6, "Product A", "REF1", "Supplier"), (7, "product a", "REF2", "Supplier")],
    )
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        rows = db.session.get(ImportBatch, batch_id).rows
        assert [row.action for row in rows] == ["create", "create"]
        assert all(row.review_status == "pending" for row in rows)
        assert all("possible_duplicate" in row.review_reasons for row in rows)
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).status == "pending"
        assert db.session.scalars(db.select(CatalogEntry)).all() == []


def test_link_can_select_one_of_several_existing_entries(
    app, admin_client, batch_factory, tmp_path
):
    with app.app_context():
        first = CatalogEntry(
            entry_type="product",
            name="Product A",
            supplier_ref="OLD1",
            source_key="legacy:1",
            attributes={},
        )
        second = CatalogEntry(
            entry_type="product",
            name="Product A",
            supplier_ref="OLD2",
            source_key="legacy:2",
            attributes={},
        )
        db.session.add_all([first, second])
        db.session.commit()
        first_id, second_id = first.id, second.id
    path = product_workbook(tmp_path / "several.xlsx", [(6, "Product A", "REF1", "Supplier")])
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        row_id = db.session.get(ImportBatch, batch_id).rows[0].id

    response = review_action(
        admin_client,
        batch_id,
        row_id,
        "validate",
        {"resolution": "link", "target_id": first_id},
    )
    assert response.status_code == 200
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.duplicate_resolution == "linked"
        assert row.approved_duplicate_ids == [f"database:{second_id}"]
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        entries = {entry.id: entry for entry in db.session.scalars(db.select(CatalogEntry))}
        assert len(entries) == 2
        assert entries[first_id].supplier_ref == "REF1"
        assert entries[second_id].supplier_ref == "OLD2"


def test_link_to_deleted_entry_blocks_instead_of_creating(
    app, admin_client, batch_factory, tmp_path
):
    with app.app_context():
        existing = CatalogEntry(
            entry_type="product",
            name="Product A",
            supplier_ref="REF1",
            source_key="legacy:1",
            attributes={},
        )
        db.session.add(existing)
        db.session.commit()
        existing_id = existing.id
    path = product_workbook(tmp_path / "deleted.xlsx", [(6, "Product A", "REF1", "Supplier")])
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        row_id = db.session.get(ImportBatch, batch_id).rows[0].id
    review_action(
        admin_client,
        batch_id,
        row_id,
        "validate",
        {"resolution": "link", "target_id": existing_id},
    )
    with app.app_context():
        db.session.delete(db.session.get(CatalogEntry, existing_id))
        db.session.commit()

    response = confirm(admin_client, batch_id)
    assert "liaison à une fiche existante" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).status == "pending"
        assert db.session.scalars(db.select(CatalogEntry)).all() == []


def test_catalog_edit_preserves_original_and_review_screen_is_bilingual(
    app, admin_client, batch_factory, tmp_path
):
    path = product_workbook(tmp_path / "edit-success.xlsx", [(6, "Old Name", "", "Supplier")])
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        row_id = db.session.get(ImportBatch, batch_id).rows[0].id
    assert admin_client.post("/language", data={"locale": "en", "next": "/"}).status_code == 302
    response = admin_client.get(f"/imports/{batch_id}/rows/{row_id}/review")
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert "Import row review" in text
    assert "Original data" in text
    assert "Save changes" in text
    assert "Split row" in text

    response = review_action(
        admin_client,
        batch_id,
        row_id,
        "edit",
        {"name": "New Name", "supplier_ref": "REF1", "review_note": "Checked"},
    )
    assert "Changes saved" in response.get_data(as_text=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.review_status == "pending"
        assert "manual_edit" in row.review_reasons
        assert row.original_display_name == "Old Name"
        assert row.original_reference == ""
        assert row.payload["data"]["name"] == "New Name"
        assert row.payload["data"]["aliases"] == "Old Name"
        assert row.source_reference == "REF1"
        event = db.session.scalar(
            db.select(AuditEvent).where(AuditEvent.action == "import.review.edit")
        )
        assert event.details["result"]["before"]["data"]["name"] == "Old Name"
        assert event.details["result"]["after"]["data"]["name"] == "New Name"

    review_action(admin_client, batch_id, row_id, "validate")
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        entry = db.session.scalar(db.select(CatalogEntry))
        assert entry.name == "New Name"
        assert entry.aliases == "Old Name"
        assert entry.supplier_ref == "REF1"


def test_split_source_key_collision_requires_explicit_distinct(
    app, admin_client, batch_factory, tmp_path
):
    existing_key = hashed_key("products_cg", "Product A", "Supplier", "REF-A")
    with app.app_context():
        db.session.add(
            CatalogEntry(
                entry_type="product",
                name="Product A",
                supplier="Supplier",
                supplier_ref="REF-A",
                source_key=existing_key,
                attributes={},
            )
        )
        db.session.commit()
    path = product_workbook(
        tmp_path / "split-collision.xlsx",
        [(6, "Product A et Product B", "REF-COMBINED", "Supplier")],
    )
    batch_id = batch_factory("products_cg", path, manual_review=True)
    with app.app_context():
        original_id = db.session.get(ImportBatch, batch_id).rows[0].id
    review_action(
        admin_client,
        batch_id,
        original_id,
        "split",
        {"split_items": "Product A | REF-A | 1 tube\nProduct B | REF-B | 1 tube"},
    )
    with app.app_context():
        rows = db.session.get(ImportBatch, batch_id).rows
        first = next(row for row in rows if row.payload["data"].get("name") == "Product A")
        second = next(row for row in rows if row.payload["data"].get("name") == "Product B")
        first_id, second_id = first.id, second.id
        assert first.source_key == existing_key
        assert "possible_duplicate" in first.review_reasons

    review_action(
        admin_client,
        batch_id,
        first_id,
        "validate",
        {"resolution": "distinct", "confirm_distinct": "on"},
    )
    with app.app_context():
        first = db.session.get(ImportBatch, batch_id).rows
        first = next(row for row in first if row.id == first_id)
        assert first.action == "create"
        assert first.source_key != existing_key
        event = db.session.scalar(
            db.select(AuditEvent)
            .where(AuditEvent.action == "import.review.validate")
            .order_by(AuditEvent.id.desc())
        )
        assert event.details["result"]["source_key_before"] == existing_key
        assert event.details["result"]["source_key_after"] == first.source_key
    review_action(admin_client, batch_id, second_id, "validate")
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        entries = db.session.scalars(db.select(CatalogEntry)).all()
        assert len(entries) == 3
        assert len({entry.source_key for entry in entries}) == 3
        assert len([entry for entry in entries if entry.name == "Product A"]) == 2
