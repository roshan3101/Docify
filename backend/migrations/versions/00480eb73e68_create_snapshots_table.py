"""create_snapshots_table

Revision ID: 00480eb73e68
Revises: 080c77ad2899
Create Date: 2026-06-17 11:18:00.280798

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '00480eb73e68'
down_revision: Union[str, Sequence[str], None] = '080c77ad2899'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.execute("""
        CREATE TABLE document_snapshots (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            document_id UUID NOT NULL REFERENCES documents(id),
            content JSONB NOT NULL,
            sequence_number BIGINT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            created_by UUID REFERENCES users(id)
        )
    """)
    op.execute("CREATE INDEX snapshots_doc_seq_idx ON document_snapshots(document_id, sequence_number DESC)")
    op.execute("ALTER TABLE documents ADD CONSTRAINT fk_current_snapshot FOREIGN KEY (current_snapshot_id) REFERENCES document_snapshots(id)")


def downgrade():
    op.execute("ALTER TABLE documents DROP CONSTRAINT fk_current_snapshot")
    op.execute("DROP TABLE document_snapshots")

