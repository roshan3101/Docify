"""create_documents_table

Revision ID: 01282e3167fb
Revises: 878f2c4df106
Create Date: 2026-06-17 11:17:10.456184

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '01282e3167fb'
down_revision: Union[str, Sequence[str], None] = '878f2c4df106'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.execute("""
        CREATE TABLE documents (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            title TEXT NOT NULL DEFAULT 'Untitled',
            owner_id UUID NOT NULL REFERENCES users(id),
            current_snapshot_id UUID,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at TIMESTAMPTZ
        )
    """)
    op.execute("CREATE INDEX documents_owner_id_idx ON documents(owner_id)")
    op.execute("CREATE INDEX documents_updated_at_idx ON documents(updated_at DESC)")


def downgrade():
    op.execute("DROP TABLE documents")
