"""공시 저장 2단계: disclosure_documents, 수집 기록에 원문 수

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-15

펀드 보유 종목 공시의 원문(받은 zip 과 해석한 조각)을 저장한다. 새 표와 건수 칸 둘만 더하므로 기존 데이터는 그대로.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0007'
down_revision: str | Sequence[str] | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('disclosure_documents',
    sa.Column('rcept_no', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('parser_version', sa.Integer(), nullable=False),
    sa.Column('blocks', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('n_blocks', sa.Integer(), nullable=False),
    sa.Column('n_chars', sa.Integer(), nullable=False),
    sa.Column('raw_zip', sa.LargeBinary(), nullable=True),
    sa.Column('raw_sha256', sa.String(length=64), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('fetched_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['rcept_no'], ['disclosures.rcept_no'],
                            name=op.f('fk_disclosure_documents_rcept_no_disclosures'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('rcept_no', name=op.f('pk_disclosure_documents'))
    )
    with op.batch_alter_table('disclosure_ingests', schema=None) as batch_op:
        batch_op.add_column(sa.Column('n_docs_saved', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('n_docs_pending', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('disclosure_ingests', schema=None) as batch_op:
        batch_op.drop_column('n_docs_pending')
        batch_op.drop_column('n_docs_saved')

    op.drop_table('disclosure_documents')
