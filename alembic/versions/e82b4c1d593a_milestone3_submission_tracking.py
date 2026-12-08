"""milestone3_submission_tracking

Revision ID: e82b4c1d593a
Revises: d71a8e9b421c
Create Date: 2026-12-02 18:50:00.000000+00:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'e82b4c1d593a'
down_revision: Union[str, None] = 'd71a8e9b421c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Make submissions.submitted_at nullable to support started/incomplete sessions
    op.alter_column(
        'submissions',
        'submitted_at',
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
        existing_nullable=False
    )
    op.create_index(op.f('ix_submissions_started_at'), 'submissions', ['started_at'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_submissions_started_at'), table_name='submissions')
    op.alter_column(
        'submissions',
        'submitted_at',
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
        existing_nullable=True
    )
