import hmac
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from ..agent_imports import AGENT_PROFILE, classify_agent_items, normalize_agent_items
from ..api_service import (
    canonical_hash,
    preview_digest,
    serialize_batch,
    serialize_catalog_entry,
    serialize_location,
    serialize_protocol,
    serialize_unit,
)
from ..extensions import db
from ..i18n import translate_text
from ..import_service import apply_batch
from ..models import (
    ApiIdempotencyKey,
    ApiToken,
    CatalogEntry,
    ImportBatch,
    ImportRow,
    PhysicalUnit,
    Protocol,
    StorageLocation,
    utcnow,
)
from ..openapi import OPENAPI_DOCUMENT
from ..schemas import ENTRY_TYPES
from ..tokens import hash_api_token
from ..utils import clean_text, record_audit

bp = Blueprint("api", __name__, url_prefix="/api/v1")


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@bp.errorhandler(ApiError)
def handle_api_error(error):
    db.session.rollback()
    return (
        jsonify({"error": {"code": error.code, "message": translate_text(error.message)}}),
        error.status,
    )


def api_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            header = request.headers.get("Authorization", "")
            scheme, _, raw_token = header.partition(" ")
            if scheme.lower() != "bearer" or not raw_token:
                raise ApiError(401, "authentication_required", "Jeton Bearer requis.")
            token = db.session.scalar(
                db.select(ApiToken).where(ApiToken.token_hash == hash_api_token(raw_token.strip()))
            )
            if token is None or not token.is_active:
                raise ApiError(401, "invalid_token", "Jeton invalide, expiré ou révoqué.")
            if roles and token.user.role not in roles:
                raise ApiError(403, "forbidden", "Rôle insuffisant pour cette opération.")
            g.api_token = token
            g.api_user = token.user
            token.last_used_at = utcnow()
            db.session.commit()
            return view(*args, **kwargs)

        return wrapped

    return decorator


def json_object():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError(400, "invalid_json", "Un objet JSON est requis.")
    return payload


def reject_unknown(payload, allowed):
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ApiError(
            400,
            "unknown_fields",
            f"Champs non autorisés : {', '.join(unknown)}.",
        )


def idempotency_key(payload):
    key = clean_text(payload.get("idempotency_key"))
    if not key or len(key) > 255:
        raise ApiError(
            400,
            "invalid_idempotency_key",
            "idempotency_key est obligatoire et limité à 255 caractères.",
        )
    return key


def existing_idempotency(user_id, operation, key, request_hash):
    record = db.session.scalar(
        db.select(ApiIdempotencyKey).where(
            ApiIdempotencyKey.user_id == user_id,
            ApiIdempotencyKey.operation == operation,
            ApiIdempotencyKey.key == key,
        )
    )
    if record and not hmac.compare_digest(record.request_hash, request_hash):
        raise ApiError(
            409,
            "idempotency_conflict",
            "Cette clé d’idempotence a déjà été utilisée avec un autre contenu.",
        )
    return record


def idempotent(operation, key, payload, callback):
    request_hash = canonical_hash(payload)
    existing = existing_idempotency(g.api_user.id, operation, key, request_hash)
    if existing:
        return jsonify(existing.response_body), existing.response_status
    try:
        status, body = callback()
        db.session.add(
            ApiIdempotencyKey(
                user_id=g.api_user.id,
                operation=operation,
                key=key,
                request_hash=request_hash,
                response_status=status,
                response_body=body,
            )
        )
        db.session.commit()
        return jsonify(body), status
    except IntegrityError as error:
        db.session.rollback()
        existing = existing_idempotency(g.api_user.id, operation, key, request_hash)
        if existing:
            return jsonify(existing.response_body), existing.response_status
        raise ApiError(
            409,
            "write_conflict",
            "Conflit d’unicité ; aucune écriture partielle n’a été conservée.",
        ) from error
    except Exception:
        db.session.rollback()
        raise


def query_limit():
    limit = request.args.get("limit", 20, type=int)
    if limit is None or not 1 <= limit <= 50:
        raise ApiError(400, "invalid_limit", "limit doit être compris entre 1 et 50.")
    return limit


def owned_agent_batch(batch_id):
    batch = db.session.get(ImportBatch, batch_id)
    if batch is None or batch.profile != AGENT_PROFILE:
        raise ApiError(404, "batch_not_found", "Prévisualisation agent introuvable.")
    if g.api_user.role != "admin" and batch.created_by_id != g.api_user.id:
        raise ApiError(403, "forbidden", "Ce lot appartient à un autre utilisateur.")
    return batch


@bp.get("/openapi.json")
def openapi():
    return jsonify(OPENAPI_DOCUMENT)


@bp.get("/catalog_entries")
@api_required("admin", "editor", "viewer")
def search_catalog_entries():
    query = clean_text(request.args.get("q"))
    entry_type = clean_text(request.args.get("entry_type"))
    if entry_type and entry_type not in ENTRY_TYPES:
        raise ApiError(400, "invalid_entry_type", "Type de fiche invalide.")
    statement = db.select(CatalogEntry)
    if entry_type:
        statement = statement.where(CatalogEntry.entry_type == entry_type)
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            or_(
                CatalogEntry.name.ilike(pattern),
                CatalogEntry.aliases.ilike(pattern),
                CatalogEntry.supplier.ilike(pattern),
                CatalogEntry.supplier_ref.ilike(pattern),
                CatalogEntry.manufacturer_ref.ilike(pattern),
            )
        )
    entries = db.session.scalars(statement.order_by(CatalogEntry.name).limit(query_limit())).all()
    return jsonify({"items": [serialize_catalog_entry(entry) for entry in entries]})


@bp.get("/protocols")
@api_required("admin", "editor", "viewer")
def search_protocols():
    query = clean_text(request.args.get("q"))
    statement = db.select(Protocol)
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            or_(Protocol.title.ilike(pattern), Protocol.content.ilike(pattern))
        )
    protocols = db.session.scalars(
        statement.order_by(Protocol.title, Protocol.version.desc()).limit(query_limit())
    ).all()
    return jsonify({"items": [serialize_protocol(protocol) for protocol in protocols]})


@bp.get("/storage_locations")
@api_required("admin", "editor", "viewer")
def search_storage_locations():
    query = clean_text(request.args.get("q"))
    statement = db.select(StorageLocation)
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            or_(
                StorageLocation.name.ilike(pattern),
                StorageLocation.notes.ilike(pattern),
            )
        )
    locations = db.session.scalars(
        statement.order_by(StorageLocation.name).limit(query_limit())
    ).all()
    return jsonify({"items": [serialize_location(location) for location in locations]})


@bp.get("/physical_units")
@api_required("admin", "editor", "viewer")
def search_physical_units():
    query = clean_text(request.args.get("q"))
    entry_id = clean_text(request.args.get("entry_id"))
    statement = (
        db.select(PhysicalUnit)
        .outerjoin(CatalogEntry, PhysicalUnit.catalog_entry_id == CatalogEntry.id)
        .where(
            or_(
                PhysicalUnit.catalog_entry_id.is_(None),
                CatalogEntry.entry_type == "cell_line",
            )
        )
    )
    if entry_id:
        statement = statement.where(PhysicalUnit.catalog_entry_id == entry_id)
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            or_(
                PhysicalUnit.label.ilike(pattern),
                PhysicalUnit.legacy_name.ilike(pattern),
                PhysicalUnit.lot.ilike(pattern),
                PhysicalUnit.legacy_location.ilike(pattern),
            )
        )
    units = db.session.scalars(
        statement.order_by(PhysicalUnit.updated_at.desc()).limit(query_limit())
    ).all()
    return jsonify({"items": [serialize_unit(unit) for unit in units]})


@bp.post("/agent/imports/preview")
@api_required("admin", "editor")
def preview_agent_import():
    payload = json_object()
    reject_unknown(payload, {"idempotency_key", "items"})
    key = idempotency_key(payload)
    raw_items = payload.get("items")

    def create_preview():
        try:
            items = normalize_agent_items(raw_items)
            classified = classify_agent_items(items)
        except ValueError as error:
            raise ApiError(400, "invalid_items", str(error)) from error
        batch = ImportBatch(
            filename="Prévisualisation agent",
            profile=AGENT_PROFILE,
            file_path="",
            warnings=[],
            created_by_id=g.api_user.id,
        )
        db.session.add(batch)
        db.session.flush()
        for row in classified:
            db.session.add(ImportRow(batch=batch, **row))
        db.session.flush()
        record_audit(
            "api.import.preview",
            "import_batch",
            batch.id,
            {"row_count": len(classified)},
            user_id=g.api_user.id,
        )
        return 201, serialize_batch(batch)

    return idempotent("agent.preview", key, {"items": raw_items}, create_preview)


@bp.get("/agent/imports/<batch_id>")
@api_required("admin", "editor")
def get_agent_import(batch_id):
    return jsonify(serialize_batch(owned_agent_batch(batch_id)))


@bp.post("/agent/imports/confirm")
@api_required("admin", "editor")
def confirm_agent_import():
    payload = json_object()
    reject_unknown(
        payload,
        {"batch_id", "preview_digest", "approve", "allow_conflicts", "idempotency_key"},
    )
    key = idempotency_key(payload)
    batch_id = clean_text(payload.get("batch_id"))
    expected_digest = clean_text(payload.get("preview_digest"))
    request_payload = {
        "batch_id": batch_id,
        "preview_digest": expected_digest,
        "approve": payload.get("approve"),
        "allow_conflicts": payload.get("allow_conflicts", False),
    }

    def confirm():
        batch = owned_agent_batch(batch_id)
        if payload.get("approve") is not True:
            raise ApiError(
                400,
                "approval_required",
                "approve doit valoir true après validation humaine explicite.",
            )
        if not hmac.compare_digest(expected_digest, preview_digest(batch)):
            raise ApiError(
                409,
                "preview_changed",
                "Le condensat ne correspond pas à la prévisualisation relue.",
            )
        if batch.status == "confirmed":
            return 200, serialize_batch(batch)
        if batch.status != "pending":
            raise ApiError(
                409,
                "batch_not_pending",
                f"Ce lot est déjà dans l’état {batch.status}.",
            )
        has_conflicts = any(row.action == "conflict" for row in batch.rows)
        if has_conflicts and payload.get("allow_conflicts") is not True:
            raise ApiError(
                409,
                "conflicts_require_approval",
                "Des conflits existent ; une approbation explicite allow_conflicts est requise.",
            )
        try:
            apply_batch(batch, actor_id=g.api_user.id)
            record_audit(
                "api.import.confirm",
                "import_batch",
                batch.id,
                {
                    "summary": batch.summary,
                    "allow_conflicts": has_conflicts,
                },
                user_id=g.api_user.id,
            )
            db.session.flush()
        except Exception as error:
            db.session.rollback()
            batch = db.session.get(ImportBatch, batch_id)
            batch.status = "failed"
            record_audit(
                "api.import.failed",
                "import_batch",
                batch.id,
                {"error_type": type(error).__name__},
                user_id=g.api_user.id,
            )
            db.session.commit()
            current_app.logger.exception("Échec de confirmation du lot agent %s", batch_id)
            raise ApiError(
                409,
                "import_failed",
                "Import annulé sans écriture partielle ; créer une nouvelle prévisualisation.",
            ) from error
        return 200, serialize_batch(batch)

    return idempotent("agent.confirm", key, request_payload, confirm)
