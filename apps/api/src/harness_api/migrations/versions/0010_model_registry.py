"""The model registry, and a forecast record that nobody can change or fill in afterwards.

``forecasts`` had no writer before this. Its new columns are empty only in rows that something else
adds.

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

json_type = sa.JSON().with_variant(JSONB(), "postgresql")
when = sa.DateTime(timezone=True)
_ADDED = ("horizon", "input_hash", "stage", "reason")


def upgrade() -> None:
    op.create_table(
        "models",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("artifact_hash", sa.String(64), nullable=False),
        sa.Column("spec", sa.String(40), nullable=False),
        sa.Column("horizon", sa.Integer(), nullable=False),
        sa.Column("is_sample", sa.Boolean(), nullable=False),
        sa.Column("feature_version", sa.String(64), nullable=False),
        sa.Column("data_version", sa.String(64), nullable=False),
        sa.Column("code_version", sa.String(64), nullable=False),
        sa.Column("train_start", sa.Date(), nullable=False),
        sa.Column("train_end", sa.Date(), nullable=False),
        sa.Column("scores", json_type, nullable=False),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("created_at", when, nullable=False),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("stage_by", sa.String(64), nullable=False),
        sa.Column("stage_reason", sa.Text(), nullable=False),
        sa.Column("stage_at", when, nullable=False),
        sa.CheckConstraint("stage <> 'active' OR approved", name="ck_models_active_is_approved"),
    )
    op.create_index(
        "uq_models_one_active",
        "models",
        ["spec", "is_sample"],
        unique=True,
        postgresql_where=sa.text("stage = 'active'"),
        sqlite_where=sa.text("stage = 'active'"),
    )
    op.add_column("forecasts", sa.Column("horizon", sa.Integer(), nullable=True))
    op.add_column("forecasts", sa.Column("input_hash", sa.String(64), nullable=True))
    op.add_column("forecasts", sa.Column("stage", sa.String(16), nullable=True))
    op.add_column("forecasts", sa.Column("reason", sa.Text(), nullable=True))
    op.create_index("ix_forecasts_model_day", "forecasts", ["model_version", "base_day"])
    # NSE closes at 15:30 IST, which is 10:00 UTC. The database's own clock decides, so a process
    # with a wrong clock can't add a forecast whose result is known either.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("GRANT SELECT ON models TO harness_core, harness_api, harness_worker")
        op.execute("GRANT INSERT ON models TO harness_worker")
        op.execute(
            "GRANT UPDATE (stage, stage_by, stage_reason, stage_at) ON models TO harness_worker"
        )
        op.execute(
            "CREATE TRIGGER forecasts_append_only BEFORE UPDATE OR DELETE OR TRUNCATE "
            "ON forecasts FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()"
        )
        op.execute(
            """
            CREATE FUNCTION refuse_past_target() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF clock_timestamp() >= (NEW.target_day + time '10:00') AT TIME ZONE 'UTC' THEN
                    RAISE EXCEPTION 'the target session % has closed', NEW.target_day;
                END IF;
                RETURN NEW;
            END $$
            """
        )
        op.execute(
            "CREATE TRIGGER forecasts_before_the_result BEFORE INSERT ON forecasts "
            "FOR EACH ROW EXECUTE FUNCTION refuse_past_target()"
        )
        return
    for change in ("UPDATE", "DELETE"):
        op.execute(
            f"CREATE TRIGGER forecasts_no_{change.lower()} BEFORE {change} ON forecasts "
            "BEGIN SELECT RAISE(ABORT, 'forecasts is append-only'); END"
        )
    op.execute(
        "CREATE TRIGGER forecasts_before_the_result BEFORE INSERT ON forecasts "
        "WHEN datetime('now') >= datetime(NEW.target_day, '+10 hours') "
        "BEGIN SELECT RAISE(ABORT, 'the target session has closed'); END"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER forecasts_before_the_result ON forecasts")
        op.execute("DROP TRIGGER forecasts_append_only ON forecasts")
        op.execute("DROP FUNCTION refuse_past_target()")
    else:
        for name in ("before_the_result", "no_update", "no_delete"):
            op.execute(f"DROP TRIGGER forecasts_{name}")
    op.drop_index("ix_forecasts_model_day", "forecasts")
    for column in _ADDED:
        op.drop_column("forecasts", column)
    op.drop_table("models")
