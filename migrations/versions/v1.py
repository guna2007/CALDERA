from pathlib import Path

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    for name in ("core.sql", "knowledge.sql"):
        for statement in (Path(__file__).parents[1] / name).read_text("utf8").split(";"):
            if statement.strip():
                op.get_bind().exec_driver_sql(statement)


def downgrade():
    raise RuntimeError("Refusing destructive downgrade. Restore a verified backup separately.")
