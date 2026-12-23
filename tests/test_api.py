import re

from app.extensions import db
from app.models import (
    ApiIdempotencyKey,
    ApiToken,
    AuditEvent,
    CatalogEntry,
    ImportBatch,
    PhysicalUnit,
    Protocol,
    StorageLocation,
    User,
)


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def product_item(name="Product A", source_key=None, **values):
    data = {"entry_type": "product", "name": name, "attributes": {}}
    data.update(values)
    item = {"target_type": "catalog_entry", "data": data}
    if source_key:
        item["source_key"] = source_key
    return item


def preview(client, token, items, key="preview-1"):
    return client.post(
        "/api/v1/agent/imports/preview",
        json={"idempotency_key": key, "items": items},
        headers=auth(token),
    )


def confirm(
    client,
    token,
    batch,
    key="confirm-1",
    approve=True,
    allow_conflicts=None,
    digest=None,
):
    payload = {
        "batch_id": batch["id"],
        "preview_digest": digest or batch["preview_digest"],
        "approve": approve,
        "idempotency_key": key,
    }
    if allow_conflicts is not None:
        payload["allow_conflicts"] = allow_conflicts
    return client.post("/api/v1/agent/imports/confirm", json=payload, headers=auth(token))


def test_openapi_31_has_only_scoped_agent_operations(client):
    response = client.get("/api/v1/openapi.json")
    assert response.status_code == 200
    document = response.get_json()
    assert document["openapi"] == "3.1.0"
    operations = {
        operation["operationId"]
        for path in document["paths"].values()
        for operation in path.values()
    }
    assert operations == {
        "search_catalog_entries",
        "search_protocols",
        "search_storage_locations",
        "search_physical_units",
        "preview_agent_import",
        "get_agent_import",
        "confirm_agent_import",
    }
    assert not any("order" in path or "grant" in path for path in document["paths"])


def test_openapi_local_references_resolve(client):
    document = client.get("/api/v1/openapi.json").get_json()
    references = []

    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "$ref":
                    references.append(item)
                else:
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(document)
    assert references
    for reference in references:
        assert reference.startswith("#/")
        target = document
        for part in reference[2:].split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
    assert "#/components/responses/Unauthorized" in references


def test_api_requires_a_valid_token_and_checks_roles(client, editor_token, viewer_token):
    assert client.get("/api/v1/catalog_entries").status_code == 401
    assert client.get("/api/v1/catalog_entries", headers=auth("wrong")).status_code == 401
    assert client.get("/api/v1/catalog_entries", headers=auth(viewer_token)).status_code == 200
    response = preview(client, viewer_token, [product_item()])
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "forbidden"
    assert preview(client, editor_token, [product_item()]).status_code == 201


def test_token_page_shows_secret_once_hashes_and_revokes(app, client, editor_client):
    assert editor_client.get("/account/api-tokens").status_code == 200
    response = editor_client.post(
        "/account/api-tokens",
        data={"name": "Agent Alice", "expires_days": 30},
    )
    assert response.status_code == 201
    match = re.search(r'id="new-api-token">([^<]+)</code>', response.get_data(as_text=True))
    assert match
    raw_token = match.group(1)
    with app.app_context():
        token = db.session.scalar(db.select(ApiToken))
        assert token.token_hash != raw_token
        assert raw_token not in token.token_hash
        assert token.token_prefix == raw_token[:12]
        token_id = token.id
    assert client.get("/api/v1/catalog_entries", headers=auth(raw_token)).status_code == 200
    response = editor_client.post(f"/account/api-tokens/{token_id}/revoke")
    assert response.status_code == 302
    assert client.get("/api/v1/catalog_entries", headers=auth(raw_token)).status_code == 401
    assert editor_client.get("/account/api-tokens").get_data(as_text=True).find(raw_token) == -1


def test_user_cannot_revoke_another_users_token(
    app, client, editor_client, editor_token, admin_token
):
    with app.app_context():
        admin = db.session.scalar(db.select(User).where(User.email == "admin@example.org"))
        admin_token_id = admin.api_tokens[0].id
    response = editor_client.post(f"/account/api-tokens/{admin_token_id}/revoke")
    assert response.status_code == 404
    assert client.get("/api/v1/catalog_entries", headers=auth(admin_token)).status_code == 200
    assert client.get("/api/v1/catalog_entries", headers=auth(editor_token)).status_code == 200


def test_deactivated_user_token_is_rejected(app, client, editor_token):
    with app.app_context():
        user = db.session.scalar(db.select(User).where(User.email == "editor@example.org"))
        user.active = False
        db.session.commit()
    response = client.get("/api/v1/catalog_entries", headers=auth(editor_token))
    assert response.status_code == 401


def test_preview_is_not_a_business_write_and_confirm_audits_actor(app, client, editor_token):
    response = preview(client, editor_token, [product_item(notes="Synthetic")])
    assert response.status_code == 201
    batch = response.get_json()
    assert batch["status"] == "pending"
    assert batch["rows"][0]["action"] == "create"
    with app.app_context():
        assert db.session.scalars(db.select(CatalogEntry)).all() == []
    denied = confirm(client, editor_token, batch, approve=False)
    assert denied.status_code == 400
    with app.app_context():
        assert db.session.scalars(db.select(CatalogEntry)).all() == []
    response = confirm(client, editor_token, batch)
    assert response.status_code == 200, response.get_data(as_text=True)
    with app.app_context():
        entry = db.session.scalar(db.select(CatalogEntry))
        editor = db.session.scalar(db.select(User).where(User.email == "editor@example.org"))
        assert entry.name == "Product A"
        assert entry.created_by_id == editor.id
        event = db.session.scalar(
            db.select(AuditEvent).where(AuditEvent.action == "api.import.confirm")
        )
        assert event.user_id == editor.id


def test_preview_idempotency_replays_and_rejects_changed_payload(app, client, editor_token):
    first = preview(client, editor_token, [product_item()], key="same-preview")
    second = preview(client, editor_token, [product_item()], key="same-preview")
    assert first.status_code == second.status_code == 201
    assert first.get_json()["id"] == second.get_json()["id"]
    changed = preview(
        client,
        editor_token,
        [product_item(name="Different")],
        key="same-preview",
    )
    assert changed.status_code == 409
    assert changed.get_json()["error"]["code"] == "idempotency_conflict"
    with app.app_context():
        assert len(db.session.scalars(db.select(ImportBatch)).all()) == 1


def test_confirm_idempotency_prevents_duplicate_writes_and_audits(app, client, editor_token):
    batch = preview(client, editor_token, [product_item()]).get_json()
    first = confirm(client, editor_token, batch, key="same-confirm")
    second = confirm(client, editor_token, batch, key="same-confirm")
    assert first.status_code == second.status_code == 200
    assert first.get_json() == second.get_json()
    third = confirm(client, editor_token, batch, key="different-confirm")
    assert third.status_code == 200
    with app.app_context():
        assert len(db.session.scalars(db.select(CatalogEntry)).all()) == 1
        assert (
            len(
                db.session.scalars(
                    db.select(AuditEvent).where(AuditEvent.action == "api.import.confirm")
                ).all()
            )
            == 1
        )
        assert len(db.session.scalars(db.select(ApiIdempotencyKey)).all()) == 3


def test_editor_cannot_read_or_confirm_another_users_batch(client, admin_token, editor_token):
    batch = preview(client, admin_token, [product_item()]).get_json()
    response = client.get(f"/api/v1/agent/imports/{batch['id']}", headers=auth(editor_token))
    assert response.status_code == 403
    response = confirm(client, editor_token, batch)
    assert response.status_code == 403
    response = client.get(f"/api/v1/agent/imports/{batch['id']}", headers=auth(admin_token))
    assert response.status_code == 200


def test_blank_update_preserves_values_and_existing_source_key(app, client, editor_token):
    with app.app_context():
        db.session.add(
            CatalogEntry(
                entry_type="product",
                name="Product A",
                source_key="stable-key",
                notes="Keep",
                supplier="Old",
                attributes={"packaging": "1 tube"},
            )
        )
        db.session.commit()
    item = product_item(
        source_key="stable-key",
        notes="",
        supplier="New",
        attributes={"packaging": ""},
    )
    batch = preview(client, editor_token, [item]).get_json()
    assert batch["rows"][0]["action"] == "update"
    response = confirm(client, editor_token, batch)
    assert response.status_code == 200
    with app.app_context():
        entry = db.session.scalar(db.select(CatalogEntry))
        assert entry.notes == "Keep"
        assert entry.supplier == "New"
        assert entry.attributes["packaging"] == "1 tube"
        assert entry.source_key == "stable-key"


def test_ambiguous_match_requires_explicit_conflict_approval(app, client, editor_token):
    with app.app_context():
        db.session.add_all(
            [
                CatalogEntry(entry_type="product", name="Same", attributes={}),
                CatalogEntry(entry_type="product", name="Same", attributes={}),
            ]
        )
        db.session.commit()
    batch = preview(client, editor_token, [product_item(name="Same")]).get_json()
    assert batch["rows"][0]["action"] == "conflict"
    denied = confirm(client, editor_token, batch, key="confirm-denied")
    assert denied.status_code == 409
    assert denied.get_json()["error"]["code"] == "conflicts_require_approval"
    response = confirm(
        client,
        editor_token,
        batch,
        key="confirm-allowed",
        allow_conflicts=True,
    )
    assert response.status_code == 200
    with app.app_context():
        assert len(db.session.scalars(db.select(CatalogEntry)).all()) == 2


def test_duplicate_source_keys_are_all_conflicts(app, client, editor_token):
    items = [
        product_item(name="One", source_key="duplicate"),
        product_item(name="Two", source_key="duplicate"),
    ]
    batch = preview(client, editor_token, items).get_json()
    assert [row["action"] for row in batch["rows"]] == ["conflict", "conflict"]
    response = confirm(client, editor_token, batch, allow_conflicts=True)
    assert response.status_code == 200
    with app.app_context():
        assert db.session.scalars(db.select(CatalogEntry)).all() == []


def test_sensitive_or_unknown_agent_fields_are_rejected(app, client, editor_token):
    sequencing = product_item(
        name="Plasmid",
        entry_type="plasmid",
        attributes={"sequencing_provider": "Eurofins"},
    )
    response = preview(client, editor_token, [sequencing], key="sequencing")
    assert response.status_code == 400
    order = {"target_type": "order", "data": {"ordered_by": "CG"}}
    response = preview(client, editor_token, [order], key="order")
    assert response.status_code == 400
    source_orders = product_item(attributes={"source_orders": "CMD001"})
    response = preview(client, editor_token, [source_orders], key="orders")
    assert response.status_code == 400
    with app.app_context():
        assert db.session.scalars(db.select(ImportBatch)).all() == []


def test_catalog_search_filters_order_and_sequencing_attributes(app, client, viewer_token):
    with app.app_context():
        db.session.add_all(
            [
                CatalogEntry(
                    entry_type="product",
                    name="Product",
                    attributes={
                        "packaging": "1 tube",
                        "source_orders": "CMD001",
                        "last_order": "2026-01-01",
                    },
                ),
                CatalogEntry(
                    entry_type="plasmid",
                    name="Plasmid",
                    attributes={
                        "bank_number": "42",
                        "sequencing_provider": "Eurofins",
                        "sequencing_result_url": "https://example.com/result",
                    },
                ),
            ]
        )
        db.session.commit()
    response = client.get("/api/v1/catalog_entries", headers=auth(viewer_token))
    items = response.get_json()["items"]
    product = next(item for item in items if item["name"] == "Product")
    plasmid = next(item for item in items if item["name"] == "Plasmid")
    assert product["attributes"] == {"packaging": "1 tube"}
    assert plasmid["attributes"] == {"bank_number": "42"}


def test_protocol_agent_creates_next_version_after_approval(app, client, editor_token):
    with app.app_context():
        entry = CatalogEntry(entry_type="product", name="Product", attributes={})
        protocol = Protocol(title="Prep", content="Old", version=1)
        db.session.add_all([entry, protocol])
        db.session.commit()
        entry_id = entry.id
    item = {
        "target_type": "protocol",
        "data": {"title": "Prep", "content": "New", "entry_ids": [entry_id]},
    }
    batch = preview(client, editor_token, [item]).get_json()
    assert batch["rows"][0]["action"] == "create"
    assert batch["rows"][0]["data"]["version"] == 2
    with app.app_context():
        assert len(db.session.scalars(db.select(Protocol)).all()) == 1
    response = confirm(client, editor_token, batch)
    assert response.status_code == 200, response.get_data(as_text=True)
    with app.app_context():
        protocols = db.session.scalars(db.select(Protocol).order_by(Protocol.version)).all()
        assert [protocol.version for protocol in protocols] == [1, 2]
        assert protocols[1].content == "New"
        assert protocols[1].entries[0].id == entry_id


def test_protocol_version_race_rolls_back_and_marks_batch_failed(app, client, editor_token):
    batch = preview(
        client,
        editor_token,
        [{"target_type": "protocol", "data": {"title": "Prep", "content": "New"}}],
    ).get_json()
    assert batch["rows"][0]["data"]["version"] == 1
    with app.app_context():
        db.session.add(Protocol(title="Prep", content="Concurrent", version=1))
        db.session.commit()
    response = confirm(client, editor_token, batch)
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "import_failed"
    with app.app_context():
        assert db.session.get(ImportBatch, batch["id"]).status == "failed"
        protocols = db.session.scalars(db.select(Protocol)).all()
        assert len(protocols) == 1
        assert protocols[0].content == "Concurrent"


def test_cell_line_unit_uses_stable_ids_and_product_unit_is_deferred(app, client, editor_token):
    with app.app_context():
        cell = CatalogEntry(entry_type="cell_line", name="Line", attributes={})
        product = CatalogEntry(entry_type="product", name="Product", attributes={})
        location = StorageLocation(name="Box", location_type="box")
        db.session.add_all([cell, product, location])
        db.session.commit()
        ids = {"cell": cell.id, "product": product.id, "location": location.id}
    unit = {
        "target_type": "physical_unit",
        "data": {
            "catalog_entry_id": ids["cell"],
            "storage_location_id": ids["location"],
            "position": "A1",
            "quantity": 2,
        },
    }
    batch = preview(client, editor_token, [unit], key="cell-unit").get_json()
    assert batch["rows"][0]["action"] == "create"
    assert confirm(client, editor_token, batch, key="confirm-cell").status_code == 200
    product_unit = {
        "target_type": "physical_unit",
        "data": {"catalog_entry_id": ids["product"], "position": "A1"},
    }
    batch = preview(client, editor_token, [product_unit], key="product-unit").get_json()
    assert batch["rows"][0]["action"] == "conflict"
    assert (
        confirm(
            client,
            editor_token,
            batch,
            key="confirm-product",
            allow_conflicts=True,
        ).status_code
        == 200
    )
    with app.app_context():
        units = db.session.scalars(db.select(PhysicalUnit)).all()
        assert len(units) == 1
        assert units[0].catalog_entry_id == ids["cell"]
        assert units[0].storage_location_id == ids["location"]
        assert units[0].quantity == 2


def test_storage_location_cycle_is_a_conflict(app, client, editor_token):
    with app.app_context():
        parent = StorageLocation(name="Parent", source_key="parent", location_type="box")
        db.session.add(parent)
        db.session.flush()
        child = StorageLocation(
            name="Child",
            source_key="child",
            location_type="rack",
            parent=parent,
        )
        db.session.add(child)
        db.session.commit()
        child_id = child.id
    item = {
        "target_type": "storage_location",
        "source_key": "parent",
        "data": {"name": "Parent", "location_type": "box", "parent_id": child_id},
    }
    batch = preview(client, editor_token, [item]).get_json()
    assert batch["rows"][0]["action"] == "conflict"
    assert "boucle" in batch["rows"][0]["message"]
