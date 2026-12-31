import pytest
from openpyxl import Workbook, load_workbook

from app.extensions import db
from app.import_service import classify_items
from app.importers import parse_import
from app.models import (
    CatalogEntry,
    GrantAccount,
    ImportBatch,
    Order,
    PhysicalUnit,
    Protocol,
    StorageLocation,
)
from app.utils import looks_like_multiple_products


def save_workbook(workbook, tmp_path, name="source.xlsx"):
    path = tmp_path / name
    workbook.save(path)
    return path


def product_workbook(path, notes="Keep", packaging="1 tube"):
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Produits CG"
    ws.cell(6, 2, "Kits et réactifs")
    ws.cell(6, 3, "Product A")
    ws.cell(6, 4, "REF1")
    ws.cell(6, 5, "Supplier")
    ws.cell(6, 6, "2026 CMD001")
    ws.cell(6, 8, packaging)
    ws.cell(6, 9, "https://example.com/product")
    ws.cell(6, 10, notes)
    workbook.save(path)
    return path


def confirm(admin_client, batch_id):
    return admin_client.post(f"/imports/{batch_id}/confirm", follow_redirects=True)


def test_product_import_is_idempotent_and_blank_cells_do_not_erase(
    app, admin_client, batch_factory, tmp_path
):
    first = product_workbook(tmp_path / "first.xlsx")
    first_batch = batch_factory("products_cg", first)
    response = confirm(admin_client, first_batch)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.scalar(db.select(CatalogEntry).where(CatalogEntry.name == "Product A"))
        assert db.session.get(ImportBatch, first_batch).status == "confirmed"

    second = product_workbook(tmp_path / "second.xlsx", notes="", packaging="2 tubes")
    second_batch = batch_factory("products_cg", second)
    response = confirm(admin_client, second_batch)
    assert response.status_code == 200
    with app.app_context():
        entries = db.session.scalars(
            db.select(CatalogEntry).where(CatalogEntry.name == "Product A")
        ).all()
        assert len(entries) == 1
        assert entries[0].notes == "Keep"
        assert entries[0].attributes["packaging"] == "2 tubes"


def test_duplicate_source_keys_in_one_batch_are_conflicts(
    app, admin_client, batch_factory, tmp_path
):
    path = tmp_path / "duplicates.xlsx"
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Produits CG"
    for row in (6, 7):
        ws.cell(row, 2, "Kits et réactifs")
        ws.cell(row, 3, "Product A")
        ws.cell(row, 4, "REF1")
        ws.cell(row, 5, "Supplier")
    workbook.save(path)

    batch_id = batch_factory("products_cg", path)
    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        assert [row.action for row in batch.rows] == ["conflict", "conflict"]
        assert all("dupliqué" in row.message for row in batch.rows)

    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(ImportBatch, batch_id).status == "confirmed"
        assert db.session.scalars(db.select(CatalogEntry)).all() == []


def test_ambiguous_catalog_match_is_a_conflict(app, batch_factory, tmp_path):
    with app.app_context():
        db.session.add_all(
            [
                CatalogEntry(entry_type="product", name="Same", supplier="Supplier", attributes={}),
                CatalogEntry(entry_type="product", name="Same", supplier="Supplier", attributes={}),
            ]
        )
        db.session.commit()
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Produits CG"
    ws.cell(6, 3, "Same")
    ws.cell(6, 5, "Supplier")
    path = save_workbook(workbook, tmp_path)
    with app.app_context():
        items, _ = parse_import("products_cg", path)
        classified = classify_items(items)
        assert classified[0]["action"] == "conflict"


def cell_line_workbook(path):
    workbook = Workbook()
    master = workbook.active
    master.title = "Cell lines"
    headers = [
        "#",
        "Name",
        "base cell type",
        "pop/clone",
        "notes",
        "Resistance",
        "verification",
        "origin & date",
        "Number of vials at -80",
        "Number of vials in Liquid Nitrogen",
    ]
    for column, header in enumerate(headers, 1):
        master.cell(1, column, header)
    master.append([1, "Line1", "Base", "pop", "Note", "Puro", "PCR", "CG 2026", 3, 1])
    master.append([2, "Line2", "Base", "clone", "", "", "", "", "", ""])

    boxes = workbook.create_sheet("-80°C")
    boxes.cell(3, 2, "BOITE n°1\nTest")
    boxes.cell(3, 8, 1)
    boxes.cell(3, 9, 1)
    boxes.cell(3, 10, "cloneX")
    boxes.cell(4, 4, "Line1")
    boxes.cell(4, 5, 1)
    boxes.cell(4, 6, "x3")

    media = workbook.create_sheet("Media")
    media.cell(4, 1, "Line1")
    media.cell(4, 2, "DMEM")
    media.cell(4, 3, "REF-MEDIUM")
    workbook.save(path)
    return path


def test_cell_line_grid_import_preserves_positions_and_review_flags(
    app, admin_client, batch_factory, tmp_path
):
    path = cell_line_workbook(tmp_path / "cells.xlsx")
    batch_id = batch_factory("cell_lines", path)
    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        assert batch.status == "confirmed", response.get_data(as_text=True)
        assert batch.warnings
        entry = db.session.scalar(db.select(CatalogEntry).where(CatalogEntry.name == "Line1"))
        assert entry.attributes["legacy_id"] == "1"
        units = db.session.scalars(db.select(PhysicalUnit)).all()
        by_position = {unit.position: unit for unit in units if unit.position}
        assert by_position["A1"].catalog_entry_id == entry.id
        assert by_position["A2"].catalog_entry_id == entry.id
        assert by_position["A3"].status == "needs_review"
        assert by_position["A3"].legacy_name == "cloneX"
        review_units = [unit for unit in units if not unit.position]
        assert any(unit.quantity == 1 and unit.status == "needs_review" for unit in review_units)
        assert db.session.scalar(db.select(StorageLocation).where(StorageLocation.format == "9x9"))
        assert entry.attributes["culture_medium"] == "DMEM"
        assert entry.attributes["culture_medium_ref"] == "REF-MEDIUM"
        assert "Référence : REF-MEDIUM" in entry.attributes["culture_notes"]
        assert (
            db.session.scalar(db.select(Protocol).where(Protocol.title == "Milieu — Line1"))
            is None
        )


def orders_workbook(path, expense_category="Fonctionnement"):
    workbook = Workbook()
    ws = workbook.active
    ws.title = "2026"
    headers = {
        1: "Commandé par",
        2: "Code Labo",
        4: "N° commande",
        5: "Fournisseur",
        6: "Budget",
        7: "Type de dépense",
        8: "Produits",
        9: "Prix",
        11: "Commandé le",
        12: "Reçu le",
        13: "Remarques",
    }
    for column, header in headers.items():
        ws.cell(1, column, header)
    values = {
        1: "CG",
        2: "CMD001",
        4: "ORDER1",
        5: "Supplier",
        6: "EDF",
        7: expense_category,
        8: "Product A\nProduct B",
        9: 125.5,
        11: "2026-01-15",
        12: "2026-01-20",
    }
    for column, value in values.items():
        ws.cell(2, column, value)
    ws.cell(3, 1, "CC")
    ws.cell(3, 2, "CMD002")
    ws.cell(3, 8, "Excluded product")
    workbook.save(path)
    return path


def test_orders_import_filters_cg_splits_products_and_links_grant(
    app, admin_client, batch_factory, tmp_path
):
    with app.app_context():
        db.session.add_all(
            [
                GrantAccount(name="EDF", code="EDF", allowed_categories=[]),
                CatalogEntry(entry_type="product", name="Product A", attributes={}),
            ]
        )
        db.session.commit()
    path = orders_workbook(tmp_path / "orders.xlsx")
    batch_id = batch_factory("orders_cg", path)
    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    with app.app_context():
        orders = db.session.scalars(db.select(Order)).all()
        assert len(orders) == 1
        order = orders[0]
        assert order.ordered_by == "CG"
        assert order.year == 2026
        assert len(order.lines) == 2
        lines = {line.product_name: line for line in order.lines}
        assert lines["Product A"].catalog_entry.name == "Product A"
        assert lines["Product B"].catalog_entry is None
        assert order.grant_account.code == "EDF"
        assert order.amount == 125.5

    second_batch = batch_factory("orders_cg", path)
    response = confirm(admin_client, second_batch)
    assert response.status_code == 200
    with app.app_context():
        assert len(db.session.scalars(db.select(Order)).all()) == 1


@pytest.mark.parametrize(
    ("source_category", "expected_category"),
    [
        ("Fonctionnement", "fonctionnement"),
        ("Mission", "missions"),
        ("Prestation", "prestations"),
    ],
)
def test_orders_import_reuses_source_expense_category(
    app, admin_client, batch_factory, tmp_path, source_category, expected_category
):
    path = orders_workbook(tmp_path / "category.xlsx", source_category)
    batch_id = batch_factory("orders_cg", path, manual_review=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.review_status == "not_required"
        assert row.payload["data"]["expense_category"] == expected_category
        assert row.payload["data"]["source_expense_category"] == source_category
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        order = db.session.scalar(db.select(Order))
        assert order.expense_category == expected_category


def test_unknown_expense_category_is_reviewed_and_can_be_corrected(
    app, admin_client, batch_factory, tmp_path
):
    path = orders_workbook(tmp_path / "category-unknown.xlsx", "Unknown")
    batch_id = batch_factory("orders_cg", path, manual_review=True)
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        row_id = row.id
        assert row.review_status == "pending"
        assert {"missing_expense_category", "invalid_expense_category"} <= set(row.review_reasons)
        assert row.payload["data"]["source_expense_category"] == "Unknown"
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert db.session.scalars(db.select(Order)).all() == []

    response = admin_client.post(
        f"/imports/{batch_id}/rows/{row_id}/review/edit",
        data={"expense_category": "missions", "order_lines": "Product A\nProduct B"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    with app.app_context():
        row = db.session.get(ImportBatch, batch_id).rows[0]
        assert row.payload["data"]["expense_category"] == "missions"
        assert row.payload["data"]["expense_category_error"] is False
        assert row.payload["data"]["source_expense_category"] == "Unknown"
    admin_client.post(f"/imports/{batch_id}/rows/{row_id}/review/validate")
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        order = db.session.scalar(db.select(Order))
        assert order.expense_category == "missions"


def test_conflicting_source_categories_require_review(tmp_path):
    path = orders_workbook(tmp_path / "category-conflict.xlsx", "Mission")
    workbook = load_workbook(path)
    ws = workbook["2026"]
    values = {
        1: "CG",
        2: "CMD001",
        4: "ORDER1",
        5: "Supplier",
        6: "EDF",
        7: "Prestation",
        8: "Product C",
    }
    for column, value in values.items():
        ws.cell(3, column, value)
    workbook.save(path)

    items, _ = parse_import("orders_cg", path)
    assert len(items) == 1
    data = items[0].data
    assert data["expense_category"] == ""
    assert data["expense_category_error"] is True
    assert data["source_expense_category"] == "Mission | Prestation"


def admin_orders_workbook(path):
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Feuille 1"
    ws.cell(4, 1, "Product A")
    ws.cell(4, 2, "https://example.com/product")
    ws.cell(4, 3, "Supplier")
    ws.cell(4, 4, "REF1")
    ws.cell(4, 5, "1 tube")
    ws.cell(4, 6, 100)
    ws.cell(4, 7, "Cam")
    ws.cell(4, 10, "Commandé")
    ws.cell(4, 11, "CEA\nVAT NUMBER : FR123\nSIRET : 12345")
    ws.cell(4, 12, "Shipping address")
    ws.cell(5, 1, "Excluded")
    ws.cell(5, 7, "Alice")
    workbook.save(path)
    return path


def test_order_admin_data_is_separate_and_restricted(
    app, admin_client, editor_client, batch_factory, tmp_path
):
    path = admin_orders_workbook(tmp_path / "admin.xlsx")
    batch_id = batch_factory("order_admin", path)
    response = confirm(admin_client, batch_id)
    assert response.status_code == 200
    with app.app_context():
        orders = db.session.scalars(db.select(Order)).all()
        assert len(orders) == 1
        order = orders[0]
        assert order.admin_info.billing_vat == "FR123"
        assert order.admin_info.billing_siret == "12345"
        order_id = order.id
    assert editor_client.get(f"/orders/{order_id}/admin").status_code == 403
    assert admin_client.get(f"/orders/{order_id}/admin").status_code == 200
    exported = admin_client.get("/exports/orders.csv").get_data(as_text=True)
    assert "Shipping address" not in exported
    assert "VAT NUMBER" not in exported


def test_editor_cannot_upload_sensitive_profile(editor_client):
    response = editor_client.post("/imports/new", data={"profile": "orders_cg"})
    assert response.status_code == 403


def test_multiple_product_detection_signals():
    combined = (
        "TBS 10X 1 L Sybr safe dna gel stain-400 µL Lipofectamine rnaimax "
        "transfection reage LIPOFECTAMINE LTX REAGENT WITH PLUS REAG"
    )
    assert looks_like_multiple_products(combined)
    terra = "Terra™ PCR Direct Polymerase Mix - Réactif Lipofectamine™ LTX avec réactif PLUS™ DMEM"
    assert looks_like_multiple_products(terra)
    assert not looks_like_multiple_products("Product A")
    assert not looks_like_multiple_products("TBS 10X 1 L")
    assert not looks_like_multiple_products("Lipofectamine LTX Reagent with PLUS Reagent")


def test_combined_product_name_is_a_conflict(app, admin_client, batch_factory, tmp_path):
    workbook = Workbook()
    ws = workbook.active
    ws.title = "Produits CG"
    ws.cell(6, 2, "Kits et réactifs")
    ws.cell(
        6,
        3,
        "TBS 10X 1 L Sybr safe dna gel stain-400 µL Lipofectamine rnaimax "
        "transfection reage LIPOFECTAMINE LTX REAGENT WITH PLUS REAG",
    )
    ws.cell(6, 4, "REF1")
    ws.cell(6, 5, "UGAP")
    path = save_workbook(workbook, tmp_path)
    batch_id = batch_factory("products_cg", path)
    with app.app_context():
        batch = db.session.get(ImportBatch, batch_id)
        assert [row.action for row in batch.rows] == ["conflict"]
        assert "un produit" in batch.rows[0].message
    assert confirm(admin_client, batch_id).status_code == 200
    with app.app_context():
        assert db.session.scalars(db.select(CatalogEntry)).all() == []
