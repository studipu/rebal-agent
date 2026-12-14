"""공시 저장 3단계: disclosure_summaries, 수집 기록에 요약 수

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-15

펀드 종목 공시의 요약과 문장별 근거 자리. 새 표와 건수 칸 둘만 더하므로 기존 데이터는 그대로.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0008'
down_revision: str | Sequence[str] | None = '0007'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('disclosure_summaries',
    sa.Column('rcept_no', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('sentences', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('n_dropped', sa.Integer(), nullable=False),
    sa.Column('model', sa.String(length=64), nullable=True),
    sa.Column('prompt_version', sa.Integer(), nullable=False),
    sa.Column('doc_sha256', sa.String(length=64), nullable=False),
    sa.Column('parser_version', sa.Integer(), nullable=False),
    sa.Column('input_tokens', sa.Integer(), nullable=False),
    sa.Column('output_tokens', sa.Integer(), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['rcept_no'], ['disclosures.rcept_no'],
                            name=op.f('fk_disclosure_summaries_rcept_no_disclosures'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('rcept_no', name=op.f('pk_disclosure_summaries'))
    )
    with op.batch_alter_table('disclosure_ingests', schema=None) as batch_op:
        batch_op.add_column(sa.Column('n_summaries_made', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('n_summaries_pending', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('disclosure_ingests', schema=None) as batch_op:
        batch_op.drop_column('n_summaries_pending')
        batch_op.drop_column('n_summaries_made')

    op.drop_table('disclosure_summaries')
