"""السنة الجامعية والسداسي لكل برنامج، وأرشيف السداسيات

Revision ID: c3d9a7e21b40
Revises: 81953e66f40f
Create Date: 2026-12-09 12:40:00

الجدولان قد يكونان موجودين أصلاً (ينشئهما البرنامج تلقائياً عند التشغيل)،
فلا يُنشآن إلا إن غابا. هذه المراجعة هي نقطة البداية الصحيحة للترحيلات القادمة.
"""
from alembic import op
import sqlalchemy as sa


revision = 'c3d9a7e21b40'
down_revision = '81953e66f40f'
branch_labels = None
depends_on = None


def _tables():
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade():
    existing = _tables()
    if 'program_terms' not in existing:
        op.create_table(
            'program_terms',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'), nullable=False),
            sa.Column('program', sa.String(length=20), nullable=False),
            sa.Column('year', sa.String(length=20), nullable=False),
            sa.Column('term', sa.String(length=10), nullable=False),
            sa.UniqueConstraint('tenant_id', 'program', name='uq_program_term'),
        )
    if 'term_archives' not in existing:
        op.create_table(
            'term_archives',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('tenant_id', sa.Integer(), sa.ForeignKey('tenants.id'), nullable=False),
            sa.Column('program', sa.String(length=20), nullable=False),
            sa.Column('year', sa.String(length=20), nullable=False),
            sa.Column('term', sa.String(length=10), nullable=False),
            sa.Column('kind', sa.String(length=20), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('size', sa.Integer(), nullable=True),
            sa.Column('data', sa.Text(), nullable=False),
        )


def downgrade():
    existing = _tables()
    if 'term_archives' in existing:
        op.drop_table('term_archives')
    if 'program_terms' in existing:
        op.drop_table('program_terms')
