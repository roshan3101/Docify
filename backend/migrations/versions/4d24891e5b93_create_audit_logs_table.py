"""create_audit_logs_table

Revision ID: 4d24891e5b93
Revises: 00480eb73e68
Create Date: 2026-06-17 11:18:17.389458

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4d24891e5b93'
down_revision: Union[str, Sequence[str], None] = '00480eb73e68'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.execute("""
        CREATE TABLE audit_logs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            document_id UUID REFERENCES documents(id),
            user_id UUID REFERENCES users(id),
            action TEXT NOT NULL,
            metadata JSONB,
            ip_address TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX audit_doc_idx ON audit_logs(document_id, created_at DESC)")


def downgrade():
    op.execute("DROP TABLE audit_logs")

