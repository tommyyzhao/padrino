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


def _lab_key_expr() -> str:
    # Mirrors reporting/names.py canonical_model_key: routing prefix -> lab, model id lowercased.
    # Unknown prefixes yield NULL here; ingest already fails loudly before such a row lands.
    m = "mc.model_name"
    return (
        "CASE"
        f" WHEN {m} LIKE 'cc/%' THEN 'anthropic/' || lower(substr({m}, 4))"
        f" WHEN {m} LIKE 'cx/%' THEN 'openai/' || lower(substr({m}, 4))"
        f" WHEN {m} LIKE 'gcli/%' THEN 'xai/' || lower(substr({m}, 6))"
        f" WHEN {m} LIKE 'minimax/%' THEN 'minimax/' || lower(substr({m}, 9))"
        f" WHEN {m} LIKE 'muse/%' THEN 'meta/' || lower(substr({m}, 6))"
        " ELSE NULL END"
    )


def _view_sql(dialect: str) -> str:
    # ponytail: outcome is win when the winner label equals the seat faction;
    # SERIAL_KILLER and JESTER seats therefore only count as win when the winner
    # label matches them exactly. Revisit when those factions get a dedicated win rule.
    winner = _winner_expr(dialect)
    return f"""
CREATE VIEW match_performances AS
SELECT
    s.game_id AS game_id,
    s.public_player_id AS public_player_id,
    s.seat_index AS seat_index,
    g.status AS game_status,
    g.ruleset_id AS ruleset_id,
    rn.reporting_name AS reporting_name,
    {_lab_key_expr()} AS model_key,
    s.role AS role,
    s.faction AS faction,
    s.alive AS survived,
    s.death_phase AS death_phase,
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
LEFT JOIN model_providers p ON p.id = mc.provider_id
LEFT JOIN reporting_names rn ON rn.canonical_key = {_lab_key_expr()}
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

    op.drop_column("games", "valid_for_stats_reason")
    op.drop_column("games", "valid_for_stats")
    op.drop_column("games", "gateway_headers")
    op.drop_column("games", "gateway_base_host")
    op.drop_column("games", "git_dirty")
    op.drop_column("games", "git_sha")

    op.drop_table("reporting_names")
