"""공시 저장 1단계: companies·disclosures·disclosure_ingests

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-14

매일 시장 전체 공시를 받아 접수번호 기준으로 한 줄씩 쌓는다 (같은 공시는 두 번 들어가지 않음).
회사 표는 공시에 나온 회사와 업종 코드(KSIC). 수집 기록은 화면의 "마지막 업데이트"와 실패 확인용.
새 표만 만들므로 기존 표·데이터는 바뀌지 않는다.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0006'
down_revision: str | Sequence[str] | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('companies',
    sa.Column('corp_code', sa.String(length=8), nullable=False),
    sa.Column('corp_name', sa.String(length=200), nullable=False),
    sa.Column('stock_code', sa.String(length=6), nullable=True),
    sa.Column('corp_cls', sa.String(length=1), nullable=True),
    sa.Column('induty_code', sa.String(length=10), nullable=True),
    sa.Column('sector_code', sa.String(length=2), nullable=True),
    sa.Column('info_fetched_at', sa.DateTime(), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('corp_code', name=op.f('pk_companies'))
    )
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_companies_sector_code'), ['sector_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_companies_stock_code'), ['stock_code'], unique=False)

    op.create_table('disclosure_ingests',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('actor', sa.String(length=32), nullable=False),
    sa.Column('bgn_de', sa.Date(), nullable=False),
    sa.Column('end_de', sa.Date(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('n_listed', sa.Integer(), nullable=False),
    sa.Column('n_new', sa.Integer(), nullable=False),
    sa.Column('n_sector_filled', sa.Integer(), nullable=False),
    sa.Column('n_sector_pending', sa.Integer(), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=False),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_disclosure_ingests'))
    )
    with op.batch_alter_table('disclosure_ingests', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_disclosure_ingests_started_at'), ['started_at'], unique=False)

    op.create_table('disclosures',
    sa.Column('rcept_no', sa.String(length=20), nullable=False),
    sa.Column('corp_code', sa.String(length=8), nullable=False),
    sa.Column('corp_name', sa.String(length=200), nullable=False),
    sa.Column('stock_code', sa.String(length=6), nullable=True),
    sa.Column('corp_cls', sa.String(length=1), nullable=True),
    sa.Column('report_nm', sa.String(length=500), nullable=False),
    sa.Column('title', sa.String(length=500), nullable=False),
    sa.Column('corrected', sa.Boolean(), nullable=False),
    sa.Column('rcept_dt', sa.Date(), nullable=False),
    sa.Column('flr_nm', sa.String(length=200), nullable=True),
    sa.Column('rm', sa.String(length=50), nullable=True),
    sa.Column('category', sa.String(length=40), nullable=False),
    sa.Column('importance', sa.String(length=10), nullable=False),
    sa.Column('classified_by', sa.String(length=20), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['corp_code'], ['companies.corp_code'], name=op.f('fk_disclosures_corp_code_companies')),
    sa.PrimaryKeyConstraint('rcept_no', name=op.f('pk_disclosures'))
    )
    with op.batch_alter_table('disclosures', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_disclosures_category'), ['category'], unique=False)
        batch_op.create_index(batch_op.f('ix_disclosures_corp_code'), ['corp_code'], unique=False)
        batch_op.create_index(batch_op.f('ix_disclosures_rcept_dt'), ['rcept_dt'], unique=False)
        batch_op.create_index('ix_disclosures_stock_code_rcept_dt', ['stock_code', 'rcept_dt'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('disclosures', schema=None) as batch_op:
        batch_op.drop_index('ix_disclosures_stock_code_rcept_dt')
        batch_op.drop_index(batch_op.f('ix_disclosures_rcept_dt'))
        batch_op.drop_index(batch_op.f('ix_disclosures_corp_code'))
        batch_op.drop_index(batch_op.f('ix_disclosures_category'))

    op.drop_table('disclosures')
    with op.batch_alter_table('disclosure_ingests', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_disclosure_ingests_started_at'))

    op.drop_table('disclosure_ingests')
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_companies_stock_code'))
        batch_op.drop_index(batch_op.f('ix_companies_sector_code'))

    op.drop_table('companies')
