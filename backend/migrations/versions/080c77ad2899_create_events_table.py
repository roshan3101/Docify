"""create_events_table

Revision ID: 080c77ad2899
Revises: 4468bf2ddb99
Create Date: 2026-06-17 11:17:43.169924

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '080c77ad2899'
down_revision: Union[str, Sequence[str], None] = '4468bf2ddb99'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade():
    op.execute("""
        CREATE TABLE document_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            document_id UUID NOT NULL REFERENCES documents(id),
            user_id UUID NOT NULL REFERENCES users(id),
            sequence_number BIGINT NOT NULL,
            operation_type TEXT NOT NULL,
            operation_payload JSONB NOT NULL,
            client_seq BIGINT NOT NULL,
            idempotency_key TEXT NOT NULL,
            parent_event_id UUID REFERENCES document_events(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE(document_id, sequence_number),
            UNIQUE(document_id, idempotency_key)
        )
    """)
    op.execute("CREATE INDEX events_doc_seq_idx ON document_events(document_id, sequence_number)")
    op.execute("CREATE INDEX events_doc_user_idx ON document_events(document_id, user_id)")


def downgrade():
    op.execute("DROP TABLE document_events")

