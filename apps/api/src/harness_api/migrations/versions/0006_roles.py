"""One PostgreSQL role per process, each with only the rights it needs. SQLite has no roles.

The roles can't sign in. ``infra/README.md`` says how a process gets its role. They belong to the
whole server, so a downgrade takes their rights away and leaves the roles.

A migration that adds a table also grants the rights to it. A new table starts with none.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

CORE, API, WORKER = ROLES = ("harness_core", "harness_api", "harness_worker")
ADD = "INSERT"
KEEP = "INSERT, UPDATE"
ALL = "INSERT, UPDATE, DELETE"

# Who may change what. Every role may read every table but the logins, which only the API sees.
WRITES: dict[str, dict[str, str]] = {
    "accounts": {CORE: KEEP},
    "orders": {CORE: KEEP},
    "order_events": {CORE: ADD},
    "fills": {CORE: ADD},
    "ledger_entries": {CORE: ADD},
    "ledger_lines": {CORE: ADD},
    "positions": {CORE: ALL},
    "risk_limits": {CORE: ADD},
    "account_leases": {CORE: KEEP},
    # Today's paper account. The API writes it until orders go through core.
    "paper_accounts": {CORE: KEEP, API: KEEP},
    "paper_orders": {CORE: KEEP, API: KEEP},
    "domain_events": {CORE: ADD, API: ADD},
    "order_drafts": {CORE: "UPDATE", API: KEEP},
    # Shared by every process.
    "outbox": {CORE: ALL, API: ALL, WORKER: ADD},
    "processed_events": {CORE: ADD, API: ADD, WORKER: ADD},
    "audit_log": {CORE: ADD, API: ADD, WORKER: ADD},
    "audit_head": {CORE: "UPDATE", API: "UPDATE", WORKER: "UPDATE"},
    "jobs": {API: KEEP, WORKER: KEEP},
    "research_runs": {API: KEEP, WORKER: KEEP},
    "forecasts": {WORKER: ADD},
    "bars": {WORKER: KEEP},
    "backtest_runs": {API: ADD, WORKER: ADD},
    "conversations": {API: ALL},
    "messages": {API: ALL},
}
_LOGINS = ("login_sessions", "login_attempts")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    _create_roles(bind)
    everyone = ", ".join(ROLES)
    op.execute(f"GRANT USAGE ON SCHEMA public TO {everyone}")
    tables = set(sa.inspect(bind).get_table_names())
    for table, writes in WRITES.items():
        if table not in tables:  # account_leases may come in a later migration
            continue
        op.execute(f"GRANT SELECT ON {table} TO {everyone}")
        for role, rights in writes.items():
            op.execute(f"GRANT {rights} ON {table} TO {role}")
    for table in _LOGINS:
        op.execute(f"GRANT SELECT, {ALL} ON {table} TO {API}")
    # An automatic number needs this next to INSERT. On its own it gives no access to a row.
    op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {everyone}")
    op.execute(f"GRANT EXECUTE ON FUNCTION add_bars_month(date) TO {WORKER}")


def _create_roles(bind: sa.Connection) -> None:
    present = set(bind.scalars(sa.text("SELECT rolname FROM pg_roles")))
    missing = [role for role in ROLES if role not in present]
    allowed = bind.scalar(
        sa.text("SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user")
    )
    if missing and not allowed:
        raise RuntimeError(
            f"The database has no {', '.join(missing)} role, and this login may not create one. "
            "Run scripts/start.sh, or as the PostgreSQL superuser: infra/postgres/roles.sh"
        )
    for role in missing:
        op.execute(f"CREATE ROLE {role} NOLOGIN")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    everyone = ", ".join(ROLES)
    op.execute(f"REVOKE EXECUTE ON FUNCTION add_bars_month(date) FROM {everyone}")
    op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {everyone}")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {everyone}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {everyone}")
