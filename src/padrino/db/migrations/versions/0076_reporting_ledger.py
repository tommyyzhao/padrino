"""Reporting-name ledger: name mirror, run metadata, match_performances view.

Revision ID: 0076
Revises: 0075
Create Date: 2026-11-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0076"
down_revision: str | None = "0075"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _winner_expr(dialect: str) -> str:
    if dialect == "postgresql":
        return "(g.terminal_result ->> 'winner')"
    return "json_extract(g.terminal_result, '$.winner')"


def _eliminated_pid_expr(dialect: str) -> str:
    if dialect == "postgresql":
        return "(e.payload ->> 'public_player_id')"
    return "json_extract(e.payload, '$.public_player_id')"


def _view_sql(dialect: str) -> str:
    # ponytail: outcome is win when the winner label equals the seat faction;
    # SERIAL_KILLER and JESTER seats therefore only count as win when the winner
    # label matches them exactly. Revisit when those factions get a dedicated win rule.
    winner = _winner_expr(dialect)
    # Seat liveness is derived from PlayerEliminated events (the log is the truth, and it
    # covers batches written before the runner mirrored deaths onto game_seats).
    eliminated = (
        "FROM game_events e WHERE e.game_id = s.game_id AND e.event_type = 'PlayerEliminated'"
        f" AND {_eliminated_pid_expr(dialect)} = s.public_player_id"
    )
    return f"""
CREATE VIEW match_performances AS
SELECT
    s.game_id AS game_id,
    s.public_player_id AS public_player_id,
    s.seat_index AS seat_index,
    g.status AS game_status,
    g.ruleset_id AS ruleset_id,
    rn.reporting_name AS reporting_name,
    mc.canonical_key AS model_key,
    s.role AS role,
    s.faction AS faction,
    NOT EXISTS (SELECT 1 {eliminated}) AS survived,
    (SELECT e.phase {eliminated} ORDER BY e.sequence LIMIT 1) AS death_phase,
    g.valid_for_stats AS valid_for_stats,
    CASE
        WHEN g.status = 'FAILED' AND g.last_error_kind = 'provider_no_contest' THEN 'no_contest'
        WHEN g.status = 'FAILED' THEN 'failed'
        WHEN g.status = 'COMPLETED' AND {winner} = 'DRAW' THEN 'draw'
        WHEN g.status = 'COMPLETED' AND {winner} = s.faction THEN 'win'
        WHEN g.status = 'COMPLETED' AND {winner} IS NOT NULL THEN 'loss'
        ELSE NULL
    END AS outcome
FROM game_seats s
JOIN games g ON g.id = s.game_id
LEFT JOIN agent_builds ab ON ab.id = s.agent_build_id
LEFT JOIN model_configs mc ON mc.id = ab.model_config_id
LEFT JOIN reporting_names rn ON rn.canonical_key = mc.canonical_key
"""


def upgrade() -> None:
    """Add the reporting-name mirror, run metadata, and the performance view."""
    op.create_table(
        "reporting_names",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("canonical_key", sa.String(), nullable=False, unique=True),
        sa.Column("reporting_name", sa.String(), nullable=False, unique=True),
        sa.Column(
            "model_config_id",
            sa.Uuid(),
            sa.ForeignKey("model_configs.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    # One source of truth for the lab map is reporting/names.py; writers store its output here
    # (showcase on seed, ingest on backfill) and the view joins on it.
    op.add_column("model_configs", sa.Column("canonical_key", sa.String(), nullable=True))

    op.add_column("games", sa.Column("git_sha", sa.String(), nullable=True))
    op.add_column("games", sa.Column("git_dirty", sa.Boolean(), nullable=True))
    op.add_column("games", sa.Column("gateway_base_host", sa.String(), nullable=True))
    op.add_column("games", sa.Column("gateway_headers", sa.JSON(), nullable=True))
    op.add_column(
        "games",
        sa.Column("valid_for_stats", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column("games", sa.Column("valid_for_stats_reason", sa.String(), nullable=True))

    op.add_column("game_seats", sa.Column("params_sent", sa.JSON(), nullable=True))
    op.add_column("game_seats", sa.Column("reasoning_effort", sa.String(), nullable=True))
    op.add_column("game_seats", sa.Column("served_model", sa.String(), nullable=True))

    op.execute(_view_sql(op.get_bind().dialect.name))


def downgrade() -> None:
    """Remove the view first, then columns, then the mirror table."""
    op.execute("DROP VIEW match_performances")

    op.drop_column("game_seats", "served_model")
    op.drop_column("game_seats", "reasoning_effort")
    op.drop_column("game_seats", "params_sent")

    op.drop_column("model_configs", "canonical_key")

    op.drop_column("games", "valid_for_stats_reason")
    op.drop_column("games", "valid_for_stats")
    op.drop_column("games", "gateway_headers")
    op.drop_column("games", "gateway_base_host")
    op.drop_column("games", "git_dirty")
    op.drop_column("games", "git_sha")

    op.drop_table("reporting_names")
