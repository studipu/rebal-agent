"""runs.rerun_of: "다시 실행"으로 만든 run 과 원 run 을 잇는다 (15-2 2단계)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-14

원 run 은 바꾸지 않고 새 run 을 만든다. 유니크 제약: 원 run 하나에서 다시 실행은 한 번만
(동시에 두 번 눌러도 DB 가 하나만 받는다). 원 run 이 지워지면 연결만 비운다 (SET NULL).
기존 run 은 모두 비어 있다.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0005'
down_revision: str | Sequence[str] | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rerun_of', sa.String(length=64), nullable=True))
        batch_op.create_unique_constraint(batch_op.f('uq_runs_rerun_of'), ['rerun_of'])
        batch_op.create_foreign_key(batch_op.f('fk_runs_rerun_of_runs'), 'runs', ['rerun_of'], ['run_id'],
                                    ondelete='SET NULL')


def downgrade() -> None:
    with op.batch_alter_table('runs', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('fk_runs_rerun_of_runs'), type_='foreignkey')
        batch_op.drop_constraint(batch_op.f('uq_runs_rerun_of'), type_='unique')
        batch_op.drop_column('rerun_of')
