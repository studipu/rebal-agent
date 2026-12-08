"""jobs.token_id: 토큰으로 넣은 작업에 그 토큰을 적어 둔다 (F4)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08

토큰을 폐기하면, 그 토큰으로 이미 큐에 넣어 둔 작업도 워커가 실행하지 않게 하려고 (refused, 사유 "토큰 폐기").
기존 작업은 token_id 가 비어 있다 (사람·예약 실행 요청과 같게 취급).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0004'
down_revision: str | Sequence[str] | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('token_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(batch_op.f('fk_jobs_token_id_api_tokens'), 'api_tokens', ['token_id'], ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_jobs_token_id_api_tokens'), type_='foreignkey')
        batch_op.drop_column('token_id')
