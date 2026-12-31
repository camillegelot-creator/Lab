"""add import manual review

Revision ID: c3d4e5f6a7b8
Revises: 2d1142b07ba6
Create Date: 2026-12-23 15:30:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "c3d4e5f6a7b8"
down_revision = "2d1142b07ba6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("import_rows", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "review_status",
                sa.String(length=32),
                nullable=False,
                server_default="not_required",
            )
        )
        batch_op.add_column(
            sa.Column("review_reasons", sa.JSON(), nullable=False, server_default="[]")
        )
        batch_op.add_column(
            sa.Column("source_sheet", sa.String(length=255), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column("source_reference", sa.String(length=255), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column(
                "original_reference", sa.String(length=255), nullable=False, server_default=""
            )
        )
        batch_op.add_column(
            sa.Column("original_payload", sa.JSON(), nullable=False, server_default="{}")
        )
        batch_op.add_column(sa.Column("reviewed_by_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("reviewed_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("review_note", sa.Text(), nullable=False, server_default=""))
        batch_op.add_column(
            sa.Column(
                "duplicate_resolution", sa.String(length=32), nullable=False, server_default=""
            )
        )
        batch_op.add_column(
            sa.Column("approved_duplicate_ids", sa.JSON(), nullable=False, server_default="[]")
        )
        batch_op.create_foreign_key(
            "fk_import_rows_reviewed_by_id_users", "users", ["reviewed_by_id"], ["id"]
        )
        batch_op.create_index(
            batch_op.f("ix_import_rows_review_status"), ["review_status"], unique=False
        )


def downgrade():
    with op.batch_alter_table("import_rows", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_import_rows_review_status"))
        batch_op.drop_constraint("fk_import_rows_reviewed_by_id_users", type_="foreignkey")
        batch_op.drop_column("approved_duplicate_ids")
        batch_op.drop_column("duplicate_resolution")
        batch_op.drop_column("review_note")
        batch_op.drop_column("reviewed_at")
        batch_op.drop_column("reviewed_by_id")
        batch_op.drop_column("original_payload")
        batch_op.drop_column("original_reference")
        batch_op.drop_column("source_reference")
        batch_op.drop_column("source_sheet")
        batch_op.drop_column("review_reasons")
        batch_op.drop_column("review_status")
