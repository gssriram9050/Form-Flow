"""milestone3_task3_export_retention_audit

Revision ID: f93c1a2d4e78
Revises: e82b4c1d593a
Create Date: 2026-12-07 23:45:00.000000+00:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'f93c1a2d4e78'
down_revision: Union[str, None] = 'e82b4c1d593a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add retention_days policy column to forms
    op.add_column(
        'forms',
        sa.Column('retention_days', sa.Integer(), server_default='90', nullable=True)
    )

    # Add response archiving tracking columns to submissions
    op.add_column(
        'submissions',
        sa.Column('is_archived', sa.Boolean(), server_default=sa.text('false'), nullable=False)
    )
    op.create_index(op.f('ix_submissions_is_archived'), 'submissions', ['is_archived'], unique=False)
    op.add_column(
        'submissions',
        sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True)
    )

    # Create audit_logs table for bulk delete and retention archival actions
    op.create_table(
        'audit_logs',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('form_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('action', sa.String(length=100), nullable=False),
        sa.Column('target_ids', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('details', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['form_id'], ['forms.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_audit_logs_action'), 'audit_logs', ['action'], unique=False)
    op.create_index(op.f('ix_audit_logs_form_id'), 'audit_logs', ['form_id'], unique=False)
    op.create_index(op.f('ix_audit_logs_user_id'), 'audit_logs', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_audit_logs_user_id'), table_name='audit_logs')
    op.drop_index(op.f('ix_audit_logs_form_id'), table_name='audit_logs')
    op.drop_index(op.f('ix_audit_logs_action'), table_name='audit_logs')
    op.drop_table('audit_logs')

    op.drop_column('submissions', 'archived_at')
    op.drop_index(op.f('ix_submissions_is_archived'), table_name='submissions')
    op.drop_column('submissions', 'is_archived')

    op.drop_column('forms', 'retention_days')
