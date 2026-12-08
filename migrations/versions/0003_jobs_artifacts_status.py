"""작업 큐(jobs), 산출 파일 목록(artifacts), run 상태, 단계 상태·시각·오류 (F3)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08

기존 run 의 상태(runs.status)는 결재 기록·단계 기록에서 계산해 채운다:
  결재가 있으면 그 상태 (승인 후 내보냈으면 exported), 한도·검증 실패 단계가 있으면 refused, 나머지는 incomplete.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0003'
down_revision: str | Sequence[str] | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

Json = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('jobs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('run_id', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('payload', Json, nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('max_attempts', sa.Integer(), nullable=False),
    sa.Column('locked_by', sa.String(length=128), nullable=True),
    sa.Column('locked_at', sa.DateTime(), nullable=True),
    sa.Column('run_after', sa.DateTime(), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('requested_by_id', sa.Integer(), nullable=True),
    sa.Column('on_behalf_of_id', sa.Integer(), nullable=True),
    sa.Column('idempotency_key', sa.String(length=128), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['on_behalf_of_id'], ['users.id'], name=op.f('fk_jobs_on_behalf_of_id_users')),
    sa.ForeignKeyConstraint(['requested_by_id'], ['users.id'], name=op.f('fk_jobs_requested_by_id_users')),
    sa.ForeignKeyConstraint(['run_id'], ['runs.run_id'], name=op.f('fk_jobs_run_id_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_jobs')),
    sa.UniqueConstraint('requested_by_id', 'idempotency_key', name='uq_jobs_requested_by_id_idempotency_key')
    )
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_jobs_run_id'), ['run_id'], unique=False)
        batch_op.create_index('ix_jobs_status_run_after', ['status', 'run_after'], unique=False)

    op.create_table('artifacts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('run_id', sa.String(length=64), nullable=False),
    sa.Column('name', sa.String(length=128), nullable=False),
    sa.Column('path', sa.String(length=512), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('size', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['run_id'], ['runs.run_id'], name=op.f('fk_artifacts_run_id_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_artifacts')),
    sa.UniqueConstraint('run_id', 'name', name='uq_artifacts_run_id_name')
    )
    with op.batch_alter_table('artifacts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_artifacts_run_id'), ['run_id'], unique=False)

    with op.batch_alter_table('run_steps', schema=None) as batch_op:
        batch_op.add_column(sa.Column('status', sa.String(length=16), server_default='done', nullable=False))
        batch_op.add_column(sa.Column('started_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('finished_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('error', sa.Text(), nullable=True))

    with op.batch_alter_table('runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('status', sa.String(length=24), server_default='incomplete', nullable=False))
        batch_op.create_index(batch_op.f('ix_runs_status'), ['status'], unique=False)

    _fill_existing()


def _fill_existing() -> None:
    """이미 있는 run·단계에 상태를 채운다 (F3 이전에 만든 기록)."""
    bind = op.get_bind()
    # 한도·검증에서 막힌 단계는 refused
    steps = sa.table('run_steps', sa.column('id', sa.Integer), sa.column('run_id', sa.String),
                     sa.column('step', sa.String), sa.column('value', sa.JSON), sa.column('status', sa.String))
    refused_runs = set()
    for sid, run_id, value in bind.execute(sa.select(steps.c.id, steps.c.run_id, steps.c.value)
                                           .where(steps.c.step.in_(['compliance', 'validation']))):
        if isinstance(value, dict) and value.get('passed') is False:
            bind.execute(steps.update().where(steps.c.id == sid).values(status='refused'))
            refused_runs.add(run_id)
    runs = sa.table('runs', sa.column('run_id', sa.String), sa.column('status', sa.String))
    for run_id in refused_runs:
        bind.execute(runs.update().where(runs.c.run_id == run_id).values(status='refused'))
    # 결재 기록이 있으면 그 상태가 우선. 승인 후 내보냈으면 exported
    approvals = sa.table('approvals', sa.column('run_id', sa.String), sa.column('status', sa.String))
    events = sa.table('approval_events', sa.column('run_id', sa.String), sa.column('event', sa.String))
    exported = {r for (r,) in bind.execute(sa.select(events.c.run_id).where(events.c.event == 'exported'))}
    for run_id, status in bind.execute(sa.select(approvals.c.run_id, approvals.c.status)).all():
        st = 'exported' if status == 'approved' and run_id in exported else status
        bind.execute(runs.update().where(runs.c.run_id == run_id).values(status=st))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('runs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_runs_status'))
        batch_op.drop_column('status')

    with op.batch_alter_table('run_steps', schema=None) as batch_op:
        batch_op.drop_column('error')
        batch_op.drop_column('finished_at')
        batch_op.drop_column('started_at')
        batch_op.drop_column('status')

    with op.batch_alter_table('artifacts', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_artifacts_run_id'))
    op.drop_table('artifacts')

    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.drop_index('ix_jobs_status_run_after')
        batch_op.drop_index(batch_op.f('ix_jobs_run_id'))
    op.drop_table('jobs')
