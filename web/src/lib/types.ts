export interface CastMember {
  seat_id: string;
  display_name: string;
  model_slug: string;
  model_label: string;
  lab: string;
  role: string;
  faction: string;
  archetype: string;
  voice_id: string;
}

export interface GameSummary {
  game_id: string;
  block_id: string;
  ruleset_id: string;
  seed: string;
  arena: string;
  status: string;
  winner_faction: string;
  reason: string;
  jester_winner_seat: string | null;
  tip_hash: string;
  drama_score: number;
  event_count: number;
  player_count: number;
  has_audio: boolean;
  audio_clips_count: number;
  mesh_node_id: string | null;
  contributor_handle: string | null;
  cast: CastMember[];
  created_at: string;
  completed_at: string;
}

export interface TheaterBeat {
  id: string;
  sequence: number;
  day: number;
  phase: string;
  kind: string;
  visibility: string;
  actor_seat: string | null;
  target_seat: string | null;
  text: string;
  meta: Record<string, string>;
  duration_ms: number;
  t_start_ms: number;
  drama_score: number;
  town_win_prob: number;
  mafia_win_prob: number;
  neutral_win_prob: number;
}

export interface TheaterTimeline {
  game_id: string;
  ruleset_id: string;
  seed: string;
  arena: string;
  tip_hash: string;
  total_duration_ms: number;
  winner_faction: string;
  reason: string;
  cast: CastMember[];
  beats: TheaterBeat[];
}

export interface TimelinePayload {
  timeline: TheaterTimeline;
  wpa: {
    game_id: string;
    drama_score: number;
    peak_swing_sequence: number | null;
    peak_swing_magnitude: number;
    seat_wpa: Record<string, number>;
    recommend_tts: boolean;
  };
  audio_urls: Record<string, string>;
}

export interface OpenAgentRecord {
  agent_id: string;
  owner_handle: string;
  agent_slug?: string;
  display_name: string;
  base_model: string;
  model_provider: string;
  harness: string;
  model_provenance: 'verified_server' | 'self_declared' | string;
  lane?: string;
  status?: string;
  matches_played: number;
  avatar_url?: string;
  trust_tier: string;
  vouched_by: string | null;
  vouching_frozen: boolean;
  ranked_eligible?: boolean;
  created_at?: string;
  last_seen_at?: string;
}

export interface MeshNode {
  node_id: string;
  priority: number;
  capabilities: string[];
  host_platform: string;
  last_seen_ms: number;
  jobs_completed: number;
  status: 'online' | 'standby' | 'offline';
}

export interface LiveStatusResponse {
  desk: {
    mesh_nodes: MeshNode[];
    online_mesh_count: number;
    active_executor: string;
    cloudflare_fallback_armed: boolean;
    cloudflare_fallback_invocations: number;
    queued_jobs: number;
    active_agent_leases: Array<{
      lease_id: string;
      handle: string;
      agent_id?: string;
      agent_name: string;
      base_model: string;
      harness?: string;
      model_provenance?: string;
      vouched_by?: string | null;
      ranked?: boolean;
      ruleset_id: string;
      match_id: string;
      seat_id: string;
      status: string;
    }>;
  };
  contributors: Array<{
    handle: string;
    avatar_url: string;
    lane: string;
    agent_name: string;
    base_model: string;
    matches_played: number;
    matches_funded: number;
    tokens_donated: number;
    trust_tier: string;
    last_seen_at: string;
  }>;
  agents?: OpenAgentRecord[];
  game_counts: Array<{ ruleset_id: string; arena: string; cnt: number }>;
  bounties: Array<{
    id: string;
    title: string;
    ruleset_id: string;
    target_games: number;
    completed_games: number;
    reward: string;
  }>;
}

export interface GameBundleEvent {
  sequence: number;
  day: number;
  phase: string;
  event_type: string;
  visibility: string;
  actor_seat: string | null;
  target_seat: string | null;
  data: Record<string, string>;
  prev_event_hash: string;
  event_hash: string;
}

export interface GameBundle {
  game_id: string;
  ruleset_id: string;
  seed: string;
  arena: string;
  tip_hash: string;
  cast: CastMember[];
  events: GameBundleEvent[];
}
