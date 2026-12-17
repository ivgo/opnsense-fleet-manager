"""Client inventory table.

``0001_initial`` builds the schema from ORM metadata, so a fresh database
already contains ``client_devices``. This revision creates the table on
databases initialised before the inventory model was registered in
``app.models``.

Revision ID: 0007_client_devices
Revises: 0006_maintenance_reports
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

from app.models.inventory import ClientDevice

revision: str = "0007_client_devices"
down_revision: str | None = "0006_maintenance_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    ClientDevice.__table__.create(bind=op.get_bind(), checkfirst=True)


def downgrade() -> None:
    ClientDevice.__table__.drop(bind=op.get_bind(), checkfirst=True)
