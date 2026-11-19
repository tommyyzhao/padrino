"""SQLAlchemy 2.x ORM models for Padrino's core schema (docs/prd/v1-benchmark.md §12).

Tables covered: ``model_providers``, ``model_configs``, ``prompt_versions``,
``agent_builds``, ``leagues``, ``campaigns``, ``campaign_pairings``,
``gauntlets``, ``gauntlet_roster_slots``, ``games``, ``game_seats``,
``game_events``, ``llm_calls``,
OpenRouter catalog snapshots / entries / compatibility-probe evidence,
``rating_contexts``, ``ratings``, ``rating_events``, the ranked human-lane
siblings ``human_rating`` / ``human_rating_event``, promotional-credit and
operator-completion-reserve ledgers, the
non-canonical context sibling rating tables, generic budget reservation slots,
and the browser-human identity layer ``principals`` / ``human_sessions`` (Wave
9, US-127), human-lane cost admission slots, and ranked anti-cheat telemetry /
advisory flags.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from padrino.clock import utcnow as _utcnow
from padrino.db.base import Base


class ModelProvider(Base):
    __tablename__ = "model_providers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False)
    base_url: Mapped[str | None] = mapped_column(String, nullable=True)
    auth_secret_ref: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ModelConfig(Base):
    __tablename__ = "model_configs"
    __table_args__ = (
        UniqueConstraint(
            "catalog_identity_hash",
            name="uq_model_configs_catalog_identity_hash",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    provider_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("model_providers.id"), nullable=False
    )
    model_name: Mapped[str] = mapped_column(String, nullable=False)
    litellm_model_id: Mapped[str | None] = mapped_column(String, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String, nullable=True)
    default_temperature: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    default_top_p: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    default_max_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    supports_structured_outputs: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Nullable catalog provenance keeps pre-Wave-15 admin/scientific rows
    # readable. Materialized OpenRouter rows populate the full trio below.
    catalog_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("model_catalog_snapshots.id", ondelete="RESTRICT"),
        nullable=True,
    )
    catalog_canonical_slug: Mapped[str | None] = mapped_column(String, nullable=True)
    catalog_identity_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # ``<lab>/<model id>`` from model_names.canonical_model_key; the ledger view keys on it.
    canonical_key: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PromptVersion(Base):
    __tablename__ = "prompt_versions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[str] = mapped_column(String, nullable=False)
    system_prompt: Mapped[str] = mapped_column(String, nullable=False)
    developer_prompt: Mapped[str] = mapped_column(String, nullable=False)
    response_schema: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    prompt_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class AgentBuild(Base):
    __tablename__ = "agent_builds"
    __table_args__ = (
        UniqueConstraint(
            "materialization_identity_hash",
            name="uq_agent_builds_materialization_identity_hash",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    model_config_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("model_configs.id"), nullable=False
    )
    prompt_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("prompt_versions.id"), nullable=False
    )
    adapter_version: Mapped[str] = mapped_column(String, nullable=False)
    inference_params: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    version: Mapped[str] = mapped_column(String, nullable=False, server_default="v1", default="v1")
    # These nullable identifiers distinguish new catalog-backed casual builds
    # without forcing a semantic rewrite of legacy admin/scientific identities.
    catalog_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("model_catalog_snapshots.id", ondelete="RESTRICT"),
        nullable=True,
    )
    qualification_tier: Mapped[str | None] = mapped_column(String, nullable=True)
    inference_params_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    materialization_identity_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class CatalogSnapshot(Base):
    """One immutable normalized OpenRouter model-catalog discovery result.

    Discovery happens in the impure OpenRouter sync shell.  The snapshot stores
    the fetch instant and source validators, while the exact normalized model
    payload is represented by immutable :class:`ModelCatalogEntry` children.
    A unique content hash makes a repeated discovery idempotent.
    """

    __tablename__ = "model_catalog_snapshots"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'COMPLETE', 'ERROR')",
            name="ck_model_catalog_snapshots_status",
        ),
        CheckConstraint(
            "length(content_hash) = 64",
            name="ck_model_catalog_snapshots_content_hash_len",
        ),
        Index("ix_catalog_snapshots_status_fetched_at", "status", "fetched_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_etag: Mapped[str | None] = mapped_column(String, nullable=True)
    source_version: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ModelCatalogEntry(Base):
    """One exact normalized model row belonging to a catalog snapshot."""

    __tablename__ = "model_catalog_entries"
    __table_args__ = (
        UniqueConstraint(
            "catalog_snapshot_id",
            "canonical_slug",
            name="uq_model_catalog_entries_snapshot_slug",
        ),
        UniqueConstraint(
            "id",
            "catalog_snapshot_id",
            name="uq_model_catalog_entries_id_snapshot",
        ),
        Index("ix_model_catalog_entries_canonical_slug", "canonical_slug"),
        Index(
            "ix_model_catalog_entries_snapshot_expires_slug",
            "catalog_snapshot_id",
            "expires_at",
            "canonical_slug",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    catalog_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("model_catalog_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    canonical_slug: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    modalities: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    context_length: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pricing_strings: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False)
    pricing_micros: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False)
    supported_parameters: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    provider_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ModelProbeEvidence(Base):
    """Append-only compatibility-probe result reserved for later probe runs."""

    __tablename__ = "model_probe_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["model_catalog_entry_id", "catalog_snapshot_id"],
            ["model_catalog_entries.id", "model_catalog_entries.catalog_snapshot_id"],
            name="fk_model_probe_evidence_entry_snapshot",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "catalog_snapshot_id",
            "model_catalog_entry_id",
            "prompt_hash",
            "schema_hash",
            "probe_suite_version",
            name="uq_model_probe_evidence_probe_key",
        ),
        CheckConstraint(
            "length(prompt_hash) = 64",
            name="ck_model_probe_evidence_prompt_hash_len",
        ),
        CheckConstraint(
            "length(schema_hash) = 64",
            name="ck_model_probe_evidence_schema_hash_len",
        ),
        Index(
            "ix_model_probe_evidence_entry_observed_at",
            "model_catalog_entry_id",
            "observed_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    catalog_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("model_catalog_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    model_catalog_entry_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    prompt_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    probe_suite_version: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class League(Base):
    __tablename__ = "leagues"
    __table_args__ = (
        # The Humans-Included league is one-per-ruleset-and-ranked-mode; a
        # partial unique index scoped to kind=HUMANS_INCLUDED prevents
        # concurrent get_or_create calls from materializing duplicate casual or
        # ranked human leagues without constraining scientific leagues (which
        # legitimately repeat per ruleset).
        Index(
            "uq_league_humans_included_ruleset",
            "ruleset_id",
            "ranked",
            unique=True,
            sqlite_where=text("kind = 'HUMANS_INCLUDED'"),
            postgresql_where=text("kind = 'HUMANS_INCLUDED'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    ranked: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Discriminator (Wave 9): SCIENTIFIC owns the sacred Rating tables;
    # HUMANS_INCLUDED owns the segregated human-rating sibling tables. Defaults to
    # SCIENTIFIC so every existing league row is byte-identical after upgrade.
    kind: Mapped[str] = mapped_column(
        String, nullable=False, default="SCIENTIFIC", server_default="SCIENTIFIC"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    campaign_seed: Mapped[str] = mapped_column(String, nullable=False)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    league_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("leagues.id"), nullable=False)
    format: Mapped[str] = mapped_column(String, nullable=False)
    player_count: Mapped[int] = mapped_column(Integer, nullable=False)
    per_model_game_target: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    leased_by: Mapped[str | None] = mapped_column(String, nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sigma_target: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    rank_stability_k: Mapped[int] = mapped_column(Integer, nullable=False)


class Gauntlet(Base):
    __tablename__ = "gauntlets"
    __table_args__ = (Index("ix_gauntlets_campaign_id", "campaign_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("campaigns.id"), nullable=True
    )
    league_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("leagues.id"), nullable=False)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    prompt_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("prompt_versions.id"), nullable=False
    )
    clone_count: Mapped[int] = mapped_column(Integer, nullable=False)
    gauntlet_seed: Mapped[str] = mapped_column(String, nullable=False)
    ranked: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CampaignPairing(Base):
    __tablename__ = "campaign_pairings"
    __table_args__ = (
        UniqueConstraint("campaign_id", "cell_index", name="uq_campaign_pairing_cell"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("campaigns.id"), nullable=False)
    cell_index: Mapped[int] = mapped_column(Integer, nullable=False)
    roster_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    gauntlet_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("gauntlets.id"), nullable=True
    )


class GauntletRosterSlot(Base):
    __tablename__ = "gauntlet_roster_slots"
    __table_args__ = (UniqueConstraint("gauntlet_id", "slot_index", name="uq_gauntlet_slot"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gauntlet_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("gauntlets.id"), nullable=False)
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=False
    )


class Game(Base):
    __tablename__ = "games"
    __table_args__ = (
        CheckConstraint(
            "(rules_snapshot_json IS NULL AND rules_snapshot_hash IS NULL) "
            "OR (rules_snapshot_json IS NOT NULL AND rules_snapshot_hash IS NOT NULL)",
            name="ck_games_rules_snapshot_pair",
        ),
        CheckConstraint(
            "rules_snapshot_hash IS NULL OR length(rules_snapshot_hash) = 64",
            name="ck_games_rules_snapshot_hash_len",
        ),
        Index("ix_games_pair_id", "pair_id"),
        Index("ix_games_status_lease_expires_at", "status", "lease_expires_at"),
        Index(
            "ix_games_completed_at_is_broadcastable",
            "completed_at",
            "is_broadcastable",
            sqlite_where=text("completed_at IS NOT NULL"),
            postgresql_where=text("completed_at IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    gauntlet_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("gauntlets.id"), nullable=True
    )
    pair_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    pair_leg: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    game_seed: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    terminal_result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_phase: Mapped[str | None] = mapped_column(String, nullable=True)
    event_hash_head: Mapped[str | None] = mapped_column(String, nullable=True)
    broadcast_state: Mapped[str] = mapped_column(
        String, nullable=False, default="HIDDEN", server_default="HIDDEN"
    )
    is_broadcastable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Wave 9 (US-126): per-game human-vs-AI / model-identity disclosure mode.
    # 'ANONYMOUS' is the byte-identical legacy default (and the fail-closed
    # value) so every pre-Wave-9 game persists/loads unchanged; frozen after
    # game start.
    identity_mode: Mapped[str] = mapped_column(
        String, nullable=False, default="ANONYMOUS", server_default="ANONYMOUS"
    )
    leased_by: Mapped[str | None] = mapped_column(String, nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempt_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_kind: Mapped[str | None] = mapped_column(String, nullable=True)
    ranked_source_ip_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    rules_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )
    rules_snapshot_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    # Migration 0076: run metadata for the reporting ledger.
    git_sha: Mapped[str | None] = mapped_column(String, nullable=True)
    git_dirty: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    gateway_base_host: Mapped[str | None] = mapped_column(String, nullable=True)
    gateway_headers: Mapped[dict[str, str] | None] = mapped_column(JSON, nullable=True)
    valid_for_stats: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    valid_for_stats_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    # Migration 0076: failure attribution (``model`` counts against the seat's model,
    # ``infrastructure`` does not) and the responsible seat id, when known.
    failure_class: Mapped[str | None] = mapped_column(String, nullable=True)
    failure_seat: Mapped[str | None] = mapped_column(String, nullable=True)
    failure_detail: Mapped[str | None] = mapped_column(String, nullable=True)


class GameSeat(Base):
    __tablename__ = "game_seats"
    __table_args__ = (
        UniqueConstraint("game_id", "public_player_id", name="uq_game_seat_public_id"),
        UniqueConstraint("game_id", "seat_index", name="uq_game_seat_index"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    public_player_id: Mapped[str] = mapped_column(String, nullable=False)
    seat_index: Mapped[int] = mapped_column(Integer, nullable=False)
    # Nullable since Wave 9 (US-121): a HUMAN seat has no agent build. AI and
    # AI_TAKEOVER seats still populate it (the latter via takeover_agent_build_id
    # for provenance).
    agent_build_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=True
    )
    # Who occupies this seat. 'AI' is the byte-identical legacy default so every
    # pre-Wave-9 game persists/loads unchanged.
    seat_kind: Mapped[str] = mapped_column(
        String, nullable=False, default="AI", server_default="AI"
    )
    role: Mapped[str] = mapped_column(String, nullable=False)
    faction: Mapped[str] = mapped_column(String, nullable=False)
    alive: Mapped[bool] = mapped_column(Boolean, nullable=False)
    death_phase: Mapped[str | None] = mapped_column(String, nullable=True)
    # AI takeover provenance (US-122 emits the canonical event; these columns
    # persist the resolved provenance for analytics/reveal).
    taken_over_at_phase: Mapped[str | None] = mapped_column(String, nullable=True)
    takeover_agent_build_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=True
    )
    # Wave 9 (US-127): a HUMAN seat links to the human principal occupying it.
    # Nullable so AI / AI_TAKEOVER seats (and every legacy row) stay byte-identical.
    occupant_principal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("principals.id"), nullable=True
    )
    # Migration 0076: per-seat run metadata for the reporting ledger.
    params_sent: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    reasoning_effort: Mapped[str | None] = mapped_column(String, nullable=True)
    served_model: Mapped[str | None] = mapped_column(String, nullable=True)


class GameEvent(Base):
    __tablename__ = "game_events"
    __table_args__ = (
        UniqueConstraint("game_id", "sequence", name="uq_game_event_sequence"),
        Index("ix_game_events_game_id", "game_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    phase: Mapped[str] = mapped_column(String, nullable=False)
    visibility: Mapped[str] = mapped_column(String, nullable=False)
    actor_player_id: Mapped[str | None] = mapped_column(String, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    prev_event_hash: Mapped[str] = mapped_column(String, nullable=False)
    event_hash: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class LlmCall(Base):
    __tablename__ = "llm_calls"
    __table_args__ = (
        Index(
            "ix_llm_calls_game_id_agent_build_id_event_id",
            "game_id",
            "agent_build_id",
            "event_id",
        ),
        Index(
            "ix_llm_calls_game_id_raw_response_present",
            "game_id",
            sqlite_where=text("raw_response IS NOT NULL"),
            postgresql_where=text("raw_response IS NOT NULL"),
        ),
        Index(
            "uq_llm_calls_charge_idempotency_key",
            "charge_idempotency_key",
            unique=True,
            sqlite_where=text("charge_idempotency_key IS NOT NULL"),
            postgresql_where=text("charge_idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("game_events.id"), nullable=True
    )
    # ``agent_build_id`` is nullable in v1: the runner currently runs through a
    # single LlmAdapter without a per-seat build mapping. A later story
    # (gauntlet scheduler) will populate it for ranked runs.
    agent_build_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=True
    )
    public_player_id: Mapped[str] = mapped_column(String, nullable=False)
    phase: Mapped[str] = mapped_column(String, nullable=False)
    request_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    request_prompt_hash: Mapped[str] = mapped_column(String, nullable=False)
    raw_response: Mapped[str | None] = mapped_column(String, nullable=True)
    parsed_response: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    error: Mapped[str | None] = mapped_column(String, nullable=True)
    error_kind: Mapped[str | None] = mapped_column(String, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[float | None] = mapped_column(Numeric(asdecimal=False), nullable=True)
    price_basis: Mapped[str | None] = mapped_column(String, nullable=True)
    price_table_version: Mapped[str | None] = mapped_column(String, nullable=True)
    provider_response_id: Mapped[str | None] = mapped_column(String, nullable=True)
    # Migration 0076: call facts that cannot be rebuilt after the run.
    served_model: Mapped[str | None] = mapped_column(String, nullable=True)
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cached_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    finish_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    attempt_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    # Who funds this inference (US-151). 'PLATFORM' is the byte-identical default
    # (human play is platform-absorbed in v1); BYOK_OWNER / SPONSOR_POOL are
    # designed-now-dormant so the cost-tracking row is forward-compatible.
    funding_source: Mapped[str] = mapped_column(
        String, nullable=False, default="PLATFORM", server_default="PLATFORM"
    )
    # US-362 records an immutable settlement identity and integer-micro cost on
    # every billable call.  The key is derived from this row's UUID, not from
    # mutable phase state, so recovery cannot charge the same persisted call
    # twice.
    charge_idempotency_key: Mapped[str | None] = mapped_column(String, nullable=True)
    charge_amount_micros: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # OpenRouter's optional router metadata stays out of core events. Every
    # field remains nullable so legacy and non-OpenRouter call rows retain
    # their exact shape and semantics.
    openrouter_requested_model_slug: Mapped[str | None] = mapped_column(String, nullable=True)
    openrouter_actual_model: Mapped[str | None] = mapped_column(String, nullable=True)
    openrouter_actual_provider: Mapped[str | None] = mapped_column(String, nullable=True)
    openrouter_actual_endpoint: Mapped[str | None] = mapped_column(String, nullable=True)
    openrouter_generation_id: Mapped[str | None] = mapped_column(String, nullable=True)
    openrouter_routing_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    openrouter_catalog_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("model_catalog_snapshots.id", ondelete="RESTRICT"),
        nullable=True,
    )
    openrouter_routing_policy_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class HumanCostAdmission(Base):
    """Finite per-principal/day admission slot claimed before human-lane writes.

    A slot is claimed atomically at create/join/launch admission (US-165). Since
    US-190 a slot is tied to the resulting lobby / lobby member it admitted: when
    that lobby is abandoned (idle auto-cancel) or the member leaves/is kicked the
    slot is RELEASED (``released_at`` set) so the per-day caps count actual
    games/joins, not abandoned attempts. A released slot's ``slot_index`` is free
    to be re-claimed by a later admission for the same principal/day/bucket.
    """

    __tablename__ = "human_cost_admissions"
    __table_args__ = (
        UniqueConstraint(
            "principal_id",
            "admission_day",
            "bucket",
            "slot_index",
            name="uq_human_cost_admission_slot",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    admission_day: Mapped[date] = mapped_column(Date, nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    bucket: Mapped[str] = mapped_column(String, nullable=False)
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    admitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    #: The lobby this admission produced (NULL for a launch slot, or before bind).
    lobby_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("lobbies.id", ondelete="SET NULL"), nullable=True
    )
    #: The lobby member this admission produced (a join/create slot).
    lobby_member_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("lobby_members.id", ondelete="SET NULL"), nullable=True
    )
    #: When non-NULL the slot is released (abandoned/cancelled) and reclaimable.
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HumanInferenceReservation(Base):
    """Atomic inference-$ reservation slot (US-190).

    The per-user/day inference-$ cap and the global cost breaker were previously
    plain SELECT-sum reads compared to a threshold (TOCTOU): concurrent admissions
    all read sub-threshold spend and all passed, overshooting the $ ceiling. This
    table models the remaining $ budget as a finite number of discrete reservation
    slots; each admission claims one slot atomically (unique constraint), so N
    concurrent admits can never exceed the slot count and therefore never overshoot
    the budget. ``scope_key`` is the principal hex for the per-user cap or the
    literal ``"GLOBAL"`` for the breaker (no FK, so the global scope needs no
    sentinel principal row and stays portable across SQLite + Postgres).
    """

    __tablename__ = "human_inference_reservations"
    __table_args__ = (
        UniqueConstraint(
            "scope_key",
            "reservation_day",
            "slot_index",
            name="uq_human_inference_reservation_slot",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    #: Principal hex (per-user) or the literal "GLOBAL" (breaker).
    scope_key: Mapped[str] = mapped_column(String, nullable=False)
    reservation_day: Mapped[date] = mapped_column(Date, nullable=False)
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    lobby_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("lobbies.id", ondelete="SET NULL"), nullable=True
    )
    lobby_member_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("lobby_members.id", ondelete="SET NULL"), nullable=True
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BudgetReservationSlot(Base):
    """Generic atomic budget reservation slot (US-263).

    ``scope_key`` is intentionally opaque so callers can encode a global,
    campaign, or future partitioned budget namespace without schema changes.
    Released rows no longer consume live budget but keep their physical
    ``slot_index`` under the unique constraint, so a later claim picks a fresh
    index while the live-slot count stays capped.
    """

    __tablename__ = "budget_reservation_slots"
    __table_args__ = (
        UniqueConstraint(
            "scope_key",
            "slot_index",
            name="uq_budget_reservation_slot",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    scope_key: Mapped[str] = mapped_column(String, nullable=False)
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    binding_key: Mapped[str | None] = mapped_column(String, nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RatingContext(Base):
    """First-class scoring context keyed only by ``(ruleset_id, kind)``.

    A CANONICAL_TEAM context is metadata for the existing scientific
    ``ratings`` / ``rating_events`` path. PLACEMENT and SOLO_RATE are separate
    contexts whose writes live in sibling tables.
    """

    __tablename__ = "rating_contexts"
    __table_args__ = (
        UniqueConstraint("ruleset_id", "kind", name="uq_rating_context_ruleset_kind"),
        CheckConstraint(
            "kind IN ('CANONICAL_TEAM', 'PLACEMENT', 'SOLO_RATE')",
            name="ck_rating_context_kind",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    is_canonical: Mapped[bool] = mapped_column(Boolean, nullable=False)
    display_label: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Rating(Base):
    __tablename__ = "ratings"
    __table_args__ = (
        UniqueConstraint(
            "league_id",
            "agent_build_id",
            "scope_type",
            "scope_value",
            name="uq_rating_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    league_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("leagues.id"), nullable=False)
    # Additive context marker (US-171). The scientific reach path remains
    # ``league_id`` + League.kind; this nullable FK is never a bypass.
    ruleset_id: Mapped[str | None] = mapped_column(String, nullable=True)
    rating_context_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("rating_contexts.id"), nullable=True
    )
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(String, nullable=False)
    scope_value: Mapped[str] = mapped_column(String, nullable=False)
    mu: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    sigma: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    conservative_score: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    games: Mapped[int] = mapped_column(Integer, nullable=False)
    last_game_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    key_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    key_prefix: Mapped[str] = mapped_column(String, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    label: Mapped[str] = mapped_column(String, nullable=False)
    submission_public_key: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IngestedGame(Base):
    __tablename__ = "ingested_games"
    __table_args__ = (UniqueConstraint("game_id", name="uq_ingested_games_game_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[str] = mapped_column(String, nullable=False)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    league_id: Mapped[str | None] = mapped_column(String, nullable=True)
    gauntlet_id: Mapped[str | None] = mapped_column(String, nullable=True)
    tip_hash: Mapped[str] = mapped_column(String, nullable=False)
    signer_fingerprint: Mapped[str | None] = mapped_column(String, nullable=True)
    verification_status: Mapped[str] = mapped_column(String, nullable=False)
    submitter_key_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("api_keys.id"), nullable=True
    )
    bundle: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class SchedulerHeartbeat(Base):
    __tablename__ = "scheduler_heartbeats"

    worker_id: Mapped[str] = mapped_column(String, primary_key=True)
    beat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RateLimitBucket(Base):
    __tablename__ = "rate_limit_buckets"

    key_hash: Mapped[str] = mapped_column(String, primary_key=True)
    window_start: Mapped[int] = mapped_column(Integer, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False)


class RatingEvent(Base):
    __tablename__ = "rating_events"
    __table_args__ = (
        UniqueConstraint(
            "game_id",
            "agent_build_id",
            "scope_type",
            "scope_value",
            "public_player_id",
            name="uq_rating_event_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    league_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("leagues.id"), nullable=False)
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    ruleset_id: Mapped[str | None] = mapped_column(String, nullable=True)
    rating_context_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("rating_contexts.id"), nullable=True
    )
    game_seed: Mapped[str | None] = mapped_column(String, nullable=True)
    team_outcome: Mapped[str | None] = mapped_column(String, nullable=True)
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=False
    )
    public_player_id: Mapped[str | None] = mapped_column(String, nullable=True)
    scope_type: Mapped[str] = mapped_column(String, nullable=False)
    scope_value: Mapped[str] = mapped_column(String, nullable=False)
    before_mu: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    before_sigma: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    after_mu: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    after_sigma: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PlacementRating(Base):
    """OpenSkill rating rows for non-canonical placement contexts."""

    __tablename__ = "placement_ratings"
    __table_args__ = (
        UniqueConstraint(
            "rating_context_id",
            "agent_build_id",
            "scope_type",
            "scope_value",
            name="uq_placement_rating_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    rating_context_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("rating_contexts.id"), nullable=False
    )
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(String, nullable=False)
    scope_value: Mapped[str] = mapped_column(String, nullable=False)
    mu: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    sigma: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    conservative_score: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    games: Mapped[int] = mapped_column(Integer, nullable=False)
    last_game_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PlacementRatingEvent(Base):
    """Audit rows for placement-context OpenSkill updates."""

    __tablename__ = "placement_rating_events"
    __table_args__ = (
        UniqueConstraint(
            "game_id",
            "agent_build_id",
            "scope_type",
            "scope_value",
            "public_player_id",
            name="uq_placement_rating_event_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    rating_context_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("rating_contexts.id"), nullable=False
    )
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    game_seed: Mapped[str] = mapped_column(String, nullable=False)
    team_outcome: Mapped[str] = mapped_column(String, nullable=False)
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=False
    )
    public_player_id: Mapped[str | None] = mapped_column(String, nullable=True)
    scope_type: Mapped[str] = mapped_column(String, nullable=False)
    scope_value: Mapped[str] = mapped_column(String, nullable=False)
    before_mu: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    before_sigma: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    after_mu: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    after_sigma: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class SoloRateRating(Base):
    """Per-role success-rate rows for SOLO_RATE contexts."""

    __tablename__ = "solo_rate_ratings"
    __table_args__ = (
        UniqueConstraint(
            "rating_context_id",
            "agent_build_id",
            "scope_type",
            "scope_value",
            name="uq_solo_rate_rating_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    rating_context_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("rating_contexts.id"), nullable=False
    )
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(String, nullable=False)
    scope_value: Mapped[str] = mapped_column(String, nullable=False)
    successes: Mapped[int] = mapped_column(Integer, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    posterior_alpha: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    posterior_beta: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    mean_success_rate: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class SoloRateRatingEvent(Base):
    """Audit rows for SOLO_RATE success/attempt updates."""

    __tablename__ = "solo_rate_rating_events"
    __table_args__ = (
        UniqueConstraint(
            "game_id",
            "agent_build_id",
            "scope_type",
            "scope_value",
            "public_player_id",
            name="uq_solo_rate_rating_event_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    rating_context_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("rating_contexts.id"), nullable=False
    )
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    game_seed: Mapped[str] = mapped_column(String, nullable=False)
    outcome_label: Mapped[str] = mapped_column(String, nullable=False)
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=False
    )
    public_player_id: Mapped[str | None] = mapped_column(String, nullable=True)
    scope_type: Mapped[str] = mapped_column(String, nullable=False)
    scope_value: Mapped[str] = mapped_column(String, nullable=False)
    succeeded: Mapped[bool] = mapped_column(Boolean, nullable=False)
    before_successes: Mapped[int] = mapped_column(Integer, nullable=False)
    before_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    after_successes: Mapped[int] = mapped_column(Integer, nullable=False)
    after_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class HumanRating(Base):
    """Sibling of :class:`Rating` for the ranked humans-included league.

    Mirrors the scientific ``ratings`` row shape but is keyed by
    ``human_player_id`` (a human principal reference) instead of an agent build.
    Ranked human-lane games may write this table; casual games still write
    neither this table nor the scientific ``ratings`` table.
    """

    __tablename__ = "human_rating"
    __table_args__ = (
        UniqueConstraint(
            "league_id",
            "human_player_id",
            "scope_type",
            "scope_value",
            name="uq_human_rating_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    league_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("leagues.id"), nullable=False)
    human_player_id: Mapped[str] = mapped_column(String, nullable=False)
    scope_type: Mapped[str] = mapped_column(String, nullable=False)
    scope_value: Mapped[str] = mapped_column(String, nullable=False)
    mu: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    sigma: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    conservative_score: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    games: Mapped[int] = mapped_column(Integer, nullable=False)
    last_game_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    quarantined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class HumanRatingEvent(Base):
    """Sibling of :class:`RatingEvent` for ranked humans-included games.

    Mirrors the scientific ``rating_events`` audit-row shape but is keyed by
    ``human_player_id`` instead of an agent build.
    """

    __tablename__ = "human_rating_event"
    __table_args__ = (
        UniqueConstraint(
            "game_id",
            "human_player_id",
            "scope_type",
            "scope_value",
            name="uq_human_rating_event_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    league_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("leagues.id"), nullable=False)
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    human_player_id: Mapped[str] = mapped_column(String, nullable=False)
    public_player_id: Mapped[str | None] = mapped_column(String, nullable=True)
    scope_type: Mapped[str] = mapped_column(String, nullable=False)
    scope_value: Mapped[str] = mapped_column(String, nullable=False)
    before_mu: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    before_sigma: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    after_mu: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    after_sigma: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class RankedWriteAudit(Base):
    """Append-only provenance for ranked human-rating write decisions."""

    __tablename__ = "ranked_write_audit"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('APPLIED', 'REFUSED')",
            name="ck_ranked_write_audit_decision",
        ),
        Index(
            "uq_ranked_write_audit_applied_game_human",
            "game_id",
            "human_player_id",
            unique=True,
            sqlite_where=text("decision = 'APPLIED' AND human_player_id IS NOT NULL"),
            postgresql_where=text("decision = 'APPLIED' AND human_player_id IS NOT NULL"),
        ),
        Index(
            "uq_ranked_write_audit_refused_game_reason",
            "game_id",
            "reason",
            unique=True,
            sqlite_where=text("decision = 'REFUSED' AND human_player_id IS NULL"),
            postgresql_where=text("decision = 'REFUSED' AND human_player_id IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    human_player_id: Mapped[str | None] = mapped_column(String, nullable=True)
    league_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("leagues.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    flag_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class RankedGameExclusion(Base):
    """Manual exclusion of one ranked game from one human rating history."""

    __tablename__ = "ranked_game_exclusions"
    __table_args__ = (
        Index(
            "uq_ranked_game_exclusions_principal_game",
            "principal_id",
            "game_id",
            unique=True,
        ),
        Index("ix_ranked_game_exclusions_game_id", "game_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id"), nullable=False
    )
    human_player_id: Mapped[str] = mapped_column(String, nullable=False)
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class RankedRatingRollbackAudit(Base):
    """Idempotent append-only audit row for a manual ranked-rating rollback."""

    __tablename__ = "ranked_rating_rollback_audit"
    __table_args__ = (
        Index(
            "uq_ranked_rating_rollback_audit_principal_hash",
            "principal_id",
            "exclusion_hash",
            unique=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id"), nullable=False
    )
    human_player_id: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    excluded_game_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    exclusion_hash: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class RankedGameSignal(Base):
    """Append-only per-game ranked human telemetry for manual anti-cheat review."""

    __tablename__ = "ranked_game_signals"
    __table_args__ = (
        Index("uq_ranked_game_signals_game_id", "game_id", unique=True),
        Index("ix_ranked_game_signals_source_ip_hash", "source_ip_hash"),
        Index("ix_ranked_game_signals_human_principal_id", "human_principal_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("games.id"), nullable=False)
    human_principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id"), nullable=False
    )
    source_ip_hash: Mapped[str] = mapped_column(String, nullable=False)
    session_fingerprint_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    winner: Mapped[str] = mapped_column(String, nullable=False)
    faction: Mapped[str] = mapped_column(String, nullable=False)
    signals: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class RankedFlag(Base):
    """Read-side advisory ranked anti-cheat flag for manual review."""

    __tablename__ = "ranked_flags"
    __table_args__ = (
        CheckConstraint(
            "severity IN ('low', 'medium', 'high')",
            name="ck_ranked_flags_severity",
        ),
        Index(
            "uq_ranked_flags_kind_principal_evidence_hash",
            "kind",
            "principal_id",
            "evidence_hash",
            unique=True,
        ),
        Index("ix_ranked_flags_kind", "kind"),
        Index("ix_ranked_flags_severity", "severity"),
        Index("ix_ranked_flags_principal_id", "principal_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    principal_id: Mapped[str] = mapped_column(String, nullable=False)
    severity: Mapped[str] = mapped_column(String, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    evidence_hash: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class RankedBan(Base):
    """Manual ranked ban/suspension anchored to an account and optional email hash."""

    __tablename__ = "ranked_ban"
    __table_args__ = (
        CheckConstraint("kind IN ('ban', 'suspension')", name="ck_ranked_ban_kind"),
        Index("ix_ranked_ban_principal_id", "principal_id"),
        Index("ix_ranked_ban_email_hash", "email_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id"), nullable=False
    )
    email_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    created_by: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lifted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScheduledGauntlet(Base):
    """A cron-scheduled recurring heterogeneous tournament (US-085)."""

    __tablename__ = "scheduled_gauntlets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    schedule_cron: Mapped[str] = mapped_column(String, nullable=False)
    # Serialized US-084 roster spec: {"league_id": <uuid>, "roster": {"P01": <uuid>, ...}}.
    roster_spec_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    n_games: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cost_cap_usd: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_gauntlet_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("gauntlets.id"), nullable=True
    )
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class BehavioralEvaluation(Base):
    """Post-game LLM judge behavioral evaluation for a specific player seat (Wave 6)."""

    __tablename__ = "behavioral_evaluations"
    __table_args__ = (
        UniqueConstraint("game_id", "public_player_id", name="uq_behavioral_eval_seat"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    )
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id", ondelete="CASCADE"), nullable=False
    )
    public_player_id: Mapped[str] = mapped_column(String, nullable=False)
    persuasion_score: Mapped[int] = mapped_column(Integer, nullable=False)
    deception_score: Mapped[int] = mapped_column(Integer, nullable=False)
    logical_consistency_score: Mapped[int] = mapped_column(Integer, nullable=False)
    social_heuristics_score: Mapped[int] = mapped_column(Integer, nullable=False)
    written_feedback: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class AnalyticsAggregate(Base):
    """Per-agent analytics aggregate keyed by (ruleset_id, agent_build_id, version) (US-102).

    Materialized by ``padrino.analytics.deterministic.compute_game_analytics``
    rolled up across all games an agent participated in.  JSON columns store
    serialized ``RoleWinRate`` and ``SurvivalPoint`` lists.
    """

    __tablename__ = "analytics_aggregates"
    __table_args__ = (
        UniqueConstraint("ruleset_id", "agent_build_id", "version", name="uq_analytics_aggregate"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[str] = mapped_column(String, nullable=False)
    games_played: Mapped[int] = mapped_column(Integer, nullable=False)
    role_win_rates_json: Mapped[str] = mapped_column(String, nullable=False)
    voting_total_votes: Mapped[int] = mapped_column(Integer, nullable=False)
    voting_accurate_votes: Mapped[int] = mapped_column(Integer, nullable=False)
    survival_curve_json: Mapped[str] = mapped_column(String, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class HumanPlayerStats(Base):
    """Per-human deterministic play-history aggregate keyed by (ruleset_id, principal_id) (US-145).

    Materialized by
    :func:`padrino.analytics.deterministic.compute_participant_stats` rolled up
    across every COMPLETED human-lane game (a seat the principal occupied) of the
    ruleset.  This is the casual humans-included stats surface only: it is NEVER
    written for scientific-league (AI-only) games and is separate from ranked
    human ELO in ``human_rating``.

    Counts (not floats) are persisted so re-running a recompute is idempotent
    under the ``(ruleset_id, principal_id)`` unique constraint and so rates are
    derived on read.  ``role_win_rates_json`` /  ``faction_win_rates_json`` store
    serialized ``{name, wins, games}`` lists.
    """

    __tablename__ = "human_player_stats"
    __table_args__ = (UniqueConstraint("ruleset_id", "principal_id", name="uq_human_player_stats"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    games: Mapped[int] = mapped_column(Integer, nullable=False)
    wins: Mapped[int] = mapped_column(Integer, nullable=False)
    draws: Mapped[int] = mapped_column(Integer, nullable=False)
    losses: Mapped[int] = mapped_column(Integer, nullable=False)
    role_win_rates_json: Mapped[str] = mapped_column(String, nullable=False)
    faction_win_rates_json: Mapped[str] = mapped_column(String, nullable=False)
    survived_games: Mapped[int] = mapped_column(Integer, nullable=False)
    voting_total_votes: Mapped[int] = mapped_column(Integer, nullable=False)
    voting_accurate_votes: Mapped[int] = mapped_column(Integer, nullable=False)
    detection_total: Mapped[int] = mapped_column(Integer, nullable=False)
    detection_accurate: Mapped[int] = mapped_column(Integer, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class MaterializedGameAnalytics(Base):
    """Per-game deterministic analytics + claim analysis, computed once at RECENT (US-120).

    Keyed by ``game_id`` (one row per game).  The stored ``analytics_json`` is
    the full, outcome-revealing ``PublicGameAnalyticsResponse`` payload (winner
    and role_win_rates included) — it is only served for RECENT games, whose
    outcome is already public, so persisting the spoiler fields is safe.  LIVE
    games keep the existing on-the-fly spoiler-safe path and never read this row.
    Materialized on ``mark_recent`` instead of re-deriving the full event log on
    every recap request.
    """

    __tablename__ = "materialized_game_analytics"

    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True
    )
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    analytics_json: Mapped[str] = mapped_column(String, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class HumanChatMessage(Base):
    """Out-of-band sidecar for human free-text chat, OFF the hash chain (US-123).

    Human chat is personally-identifiable (PII) and must be erasable for GDPR.
    Putting the raw text inside a hash-chained ``game_events`` row would make
    erasure mathematically impossible without breaking deterministic replay, so
    the raw text lives ONLY here. The paired ``PublicMessageSubmitted`` /
    ``PrivateMessageSubmitted`` core event carries only an opaque ``content_ref``
    (a sha256), so redacting a sidecar row never changes any ``event_hash``.

    ``sequence`` pairs with the ``game_events.sequence`` of the message event, so
    a released/masked human message is reconstructable by joining on
    (``game_id``, ``sequence``). ``redact`` nulls ``raw_text``/``cleaned_text``
    and flips ``redacted`` without touching ``game_events``.
    """

    __tablename__ = "human_chat_messages"
    __table_args__ = (
        UniqueConstraint("game_id", "sequence", name="uq_human_chat_message_sequence"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    public_player_id: Mapped[str] = mapped_column(String, nullable=False)
    raw_text: Mapped[str | None] = mapped_column(String, nullable=True)
    cleaned_text: Mapped[str | None] = mapped_column(String, nullable=True)
    redacted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class HumanChatSequenceCounter(Base):
    """Atomic per-game allocator for human-chat sidecar sequence reservations."""

    __tablename__ = "human_chat_sequence_counters"

    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True
    )
    next_sequence: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )


class Principal(Base):
    """A browser-human identity, completely separate from API-key auth (US-127).

    A principal is either a ``guest`` (created on first contact from an invite
    link, no signup) or an ``account`` (upgraded via OAuth in US-129). It carries
    no scope and is never reachable from the ``api_keys`` auth path — a guest
    cookie grants zero API scope and an API key grants zero human identity.
    ``deleted_at`` supports GDPR erasure without a hard delete.
    """

    __tablename__ = "principals"
    __table_args__ = (
        Index(
            "uq_principals_ranked_handle_normalized",
            "ranked_handle_normalized",
            unique=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String, nullable=True)
    ranked_handle: Mapped[str | None] = mapped_column(String, nullable=True)
    ranked_handle_normalized: Mapped[str | None] = mapped_column(String, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class HumanSession(Base):
    """A browser session bound to a :class:`Principal` (US-127).

    The opaque session token is NEVER persisted: only its sha256 digest lives in
    ``session_hash`` and is compared with a constant-time comparison. ``kind``
    distinguishes a guest cookie from an account cookie. A session is invalid
    once ``revoked_at`` is set or ``expires_at`` is in the past.
    """

    __tablename__ = "human_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    session_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProviderCredential(Base):
    """An encrypted, principal-owned provider credential (US-353).

    The credential value is deliberately represented only by an authenticated
    encryption envelope.  A revoked or GDPR-erased row retains safe lifecycle
    metadata but clears both envelope bytes, so a past connection cannot be
    resurrected from this table.  The impure credentials service owns every
    encrypt/decrypt operation; this ORM model never carries plaintext.
    """

    __tablename__ = "provider_credentials"
    __table_args__ = (
        CheckConstraint(
            "revoked_at IS NOT NULL OR (ciphertext IS NOT NULL AND nonce IS NOT NULL)",
            name="ck_provider_credentials_active_envelope",
        ),
        Index(
            "uq_provider_credentials_active_principal_provider",
            "principal_id",
            "provider",
            unique=True,
            sqlite_where=text("revoked_at IS NULL"),
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String, nullable=False)
    ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    nonce: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    key_version: Mapped[str] = mapped_column(String, nullable=False)
    display_suffix: Mapped[str] = mapped_column(String, nullable=False)
    label: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        """Return a lifecycle-only representation without encryption bytes."""
        return (
            "ProviderCredential("
            f"id={self.id!s}, principal_id={self.principal_id!s}, provider={self.provider!r}, "
            f"revoked_at={self.revoked_at!r})"
        )


class OpenRouterPlatformSubkey(Base):
    """An encrypted, account-scoped inference key minted by a management key.

    This table intentionally has no management credential reference or raw key
    material.  ``upstream_key_hash`` is the only durable management handle;
    it permits best-effort disable/delete without turning the database into a
    second source of deploy credentials.  A disabled/revoked row clears its
    envelope so it cannot be selected for an inference call.
    """

    __tablename__ = "openrouter_platform_subkeys"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ACTIVE', 'DISABLED', 'REVOKED')",
            name="ck_openrouter_platform_subkeys_status",
        ),
        CheckConstraint(
            "limit_micros >= 0",
            name="ck_openrouter_platform_subkeys_limit_non_negative",
        ),
        CheckConstraint(
            "length(upstream_key_hash) = 64",
            name="ck_openrouter_platform_subkeys_upstream_hash_len",
        ),
        CheckConstraint(
            "length(request_hash) = 64",
            name="ck_openrouter_platform_subkeys_request_hash_len",
        ),
        CheckConstraint(
            "status != 'ACTIVE' OR (ciphertext IS NOT NULL AND nonce IS NOT NULL)",
            name="ck_openrouter_platform_subkeys_active_envelope",
        ),
        Index(
            "uq_openrouter_platform_subkeys_active_principal",
            "principal_id",
            unique=True,
            sqlite_where=text("status = 'ACTIVE'"),
            postgresql_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "ix_openrouter_platform_subkeys_principal_status",
            "principal_id",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    nonce: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    key_version: Mapped[str] = mapped_column(String, nullable=False)
    upstream_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    key_name: Mapped[str] = mapped_column(String, nullable=False)
    display_suffix: Mapped[str] = mapped_column(String, nullable=False)
    label: Mapped[str | None] = mapped_column(String, nullable=True)
    limit_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    allowed_models: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    allowlist_enforced_upstream: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="ACTIVE")
    provisioned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        """Return only lifecycle metadata, never envelope or management facts."""
        return (
            "OpenRouterPlatformSubkey("
            f"id={self.id!s}, principal_id={self.principal_id!s}, status={self.status!r}, "
            f"upstream_key_hash=<redacted>)"
        )


class OpenRouterPkceFlow(Base):
    """Short-lived, single-use OpenRouter connection-flow state (US-353).

    The browser/server exchange retains the raw PKCE verifier in neither this
    row nor a game record.  This table keeps only hashes that bind a signed
    callback state to its verifier, then records a successful claim with
    ``consumed_at``.  The repository performs the conditional single-use
    update before an OAuth code exchange begins.
    """

    __tablename__ = "openrouter_pkce_flows"
    __table_args__ = (
        UniqueConstraint("state_hash", name="uq_openrouter_pkce_flows_state_hash"),
        CheckConstraint(
            "length(state_hash) = 64",
            name="ck_openrouter_pkce_flows_state_hash_len",
        ),
        CheckConstraint(
            "length(verifier_binding_hash) = 64",
            name="ck_openrouter_pkce_flows_verifier_binding_hash_len",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    state_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    verifier_binding_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    def __repr__(self) -> str:
        """Avoid exposing signed state or verifier-binding material in diagnostics."""
        return (
            "OpenRouterPkceFlow("
            f"id={self.id!s}, principal_id={self.principal_id!s}, "
            f"expires_at={self.expires_at!r}, consumed_at={self.consumed_at!r})"
        )


class PromotionalCreditReservation(Base):
    """Mutable allocation state backed by append-only promotional-credit entries.

    The reservation is deliberately separate from the wallet ledger: it records
    how one accepted game quote is progressing, while holds, charges, and
    releases remain immutable ledger movements.  Every monetary field is an
    integer count of USD micros; no floating-point balance lives in this table.
    """

    __tablename__ = "promotional_credit_reservations"
    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_promotional_credit_reservations_idempotency_key",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'SETTLED', 'CANCELLED')",
            name="ck_promotional_credit_reservations_status",
        ),
        CheckConstraint(
            "reserved_micros >= 0 AND consumed_micros >= 0 AND released_micros >= 0",
            name="ck_promotional_credit_reservations_non_negative_micros",
        ),
        CheckConstraint(
            "consumed_micros + released_micros <= reserved_micros",
            name="ck_promotional_credit_reservations_accounted_micros",
        ),
        CheckConstraint(
            "length(estimate_hash) = 64",
            name="ck_promotional_credit_reservations_estimate_hash_len",
        ),
        CheckConstraint(
            "length(catalog_hash) = 64",
            name="ck_promotional_credit_reservations_catalog_hash_len",
        ),
        CheckConstraint(
            "length(rules_hash) = 64",
            name="ck_promotional_credit_reservations_rules_hash_len",
        ),
        CheckConstraint(
            "completion_reserve_per_game_cap_micros IS NULL "
            "OR completion_reserve_per_game_cap_micros >= 0",
            name="ck_promotional_credit_reservations_completion_cap_non_negative",
        ),
        CheckConstraint(
            "(completion_reserve_per_game_cap_micros IS NULL "
            "AND completion_reserve_unfunded_policy IS NULL) "
            "OR (completion_reserve_per_game_cap_micros IS NOT NULL "
            "AND completion_reserve_unfunded_policy IN ('COERCE', 'NO_CONTEST'))",
            name="ck_promotional_credit_reservations_completion_policy_pair",
        ),
        Index(
            "uq_promotional_credit_reservations_active_game",
            "game_id",
            unique=True,
            sqlite_where=text("status = 'ACTIVE' AND game_id IS NOT NULL"),
            postgresql_where=text("status = 'ACTIVE' AND game_id IS NOT NULL"),
        ),
        Index(
            "uq_promotional_credit_reservations_active_lobby",
            "lobby_id",
            unique=True,
            sqlite_where=text("status = 'ACTIVE' AND lobby_id IS NOT NULL"),
            postgresql_where=text("status = 'ACTIVE' AND lobby_id IS NOT NULL"),
        ),
        Index("ix_promotional_credit_reservations_principal_status", "principal_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="RESTRICT"), nullable=False
    )
    lobby_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("lobbies.id", ondelete="RESTRICT"), nullable=True
    )
    game_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="RESTRICT"), nullable=True
    )
    estimate_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    catalog_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    rules_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reserved_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    consumed_micros: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    released_micros: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String, nullable=False, default="ACTIVE")
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    reserved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    terminal_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # US-361 freezes the per-game reserve policy at admission.  These nullable
    # columns keep pre-Wave-15 reservations readable; new platform-funded
    # reservations populate both fields before any game row is created.
    completion_reserve_per_game_cap_micros: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    completion_reserve_unfunded_policy: Mapped[str | None] = mapped_column(String, nullable=True)


class PromotionalCreditLedgerEntry(Base):
    """One immutable debit or credit in a principal's promotional wallet.

    A signed ``amount_micros`` avoids a floating-point or mutable balance
    column.  The database fixes the permitted sign for each operational entry
    type, so a malformed grant or release cannot accidentally debit a player.
    """

    __tablename__ = "promotional_credit_ledger_entries"
    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_promotional_credit_ledger_entries_idempotency_key",
        ),
        CheckConstraint(
            "entry_type IN ('GRANT', 'RESERVATION', 'CHARGE', 'RELEASE', 'ADJUSTMENT')",
            name="ck_promotional_credit_ledger_entries_type",
        ),
        CheckConstraint(
            "(entry_type IN ('GRANT', 'RELEASE') AND amount_micros > 0) "
            "OR (entry_type IN ('RESERVATION', 'CHARGE') AND amount_micros < 0) "
            "OR (entry_type = 'ADJUSTMENT' AND amount_micros != 0)",
            name="ck_promotional_credit_ledger_entries_amount_sign",
        ),
        Index(
            "uq_promotional_credit_ledger_entries_promo_grant_principal",
            "principal_id",
            unique=True,
            sqlite_where=text("entry_type = 'GRANT'"),
            postgresql_where=text("entry_type = 'GRANT'"),
        ),
        Index(
            "ix_promotional_credit_ledger_entries_principal_created_at",
            "principal_id",
            "created_at",
        ),
        Index("ix_promotional_credit_ledger_entries_reservation_id", "reservation_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="RESTRICT"), nullable=False
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("promotional_credit_reservations.id", ondelete="RESTRICT"),
        nullable=True,
    )
    game_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="RESTRICT"), nullable=True
    )
    entry_type: Mapped[str] = mapped_column(String, nullable=False)
    amount_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OperatorCompletionReserveLedgerEntry(Base):
    """Separate operator-owned settlement entries for frozen-model estimate misses.

    This ledger intentionally has no principal or credential reference.  A
    completion charge carries only the affected game, canonical model slug, and
    estimate-miss magnitude, allowing operational accounting without exposing
    player identity on any public surface.
    """

    __tablename__ = "operator_completion_reserve_ledger_entries"
    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_operator_completion_reserve_ledger_entries_idempotency_key",
        ),
        CheckConstraint(
            "entry_type IN ('ALLOCATION', 'CHARGE', 'ADJUSTMENT')",
            name="ck_operator_completion_reserve_ledger_entries_type",
        ),
        CheckConstraint(
            "(entry_type = 'ALLOCATION' AND amount_micros > 0) "
            "OR (entry_type = 'CHARGE' AND amount_micros < 0) "
            "OR (entry_type = 'ADJUSTMENT' AND amount_micros != 0)",
            name="ck_operator_completion_reserve_ledger_entries_amount_sign",
        ),
        CheckConstraint(
            "estimate_miss_micros >= 0",
            name="ck_operator_completion_reserve_ledger_entries_non_negative_miss",
        ),
        CheckConstraint(
            "entry_type != 'CHARGE' OR "
            "(game_id IS NOT NULL AND model_slug IS NOT NULL AND estimate_miss_micros > 0)",
            name="ck_operator_completion_reserve_ledger_entries_charge_attrib",
        ),
        Index(
            "ix_operator_completion_reserve_ledger_entries_game_id",
            "game_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="RESTRICT"), nullable=True
    )
    entry_type: Mapped[str] = mapped_column(String, nullable=False)
    amount_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    estimate_miss_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    model_slug: Mapped[str | None] = mapped_column(String, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OperatorCompletionReserveCursor(Base):
    """A transactional cap cursor; the reserve ledger remains the money authority.

    The cursor only serializes global and per-game cap claims under concurrent
    writers.  ``charged_micros`` is reconciled from the append-only ledger after
    recovery, so it is never exposed as an operator balance.
    """

    __tablename__ = "operator_completion_reserve_cursors"
    __table_args__ = (
        CheckConstraint(
            "charged_micros >= 0",
            name="ck_operator_completion_reserve_cursors_non_negative_charged",
        ),
    )

    scope_key: Mapped[str] = mapped_column(String, primary_key=True)
    charged_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OperatorCompletionReserveSettlement(Base):
    """Idempotent, secret-free split of one platform call across funding caps."""

    __tablename__ = "operator_completion_reserve_settlements"
    __table_args__ = (
        UniqueConstraint(
            "idempotency_key",
            name="uq_operator_completion_reserve_settlements_idempotency_key",
        ),
        CheckConstraint(
            "call_cost_micros >= 0 AND promotional_charge_micros >= 0 "
            "AND completion_reserve_charge_micros >= 0 AND unfunded_micros >= 0",
            name="ck_operator_completion_reserve_settlements_non_negative_micros",
        ),
        CheckConstraint(
            "promotional_charge_micros + completion_reserve_charge_micros + unfunded_micros "
            "= call_cost_micros",
            name="ck_operator_completion_reserve_settlements_conservation",
        ),
        CheckConstraint(
            "unfunded_policy IN ('COERCE', 'NO_CONTEST')",
            name="ck_operator_completion_reserve_settlements_unfunded_policy",
        ),
        Index(
            "ix_operator_completion_reserve_settlements_game_id",
            "game_id",
        ),
        Index(
            "uq_operator_completion_reserve_settlements_llm_call",
            "llm_call_id",
            unique=True,
            sqlite_where=text("llm_call_id IS NOT NULL"),
            postgresql_where=text("llm_call_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="RESTRICT"), nullable=False
    )
    reservation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("promotional_credit_reservations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    llm_call_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("llm_calls.id", ondelete="RESTRICT"),
        nullable=True,
    )
    model_slug: Mapped[str] = mapped_column(String, nullable=False)
    call_cost_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    promotional_charge_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    completion_reserve_charge_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    unfunded_micros: Mapped[int] = mapped_column(Integer, nullable=False)
    unfunded_policy: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OAuthIdentity(Base):
    """A provider account linked to an account :class:`Principal` (US-129).

    Keyed by (``provider``, ``subject``) so an OAuth sign-in is find-or-create:
    a repeat sign-in resolves the same account principal across sessions and
    devices. Only the stable provider ``subject`` plus provider-asserted email
    verification facts are persisted — provider access tokens are NEVER stored
    beyond completing the exchange. There is no friends graph and no multi-account
    merge in v1.
    """

    __tablename__ = "oauth_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_oauth_identity_provider_subject"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    subject: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str | None] = mapped_column(String, nullable=True)
    email_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class OAuthConsumedFlow(Base):
    """A spent OAuth authorization flow, for single-use replay resistance (US-202).

    OAuth ``state``/``nonce`` are stateless signed tokens with no server-side
    single-use ledger, so within the short flow-cookie TTL the same
    ``(state cookie, code)`` pair could be replayed and the only block on a second
    session was the upstream provider invalidating the authorization code on first
    redemption (a provider-dependent defense). This row records the per-flow unique
    token (the ``flow`` claim embedded in the signed state) the moment the callback
    begins the code exchange. The callback inserts-or-rejects atomically
    (``INSERT ... ON CONFLICT DO NOTHING``) BEFORE the exchange, so a replayed flow
    fails closed independent of provider behavior.

    This is short-lived auth metadata (not game state, so the hash-chain rules do
    not apply): rows older than the flow TTL are inert and may be swept.
    """

    __tablename__ = "oauth_consumed_flows"
    __table_args__ = (Index("ix_oauth_consumed_flows_consumed_at", "consumed_at"),)

    flow: Mapped[str] = mapped_column(String, primary_key=True)
    consumed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class HumanConsent(Base):
    """An append-only record of a human accepting a legal document (US-130).

    A human must accept Terms (``TOS``), Privacy (``PRIVACY``), and confirm they
    are 16+ (``AGE_GATE``) before sending any action or chat. One combined tap
    records all three kinds at their current ``document_version``. Rows are NEVER
    updated or deleted in place — a fresh acceptance (e.g. after a document
    version bump that re-prompts) appends new rows, so consent history is a
    complete audit trail. ``source_ip_hash`` is an optional sha256 of the
    accepting client's IP (never the raw IP), supporting abuse review without
    storing PII.

    Consent is enforced in the api/runner shell, NEVER in the pure core: the
    first human action or chat submission is rejected unless a current consent
    for every required document kind exists for the principal.
    """

    __tablename__ = "human_consents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    subject_principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    document_kind: Mapped[str] = mapped_column(String, nullable=False)
    document_version: Mapped[str] = mapped_column(String, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    source_ip_hash: Mapped[str | None] = mapped_column(String, nullable=True)


class HumanGameRuntime(Base):
    """Durable, rehydratable live scaffolding for an in-progress human game (US-131).

    A human-lane game can last minutes to hours, so a process restart must not
    lose it. This row holds the *impure* live runner scaffolding — the current
    ``phase``, the wall-clock ``deadline_at`` for that phase, and an opaque
    ``buffer_snapshot`` of in-flight per-seat human submissions awaiting release
    — plus an optional validated state/log cache used to avoid full-log reads on
    every human request. It is keyed one-to-one by ``game_id``.

    The hash-chained ``game_events`` log remains authoritative (hard rule 4).
    The cache is accepted only when its sequence/hash head still matches the DB
    chain; if it disagrees with the event log, callers fall back to verified
    replay. This uses the existing async DB — there is no Redis (stack rule).
    """

    __tablename__ = "human_game_runtime"

    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True
    )
    phase: Mapped[str] = mapped_column(String, nullable=False)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    buffer_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    state_cache: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class HumanSeatPresence(Base):
    """Per-seat human presence heartbeat for disconnect-grace takeover (US-162).

    This row is live transport metadata only. The game remains replayable from
    the hash-chained event log; presence only lets the impure human worker lane
    decide when a dropped human seat has exceeded the reconnect grace window and
    should be silently taken over by a curated AI.
    """

    __tablename__ = "human_seat_presence"
    __table_args__ = (
        UniqueConstraint("game_id", "public_player_id", name="uq_human_seat_presence"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    )
    public_player_id: Mapped[str] = mapped_column(String, nullable=False)
    connected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class HumanActionSubmission(Base):
    """An authenticated human's structured action for one seat/phase (US-134).

    A human submits a structured ``Action`` (``type`` + optional ``target``,
    exactly :class:`padrino.core.engine.actions.Action`) over an authenticated
    POST channel. The submission is validated server-side against
    ``legal_actions_for`` and stored here so the human-aware tick (US-137/138) can
    later resolve the seat's turn from buffered input.

    ``idempotency_key`` dedupes network retries: a row is unique per
    ``(game_id, public_player_id, phase, idempotency_key)``, so a retried POST
    with the same key returns the already-recorded action rather than
    double-voting. A later submission for the same seat+phase with a *different*
    key overwrites the seat's pending action (the human changed their mind),
    keyed off ``(game_id, public_player_id, phase)``.

    Raw chat text never lives here — this table holds only the mechanical action.
    """

    __tablename__ = "human_action_submissions"
    __table_args__ = (
        UniqueConstraint(
            "game_id",
            "public_player_id",
            "phase",
            "idempotency_key",
            name="uq_human_action_idempotency",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    )
    public_player_id: Mapped[str] = mapped_column(String, nullable=False)
    phase: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    action_type: Mapped[str] = mapped_column(String, nullable=False)
    target: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class HumanChatSubmission(Base):
    """An authenticated human's chat message in the buffered *hold* (US-135).

    A human submits a public/private chat message over an authenticated POST
    channel. The message enters this buffer hold and is gated by the
    block-before-release moderation hook (US-140 lands the verdict) before any
    release: a held message starts ``status='HELD'`` and is flipped to
    ``'RELEASED'`` only after moderation passes, or ``'BLOCKED'`` and never
    released. On release the raw text is routed to the out-of-band
    :class:`HumanChatMessage` sidecar (US-123) — it is NEVER inlined in a
    hash-chained event payload (the paired core event carries only an opaque
    ``content_ref``), so it stays GDPR-redactable without breaking the chain.

    ``idempotency_key`` dedupes network retries: a row is unique per
    ``(game_id, public_player_id, phase, idempotency_key)``, so a retried POST
    with the same key returns the already-held/released message rather than
    inserting a duplicate. The chat firewall holds: this text drives no
    mechanics — only a structured ``Action`` (US-134) mutates state.
    """

    __tablename__ = "human_chat_submissions"
    __table_args__ = (
        UniqueConstraint(
            "game_id",
            "public_player_id",
            "phase",
            "idempotency_key",
            name="uq_human_chat_idempotency",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    )
    public_player_id: Mapped[str] = mapped_column(String, nullable=False)
    phase: Mapped[str] = mapped_column(String, nullable=False)
    channel: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False)
    raw_text: Mapped[str] = mapped_column(String, nullable=False)
    cleaned_text: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="HELD", server_default="HELD"
    )
    sidecar_sequence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HumanTuringGuess(Base):
    """One human's post-terminal spot-the-AI guess + personal score (US-144).

    After a human game terminates, each human submits ONE guess assigning
    HUMAN/AI to every OTHER seat over the existing human channel (a thin
    post-terminal step, not a new FSM phase). The pure
    :func:`padrino.core.turing.scoring.score_guess` computes the guesser's
    detection accuracy; the guess (``guess`` JSON: ``{public_player_id: label}``)
    and the result (``total`` / ``correct`` / ``accuracy``) persist here.

    Exactly one guess per ``(game_id, guesser_public_id)`` (a guesser guesses
    once); a retry returns the stored row rather than re-scoring. There is NO
    leaderboard - this row holds one guesser's personal stat only.
    """

    __tablename__ = "human_turing_guesses"
    __table_args__ = (
        UniqueConstraint("game_id", "guesser_public_id", name="uq_human_turing_guess"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    game_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    )
    guesser_public_id: Mapped[str] = mapped_column(String, nullable=False)
    guess: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    correct: Mapped[int] = mapped_column(Integer, nullable=False)
    accuracy: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class Lobby(Base):
    """A private friend lobby configuring one human-multiplayer game (US-147).

    A host creates a lobby and configures the game it will launch: the
    ``ruleset_id`` (``mini7_v1`` / ``bench10_v1``), the per-game ``identity_mode``
    (default ``ANONYMOUS``), a static ``theme_pack_id`` from the sprite library
    (US-152), and ``stakes`` pinned to ``CASUAL`` (decision 10 — ELO infra is
    dormant in v1). ``status`` walks ``OPEN -> LOCKED -> LAUNCHED`` (or ``CLOSED``
    on cancel). ``lobby_seed`` is the deterministic seed the curated auto-fill
    (US-149) consumes so seat assignment is reproducible. ``host_principal_id``
    is the human who created it; ``league_id`` is the dormant Humans-Included
    league (segregated from the scientific benchmark, hard rule 8). ``game_id``
    is null until launch handoff materializes the real game.

    There is NO public matchmaking in v1: lobbies are private friend lobbies
    reachable only via an invite link (US-148).
    """

    __tablename__ = "lobbies"
    __table_args__ = (
        CheckConstraint(
            "(rules_snapshot_json IS NULL AND rules_snapshot_hash IS NULL) "
            "OR (rules_snapshot_json IS NOT NULL AND rules_snapshot_hash IS NOT NULL)",
            name="ck_lobbies_rules_snapshot_pair",
        ),
        CheckConstraint(
            "rules_snapshot_hash IS NULL OR length(rules_snapshot_hash) = 64",
            name="ck_lobbies_rules_snapshot_hash_len",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    identity_mode: Mapped[str] = mapped_column(
        String, nullable=False, default="ANONYMOUS", server_default="ANONYMOUS"
    )
    #: Opaque single-use-per-person invite token (US-148). A friend joins via
    #: ``POST /lobbies/join/{invite_token}``; membership is what makes a join
    #: single-use-per-person (re-joining is idempotent), so the token itself is a
    #: shareable, reusable address for the lobby, not a one-time code.
    invite_token: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    theme_pack_id: Mapped[str | None] = mapped_column(String, nullable=True)
    stakes: Mapped[str] = mapped_column(
        String, nullable=False, default="CASUAL", server_default="CASUAL"
    )
    integrity_acknowledged: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    human_seat_capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="OPEN", server_default="OPEN"
    )
    lobby_seed: Mapped[str] = mapped_column(String, nullable=False)
    host_principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    league_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("leagues.id"), nullable=False)
    game_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("games.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    rules_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )
    rules_snapshot_hash: Mapped[str | None] = mapped_column(String, nullable=True)


class LobbyMember(Base):
    """A human (host or invited friend) who is a member of a lobby (US-147).

    A member links a :class:`Lobby` to the human :class:`Principal` who joined it;
    ``is_host`` marks the creator. Membership is unique per
    ``(lobby_id, principal_id)`` so a person joins a lobby once (US-148 enforces
    single-use-per-person joins, ready-up, presence). The pre-seat roster lives
    here; the concrete seat layout the game launches with lives in
    :class:`LobbySeat`.
    """

    __tablename__ = "lobby_members"
    __table_args__ = (UniqueConstraint("lobby_id", "principal_id", name="uq_lobby_member"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    lobby_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("lobbies.id", ondelete="CASCADE"), nullable=False
    )
    principal_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("principals.id", ondelete="CASCADE"), nullable=False
    )
    is_host: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    ready: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LobbySeat(Base):
    """One configured seat in a lobby's pre-launch seat layout (US-147).

    Each seat has a fixed ``seat_index`` in the game-to-be. ``seat_kind``
    (:class:`padrino.core.enums.LobbySeatKind`) marks whether the seat is reserved
    for a HUMAN member or will be filled by an AI. A HUMAN seat may reference the
    :class:`LobbyMember` reserving it (``member_id``); an AI seat may retain a
    legacy ``agent_build_id`` or a US-348 ``model_selection`` snapshot.  The
    latter records only server-derived catalog/prompt/routing facts while the
    build remains unmaterialized until launch. Seats are unique per
    ``(lobby_id, seat_index)``.

    This holds counts-only-safe configuration data; the canonical disclosed
    composition still flows through :func:`padrino.core.composition.composition_summary`
    so no per-seat human/AI map ever leaks (US-126/US-142).
    """

    __tablename__ = "lobby_seats"
    __table_args__ = (UniqueConstraint("lobby_id", "seat_index", name="uq_lobby_seat_index"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    lobby_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("lobbies.id", ondelete="CASCADE"), nullable=False
    )
    seat_index: Mapped[int] = mapped_column(Integer, nullable=False)
    seat_kind: Mapped[str] = mapped_column(String, nullable=False)
    member_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("lobby_members.id", ondelete="SET NULL"), nullable=True
    )
    agent_build_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_builds.id"), nullable=True
    )
    model_selection: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )


class JudgeEnrichmentCard(Base):
    """Per-agent-role judge enrichment trend card aggregated from BehavioralEvaluation rows (US-105).

    Keyed by (agent_build_id, role, ruleset_id).  Stores average judge dimension
    scores across all evaluated games the agent played in the given role.
    Clearly separate from rating tables (Rating, RatingEvent) — judge output
    never writes a Rating row.
    """

    __tablename__ = "judge_enrichment_cards"
    __table_args__ = (
        UniqueConstraint("agent_build_id", "role", "ruleset_id", name="uq_judge_enrichment_card"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    agent_build_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_builds.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String, nullable=False)
    ruleset_id: Mapped[str] = mapped_column(String, nullable=False)
    games_count: Mapped[int] = mapped_column(Integer, nullable=False)
    avg_persuasion: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    avg_deception: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    avg_logical_consistency: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    avg_social_heuristics: Mapped[float] = mapped_column(Numeric(asdecimal=False), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


__all__ = [
    "AgentBuild",
    "AnalyticsAggregate",
    "ApiKey",
    "BehavioralEvaluation",
    "BudgetReservationSlot",
    "Campaign",
    "CampaignPairing",
    "CatalogSnapshot",
    "Game",
    "GameEvent",
    "GameSeat",
    "Gauntlet",
    "GauntletRosterSlot",
    "HumanActionSubmission",
    "HumanChatMessage",
    "HumanChatSequenceCounter",
    "HumanChatSubmission",
    "HumanConsent",
    "HumanCostAdmission",
    "HumanGameRuntime",
    "HumanInferenceReservation",
    "HumanPlayerStats",
    "HumanRating",
    "HumanRatingEvent",
    "HumanSeatPresence",
    "HumanSession",
    "HumanTuringGuess",
    "IngestedGame",
    "JudgeEnrichmentCard",
    "League",
    "LlmCall",
    "Lobby",
    "LobbyMember",
    "LobbySeat",
    "MaterializedGameAnalytics",
    "ModelCatalogEntry",
    "ModelConfig",
    "ModelProbeEvidence",
    "ModelProvider",
    "OAuthConsumedFlow",
    "OAuthIdentity",
    "OpenRouterPkceFlow",
    "OpenRouterPlatformSubkey",
    "OperatorCompletionReserveCursor",
    "OperatorCompletionReserveLedgerEntry",
    "OperatorCompletionReserveSettlement",
    "PlacementRating",
    "PlacementRatingEvent",
    "Principal",
    "PromotionalCreditLedgerEntry",
    "PromotionalCreditReservation",
    "PromptVersion",
    "ProviderCredential",
    "RankedBan",
    "RankedFlag",
    "RankedGameExclusion",
    "RankedGameSignal",
    "RankedRatingRollbackAudit",
    "RankedWriteAudit",
    "RateLimitBucket",
    "Rating",
    "RatingContext",
    "RatingEvent",
    "ScheduledGauntlet",
    "SchedulerHeartbeat",
    "SoloRateRating",
    "SoloRateRatingEvent",
]
