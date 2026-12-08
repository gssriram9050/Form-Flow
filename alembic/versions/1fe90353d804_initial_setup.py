"""initial_setup

Revision ID: 1fe90353d804
Revises: 
Create Date: 2026-11-05 12:24:36.434939+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1fe90353d804'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create system_metadata initial table
    op.create_table(
        'system_metadata',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, comment='UTC timestamp when record was created'),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, comment='UTC timestamp when record was last updated'),
        sa.Column('key', sa.String(length=100), nullable=False, comment='Unique identifier for configuration or metadata entry'),
        sa.Column('value', sa.Text(), nullable=False, comment='Configuration value or serialized payload'),
        sa.Column('description', sa.String(length=255), nullable=True, comment='Human-readable description of metadata purpose'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_system_metadata_id'), 'system_metadata', ['id'], unique=False)
    op.create_index(op.f('ix_system_metadata_key'), 'system_metadata', ['key'], unique=True)


def downgrade() -> None:
    # Drop system_metadata table and associated indices
    op.drop_index(op.f('ix_system_metadata_key'), table_name='system_metadata')
    op.drop_index(op.f('ix_system_metadata_id'), table_name='system_metadata')
    op.drop_table('system_metadata')
