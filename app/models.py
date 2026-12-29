import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def uuid_str():
    return str(uuid.uuid4())


def utcnow():
    return datetime.now(UTC).replace(tzinfo=None)


protocol_entries = db.Table(
    "protocol_entries",
    db.Column("protocol_id", db.String(36), db.ForeignKey("protocols.id"), primary_key=True),
    db.Column(
        "catalog_entry_id",
        db.String(36),
        db.ForeignKey("catalog_entries.id"),
        primary_key=True,
    ),
)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="viewer")
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    api_tokens = db.relationship("ApiToken", back_populates="user", cascade="all, delete-orphan")
    api_idempotency_keys = db.relationship(
        "ApiIdempotencyKey", back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def is_active(self):
        return self.active

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Suggestion(db.Model):
    __tablename__ = "suggestions"

    id = db.Column(db.Integer, primary_key=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    author = db.relationship("User", foreign_keys=[author_id])


class ApiToken(db.Model):
    __tablename__ = "api_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    token_prefix = db.Column(db.String(20), nullable=False)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_used_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    revoked_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User", back_populates="api_tokens")

    @property
    def is_active(self):
        return bool(self.user.active and self.revoked_at is None and self.expires_at > utcnow())


class ApiIdempotencyKey(db.Model):
    __tablename__ = "api_idempotency_keys"
    __table_args__ = (
        db.UniqueConstraint(
            "user_id", "operation", "key", name="uq_api_idempotency_user_operation_key"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    operation = db.Column(db.String(50), nullable=False)
    key = db.Column(db.String(255), nullable=False)
    request_hash = db.Column(db.String(64), nullable=False)
    response_status = db.Column(db.Integer, nullable=False)
    response_body = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="api_idempotency_keys")


class CatalogEntry(db.Model):
    __tablename__ = "catalog_entries"

    id = db.Column(db.String(36), primary_key=True, default=uuid_str)
    source_key = db.Column(db.String(255), unique=True, nullable=True, index=True)
    entry_type = db.Column(db.String(32), nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False, index=True)
    aliases = db.Column(db.Text, nullable=False, default="")
    category = db.Column(db.String(120), nullable=False, default="")
    supplier = db.Column(db.String(255), nullable=False, default="")
    supplier_ref = db.Column(db.String(255), nullable=False, default="")
    manufacturer = db.Column(db.String(255), nullable=False, default="")
    manufacturer_ref = db.Column(db.String(255), nullable=False, default="")
    catalog_url = db.Column(db.Text, nullable=False, default="")
    benchling_url = db.Column(db.Text, nullable=False, default="")
    legacy_location = db.Column(db.String(255), nullable=False, default="")
    notes = db.Column(db.Text, nullable=False, default="")
    attributes = db.Column(db.JSON, nullable=False, default=dict)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    created_by = db.relationship("User", foreign_keys=[created_by_id])
    units = db.relationship(
        "PhysicalUnit", back_populates="catalog_entry", cascade="all, delete-orphan"
    )
    order_lines = db.relationship("OrderLine", back_populates="catalog_entry")
    protocols = db.relationship("Protocol", secondary=protocol_entries, back_populates="entries")
    tags = db.relationship(
        "CatalogTag",
        back_populates="catalog_entry",
        cascade="all, delete-orphan",
        order_by="CatalogTag.created_at",
        lazy="selectin",
    )

    @property
    def display_type(self):
        return self.entry_type.replace("_", " ").capitalize()


class CatalogTag(db.Model):
    __tablename__ = "catalog_tags"
    __table_args__ = (
        db.UniqueConstraint(
            "catalog_entry_id",
            "author_id",
            "text",
            name="uq_catalog_tags_entry_author_text",
        ),
    )

    id = db.Column(db.String(36), primary_key=True, default=uuid_str)
    catalog_entry_id = db.Column(
        db.String(36), db.ForeignKey("catalog_entries.id"), nullable=False, index=True
    )
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    text = db.Column(db.String(120), nullable=False)
    color = db.Column(db.String(20), nullable=False, default="slate")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    catalog_entry = db.relationship("CatalogEntry", back_populates="tags")
    author = db.relationship("User", lazy="joined")

    @property
    def author_initials(self):
        parts = self.author.name.split()
        if not parts:
            return "?"
        initials = parts[0][0]
        if len(parts) > 1:
            initials += parts[-1][0]
        return initials.upper()


class StorageLocation(db.Model):
    __tablename__ = "storage_locations"

    id = db.Column(db.String(36), primary_key=True, default=uuid_str)
    source_key = db.Column(db.String(255), unique=True, nullable=True, index=True)
    name = db.Column(db.String(255), nullable=False)
    location_type = db.Column(db.String(32), nullable=False, default="other")
    parent_id = db.Column(db.String(36), db.ForeignKey("storage_locations.id"), nullable=True)
    temperature = db.Column(db.String(50), nullable=False, default="")
    format = db.Column(db.String(50), nullable=False, default="")
    notes = db.Column(db.Text, nullable=False, default="")

    parent = db.relationship("StorageLocation", remote_side=[id], backref="children")
    units = db.relationship("PhysicalUnit", back_populates="storage_location")

    @property
    def full_name(self):
        if self.parent:
            return f"{self.parent.full_name} / {self.name}"
        return self.name


class PhysicalUnit(db.Model):
    __tablename__ = "physical_units"

    id = db.Column(db.String(36), primary_key=True, default=uuid_str)
    source_key = db.Column(db.String(255), unique=True, nullable=True, index=True)
    catalog_entry_id = db.Column(
        db.String(36), db.ForeignKey("catalog_entries.id"), nullable=True, index=True
    )
    storage_location_id = db.Column(
        db.String(36), db.ForeignKey("storage_locations.id"), nullable=True, index=True
    )
    legacy_name = db.Column(db.String(255), nullable=False, default="")
    label = db.Column(db.String(255), nullable=False, default="")
    position = db.Column(db.String(50), nullable=False, default="")
    lot = db.Column(db.String(255), nullable=False, default="")
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit = db.Column(db.String(50), nullable=False, default="tube")
    expiry_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(32), nullable=False, default="active")
    legacy_location = db.Column(db.String(255), nullable=False, default="")
    notes = db.Column(db.Text, nullable=False, default="")
    source_metadata = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    catalog_entry = db.relationship("CatalogEntry", back_populates="units")
    storage_location = db.relationship("StorageLocation", back_populates="units")

    @property
    def location_path(self):
        if self.storage_location:
            base = self.storage_location.full_name
            return f"{base} / {self.position}" if self.position else base
        if self.position:
            return f"{self.legacy_location} / {self.position}"
        return self.legacy_location


class GrantAccount(db.Model):
    __tablename__ = "grant_accounts"

    id = db.Column(db.String(36), primary_key=True, default=uuid_str)
    source_key = db.Column(db.String(255), unique=True, nullable=True, index=True)
    name = db.Column(db.String(255), nullable=False)
    code = db.Column(db.String(255), nullable=False, default="")
    funder = db.Column(db.String(255), nullable=False, default="")
    manager = db.Column(db.String(255), nullable=False, default="")
    eligible_from = db.Column(db.Date, nullable=True)
    eligible_until = db.Column(db.Date, nullable=True)
    allowed_categories = db.Column(db.JSON, nullable=False, default=list)
    restrictions = db.Column(db.Text, nullable=False, default="")
    initial_budget = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    reference_balance = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    reference_date = db.Column(db.Date, nullable=True)
    reference_source = db.Column(db.String(255), nullable=False, default="")
    manual_adjustment = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    notes = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    orders = db.relationship("Order", back_populates="grant_account")

    @property
    def spent_since_reference(self):
        total = Decimal("0")
        for order in self.orders:
            if order.status == "cancelled":
                continue
            if self.reference_date and order.ordered_on:
                if order.ordered_on <= self.reference_date:
                    continue
            total += order.amount
        return total

    @property
    def estimated_balance(self):
        return (
            Decimal(self.reference_balance or 0)
            + Decimal(self.manual_adjustment or 0)
            - self.spent_since_reference
        )

    @property
    def is_expired(self):
        return bool(self.eligible_until and self.eligible_until < date.today())

    @property
    def is_expiring_soon(self):
        if not self.eligible_until or self.is_expired:
            return False
        return (self.eligible_until - date.today()).days <= 90


class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.String(36), primary_key=True, default=uuid_str)
    source_key = db.Column(db.String(255), unique=True, nullable=True, index=True)
    lab_code = db.Column(db.String(255), nullable=False, default="")
    year = db.Column(db.Integer, nullable=True, index=True)
    order_number = db.Column(db.String(255), nullable=False, default="")
    ordered_by = db.Column(db.String(255), nullable=False, default="", index=True)
    supplier = db.Column(db.String(255), nullable=False, default="")
    ordered_on = db.Column(db.Date, nullable=True)
    received_on = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(50), nullable=False, default="unknown")
    declared_total = db.Column(db.Numeric(14, 2), nullable=True)
    notes = db.Column(db.Text, nullable=False, default="")
    grant_reference = db.Column(db.String(255), nullable=False, default="")
    expense_category = db.Column(db.String(50), nullable=False, default="", index=True)
    grant_account_id = db.Column(
        db.String(36), db.ForeignKey("grant_accounts.id"), nullable=True, index=True
    )
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    grant_account = db.relationship("GrantAccount", back_populates="orders")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    lines = db.relationship("OrderLine", back_populates="order", cascade="all, delete-orphan")
    admin_info = db.relationship(
        "OrderAdminInfo", back_populates="order", uselist=False, cascade="all, delete-orphan"
    )

    @property
    def amount(self):
        if self.declared_total is not None:
            return Decimal(self.declared_total)
        return sum((Decimal(line.total_price or 0) for line in self.lines), Decimal("0"))

    @property
    def reference(self):
        parts = [str(self.year or ""), self.lab_code, self.order_number]
        return " · ".join(part for part in parts if part)


class OrderLine(db.Model):
    __tablename__ = "order_lines"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.String(36), db.ForeignKey("orders.id"), nullable=False, index=True)
    catalog_entry_id = db.Column(
        db.String(36), db.ForeignKey("catalog_entries.id"), nullable=True, index=True
    )
    product_name = db.Column(db.Text, nullable=False)
    quantity = db.Column(db.String(100), nullable=False, default="")
    supplier_ref = db.Column(db.String(255), nullable=False, default="")
    catalog_url = db.Column(db.Text, nullable=False, default="")
    unit_price = db.Column(db.Numeric(14, 2), nullable=True)
    total_price = db.Column(db.Numeric(14, 2), nullable=True)
    source_row = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=False, default="")

    order = db.relationship("Order", back_populates="lines")
    catalog_entry = db.relationship("CatalogEntry", back_populates="order_lines")


class OrderAdminInfo(db.Model):
    __tablename__ = "order_admin_info"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.String(36), db.ForeignKey("orders.id"), unique=True, nullable=False, index=True
    )
    billing_name = db.Column(db.Text, nullable=False, default="")
    billing_address = db.Column(db.Text, nullable=False, default="")
    billing_vat = db.Column(db.String(100), nullable=False, default="")
    billing_siret = db.Column(db.String(100), nullable=False, default="")
    shipping_name = db.Column(db.Text, nullable=False, default="")
    shipping_address = db.Column(db.Text, nullable=False, default="")
    notes = db.Column(db.Text, nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    order = db.relationship("Order", back_populates="admin_info")


class Protocol(db.Model):
    __tablename__ = "protocols"

    id = db.Column(db.String(36), primary_key=True, default=uuid_str)
    source_key = db.Column(db.String(255), unique=True, nullable=True, index=True)
    title = db.Column(db.String(255), nullable=False)
    content = db.Column(db.Text, nullable=False, default="")
    version = db.Column(db.Integer, nullable=False, default=1)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    created_by = db.relationship("User", foreign_keys=[created_by_id])
    entries = db.relationship(
        "CatalogEntry", secondary=protocol_entries, back_populates="protocols"
    )


class ImportBatch(db.Model):
    __tablename__ = "import_batches"

    id = db.Column(db.String(36), primary_key=True, default=uuid_str)
    filename = db.Column(db.String(255), nullable=False)
    profile = db.Column(db.String(50), nullable=False)
    file_path = db.Column(db.String(500), nullable=False)
    status = db.Column(db.String(32), nullable=False, default="pending", index=True)
    warnings = db.Column(db.JSON, nullable=False, default=list)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    confirmed_at = db.Column(db.DateTime, nullable=True)

    created_by = db.relationship("User", foreign_keys=[created_by_id])
    rows = db.relationship("ImportRow", back_populates="batch", cascade="all, delete-orphan")

    @property
    def review_summary(self):
        counts = {}
        for row in self.rows:
            if row.review_status != "not_required":
                counts[row.review_status] = counts.get(row.review_status, 0) + 1
        return counts

    @property
    def pending_review_rows(self):
        return [row for row in self.rows if row.review_status == "pending"]

    @property
    def summary(self):
        counts = {}
        for row in self.rows:
            counts[row.action] = counts.get(row.action, 0) + 1
        return counts


class ImportRow(db.Model):
    __tablename__ = "import_rows"

    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(
        db.String(36), db.ForeignKey("import_batches.id"), nullable=False, index=True
    )
    row_number = db.Column(db.Integer, nullable=False)
    action = db.Column(db.String(32), nullable=False, index=True)
    target_type = db.Column(db.String(50), nullable=False)
    target_id = db.Column(db.String(36), nullable=True)
    source_key = db.Column(db.String(255), nullable=False, default="")
    payload = db.Column(db.JSON, nullable=False, default=dict)
    message = db.Column(db.Text, nullable=False, default="")
    review_status = db.Column(db.String(32), nullable=False, default="not_required", index=True)
    review_reasons = db.Column(db.JSON, nullable=False, default=list)
    source_sheet = db.Column(db.String(255), nullable=False, default="")
    source_reference = db.Column(db.String(255), nullable=False, default="")
    original_reference = db.Column(db.String(255), nullable=False, default="")
    original_payload = db.Column(db.JSON, nullable=False, default=dict)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    review_note = db.Column(db.Text, nullable=False, default="")
    duplicate_resolution = db.Column(db.String(32), nullable=False, default="")
    approved_duplicate_ids = db.Column(db.JSON, nullable=False, default=list)

    batch = db.relationship("ImportBatch", back_populates="rows")
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])

    @property
    def display_name(self):
        data = self.payload.get("data", {})
        for key in ("name", "product_name", "title", "label", "legacy_name"):
            if data.get(key):
                return str(data[key])
        if self.target_type == "order":
            names = [
                line.get("product_name", "")
                for line in data.get("lines") or []
                if line.get("product_name")
            ]
            if names:
                return " | ".join(names)
        return self.source_key

    @property
    def original_display_name(self):
        data = (self.original_payload or {}).get("data", {})
        for key in ("name", "product_name", "title", "label", "legacy_name"):
            if data.get(key):
                return str(data[key])
        if self.target_type == "order":
            names = [
                line.get("product_name", "")
                for line in data.get("lines") or []
                if line.get("product_name")
            ]
            if names:
                return " | ".join(names)
        return self.source_key


class AuditEvent(db.Model):
    __tablename__ = "audit_events"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    action = db.Column(db.String(100), nullable=False, index=True)
    target_type = db.Column(db.String(50), nullable=False, default="")
    target_id = db.Column(db.String(36), nullable=False, default="")
    details = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User", foreign_keys=[user_id])
