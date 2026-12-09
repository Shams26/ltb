"""Initial Supabase/PostgreSQL schema for the CryptoScalp foundation."""

from alembic import op

from app.database.models import Base

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create missing initial tables from the declared SQLAlchemy metadata."""
    Base.metadata.create_all(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """Refuse a broad destructive baseline downgrade; use forward migrations."""
    raise RuntimeError("Initial schema downgrade is disabled to protect application data.")
