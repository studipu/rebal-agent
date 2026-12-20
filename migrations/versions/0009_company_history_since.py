"""에이전트 A 단계: companies.history_since (펀드 보유 종목의 과거 공시 목록을 언제부터 받아 두었나)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-20

칸 하나만 더한다 (비어 있음 = 매일 수집분만 있음). 기존 데이터는 그대로.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0009'
down_revision: str | Sequence[str] | None = '0008'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.add_column(sa.Column('history_since', sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.drop_column('history_since')
