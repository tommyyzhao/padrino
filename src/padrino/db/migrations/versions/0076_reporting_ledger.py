"""Reporting ledger: model key, run metadata, call facts, failure class, match_performances view.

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
    mc.canonical_key AS model_key,
    s.role AS role,
    s.faction AS faction,
    NOT EXISTS (SELECT 1 {eliminated}) AS survived,
    (SELECT e.phase {eliminated} ORDER BY e.sequence LIMIT 1) AS death_phase,
    g.valid_for_stats AS valid_for_stats,
    g.failure_class AS failure_class,
    COALESCE(g.failure_seat = s.public_player_id, FALSE) AS is_failure_seat,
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
"""


def upgrade() -> None:
    """Add the model key, run metadata, and the performance view."""
    # One source of truth for the lab map is model_names.py; writers store its output here
    # (showcase on seed, ingest on backfill) and the view reads it as model_key.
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

    # Failure attribution: model-caused failures count against the model, infrastructure ones
    # do not. ``failure_seat`` names the responsible seat (never a model) when one is known.
    op.add_column("games", sa.Column("failure_class", sa.String(), nullable=True))
    op.add_column("games", sa.Column("failure_seat", sa.String(), nullable=True))
    op.add_column("games", sa.Column("failure_detail", sa.String(), nullable=True))

    # Per-call facts that cannot be rebuilt after the run.
    op.add_column("llm_calls", sa.Column("served_model", sa.String(), nullable=True))
    op.add_column("llm_calls", sa.Column("reasoning_tokens", sa.Integer(), nullable=True))
    op.add_column("llm_calls", sa.Column("cached_tokens", sa.Integer(), nullable=True))
    op.add_column("llm_calls", sa.Column("finish_reason", sa.String(), nullable=True))
    op.add_column("llm_calls", sa.Column("attempt_index", sa.Integer(), nullable=True))
    op.add_column("llm_calls", sa.Column("request_sha256", sa.String(), nullable=True))

    op.add_column("game_seats", sa.Column("params_sent", sa.JSON(), nullable=True))
    op.add_column("game_seats", sa.Column("reasoning_effort", sa.String(), nullable=True))
    op.add_column("game_seats", sa.Column("served_model", sa.String(), nullable=True))

    op.execute(_view_sql(op.get_bind().dialect.name))


def downgrade() -> None:
    """Remove the view first, then the columns."""
    op.execute("DROP VIEW match_performances")

    op.drop_column("game_seats", "served_model")
    op.drop_column("game_seats", "reasoning_effort")
    op.drop_column("game_seats", "params_sent")

    op.drop_column("llm_calls", "request_sha256")
    op.drop_column("llm_calls", "attempt_index")
    op.drop_column("llm_calls", "finish_reason")
    op.drop_column("llm_calls", "cached_tokens")
    op.drop_column("llm_calls", "reasoning_tokens")
    op.drop_column("llm_calls", "served_model")

    op.drop_column("games", "failure_detail")
    op.drop_column("games", "failure_seat")
    op.drop_column("games", "failure_class")

    op.drop_column("model_configs", "canonical_key")

    op.drop_column("games", "valid_for_stats_reason")
    op.drop_column("games", "valid_for_stats")
    op.drop_column("games", "gateway_headers")
    op.drop_column("games", "gateway_base_host")
    op.drop_column("games", "git_dirty")
    op.drop_column("games", "git_sha")
