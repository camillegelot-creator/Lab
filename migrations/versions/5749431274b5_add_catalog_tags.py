"""add catalog tags

Revision ID: 5749431274b5
Revises: e5f6a7b8c9d0
Create Date: 2026-12-29 22:33:20.496216

"""

import sqlalchemy as sa
from alembic import op

revision = "5749431274b5"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "catalog_tags",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("catalog_entry_id", sa.String(length=36), nullable=False),
        sa.Column("author_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(length=120), nullable=False),
        sa.Column("color", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["author_id"], ["users.id"], name="fk_catalog_tags_author_id_users"
        ),
        sa.ForeignKeyConstraint(
            ["catalog_entry_id"],
            ["catalog_entries.id"],
            name="fk_catalog_tags_catalog_entry_id_catalog_entries",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "catalog_entry_id", "author_id", "text", name="uq_catalog_tags_entry_author_text"
        ),
    )
    with op.batch_alter_table("catalog_tags", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_catalog_tags_author_id"), ["author_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_catalog_tags_catalog_entry_id"), ["catalog_entry_id"], unique=False
        )


def downgrade():
    op.drop_table("catalog_tags")
