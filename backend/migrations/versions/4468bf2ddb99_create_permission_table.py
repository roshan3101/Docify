"""create_permission_table

Revision ID: 4468bf2ddb99
Revises: 01282e3167fb
Create Date: 2026-06-17 11:17:27.664890

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4468bf2ddb99'
down_revision: Union[str, Sequence[str], None] = '01282e3167fb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.execute("""
        CREATE TABLE document_permissions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            document_id UUID NOT NULL REFERENCES documents(id),
            user_id UUID NOT NULL REFERENCES users(id),
            role TEXT NOT NULL,
            granted_by UUID NOT NULL REFERENCES users(id),
            granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE(document_id, user_id)
        )
    """)
    op.execute("CREATE INDEX perms_user_idx ON document_permissions(user_id)")


def downgrade():
    op.execute("DROP TABLE document_permissions")

