"""milestone2_tasks4_and_5

Revision ID: d71a8e9b421c
Revises: 375c424dd7ca
Create Date: 2026-11-26 15:55:00.000000+00:00

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'd71a8e9b421c'
down_revision: Union[str, None] = '375c424dd7ca'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Add response_id column to submissions table
    op.add_column(
        'submissions',
        sa.Column(
            'response_id',
            sa.String(length=50),
            nullable=True,
            comment='Human-readable response ID (e.g. RESP-A82K91)'
        )
    )
    op.create_index(op.f('ix_submissions_response_id'), 'submissions', ['response_id'], unique=True)

    # 2. Create uploaded_files table
    op.create_table(
        'uploaded_files',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, comment='UTC timestamp when record was created'),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, comment='UTC timestamp when record was last updated'),
        sa.Column('original_name', sa.String(length=255), nullable=False, comment='Original client-side filename'),
        sa.Column('stored_name', sa.String(length=255), nullable=False, comment='Unique obfuscated disk filename (e.g. a82k91_resume.pdf)'),
        sa.Column('file_path', sa.String(length=500), nullable=False, comment='Relative local storage path (e.g. uploads/a82k91_resume.pdf)'),
        sa.Column('file_size', sa.Integer(), nullable=False, comment='File size in bytes (max 5MB = 5242880 bytes)'),
        sa.Column('mime_type', sa.String(length=100), nullable=True, comment='MIME content type (e.g. application/pdf, image/png)'),
        sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False, comment='UTC timestamp when file was uploaded'),
        sa.Column('uploaded_by_id', postgresql.UUID(as_uuid=True), nullable=True, comment='Uploader user ID if authenticated'),
        sa.Column('form_id', postgresql.UUID(as_uuid=True), nullable=True, comment='Associated form ID'),
        sa.Column('submission_id', postgresql.UUID(as_uuid=True), nullable=True, comment='Associated submission ID once form is submitted'),
        sa.ForeignKeyConstraint(['form_id'], ['forms.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['submission_id'], ['submissions.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['uploaded_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_uploaded_files_stored_name'), 'uploaded_files', ['stored_name'], unique=True)
    op.create_index(op.f('ix_uploaded_files_uploaded_at'), 'uploaded_files', ['uploaded_at'], unique=False)
    op.create_index(op.f('ix_uploaded_files_uploaded_by_id'), 'uploaded_files', ['uploaded_by_id'], unique=False)
    op.create_index(op.f('ix_uploaded_files_form_id'), 'uploaded_files', ['form_id'], unique=False)
    op.create_index(op.f('ix_uploaded_files_submission_id'), 'uploaded_files', ['submission_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_uploaded_files_submission_id'), table_name='uploaded_files')
    op.drop_index(op.f('ix_uploaded_files_form_id'), table_name='uploaded_files')
    op.drop_index(op.f('ix_uploaded_files_uploaded_by_id'), table_name='uploaded_files')
    op.drop_index(op.f('ix_uploaded_files_uploaded_at'), table_name='uploaded_files')
    op.drop_index(op.f('ix_uploaded_files_stored_name'), table_name='uploaded_files')
    op.drop_table('uploaded_files')
    op.drop_index(op.f('ix_submissions_response_id'), table_name='submissions')
    op.drop_column('submissions', 'response_id')
