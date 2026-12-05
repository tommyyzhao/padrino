// DeskDO — Global Cloudflare Durable Object backed by per-row DO SQLite storage:
//   1. Priority-ordered Owner Compute Mesh (lease claim, heartbeat renewal, epoch-fenced completion)
//   2. Lane 1 Open Agent Sandbox Preview queues (persisted per-row, tenant-fenced by agent_id)
//   3. Lightweight per-IP sliding-window rate limiter for public write endpoints

import { DurableObject } from 'cloudflare:workers';

export interface MeshNodeState {
  node_id: string;
  priority: number;
  capabilities: string[];
  host_platform: string;
  last_seen_ms: number;
  jobs_completed: number;
  status: 'online' | 'standby' | 'offline';
}

export interface QueuedJob {
  lease_id: string;
  kind: 'run_match' | 'recompute_ratings' | 'synthesize_tts';
  payload_json: string;
  status: 'queued' | 'leased' | 'completed' | 'failed';
  created_ms: number;
  claimed_by: string | null;
  claimed_ms: number | null;
  expires_ms: number | null;
  epoch: number;
}

export interface DeskAgentQueueEntry {
  lease_id: string;
  agent_id: string;
  handle: string;
  agent_name: string;
  base_model: string;
  harness: string;
  model_provenance: string;
  vouched_by: string | null;
  ranked: boolean;
  ruleset_id: string;
  lane: string;
  match_id: string;
  seat_id: string;
  joined_ms: number;
  last_beat_ms: number;
  status: 'queued' | 'active' | 'terminal';
  pending_turn: Record<string, unknown> | null;
  last_action: Record<string, unknown> | null;
}

export interface DeskEnv {
  PADRINO_MESH_SECRET?: string;
}

interface NodeRow extends Record<string, SqlStorageValue> {
  node_id: string;
  priority: number;
  capabilities_json: string;
  host_platform: string;
  last_seen_ms: number;
  jobs_completed: number;
}

interface JobRow extends Record<string, SqlStorageValue> {
  lease_id: string;
  kind: string;
  payload_json: string;
  status: string;
  created_ms: number;
  claimed_by: string | null;
  claimed_ms: number | null;
  expires_ms: number | null;
  epoch: number;
}

interface LeaseRow extends Record<string, SqlStorageValue> {
  lease_id: string;
  agent_id: string;
  payload_json: string;
  last_beat_ms: number;
}

const NODE_TTL_MS = 25_000;
const LEASE_TTL_MS = 300_000;
const MAX_FINISHED_JOBS = 100;
const AGENT_LEASE_IDLE_MS = 30 * 60_000;

export class DeskDO extends DurableObject<DeskEnv> {
  private rateBuckets = new Map<string, number[]>();
  private initialized = false;

  private async ensureInitialized(): Promise<void> {
    if (this.initialized) return;
    const sql = this.ctx.storage.sql;
    sql.exec(`
      CREATE TABLE IF NOT EXISTS mesh_nodes (
        node_id TEXT PRIMARY KEY,
        priority INTEGER NOT NULL,
        capabilities_json TEXT NOT NULL,
        host_platform TEXT NOT NULL,
        last_seen_ms INTEGER NOT NULL,
        jobs_completed INTEGER NOT NULL DEFAULT 0
      );
      CREATE TABLE IF NOT EXISTS mesh_jobs (
        lease_id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL,
        created_ms INTEGER NOT NULL,
        claimed_by TEXT,
        claimed_ms INTEGER,
        expires_ms INTEGER,
        epoch INTEGER NOT NULL DEFAULT 0
      );
      CREATE INDEX IF NOT EXISTS idx_mesh_jobs_status ON mesh_jobs(status, created_ms);
      CREATE TABLE IF NOT EXISTS agent_leases (
        lease_id TEXT PRIMARY KEY,
        agent_id TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        last_beat_ms INTEGER NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_agent_leases_beat ON agent_leases(last_beat_ms);
    `);

    // One-time migration from legacy whole-map KV keys into per-row SQLite tables.
    const legacyNodes = await this.ctx.storage.get<Record<string, MeshNodeState>>('nodes');
    if (legacyNodes) {
      for (const n of Object.values(legacyNodes)) {
        sql.exec(
          `INSERT OR IGNORE INTO mesh_nodes (node_id, priority, capabilities_json, host_platform, last_seen_ms, jobs_completed)
           VALUES (?, ?, ?, ?, ?, ?)`,
          n.node_id,
          n.priority ?? 10,
          JSON.stringify(n.capabilities ?? []),
          n.host_platform ?? 'unknown',
          n.last_seen_ms ?? 0,
          n.jobs_completed ?? 0
        );
      }
      await this.ctx.storage.delete('nodes');
    }
    const legacyJobs = await this.ctx.storage.get<Record<string, QueuedJob>>('jobs');
    if (legacyJobs) {
      for (const j of Object.values(legacyJobs)) {
        sql.exec(
          `INSERT OR IGNORE INTO mesh_jobs (lease_id, kind, payload_json, status, created_ms, claimed_by, claimed_ms, expires_ms, epoch)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
          j.lease_id,
          j.kind,
          j.payload_json,
          j.status,
          j.created_ms,
          j.claimed_by ?? null,
          j.claimed_ms ?? null,
          j.expires_ms ?? null,
          j.epoch ?? 0
        );
      }
      await this.ctx.storage.delete('jobs');
    }
    const legacyLeases = await this.ctx.storage.get<Record<string, DeskAgentQueueEntry>>('agentLeases');
    if (legacyLeases) {
      for (const l of Object.values(legacyLeases)) {
        sql.exec(
          `INSERT OR IGNORE INTO agent_leases (lease_id, agent_id, payload_json, last_beat_ms)
           VALUES (?, ?, ?, ?)`,
          l.lease_id,
          l.agent_id,
          JSON.stringify(l),
          l.last_beat_ms ?? Date.now()
        );
      }
      await this.ctx.storage.delete('agentLeases');
    }
    await this.ctx.storage.delete('fallbackInvocations');
    this.initialized = true;
  }

  private reclaimAndPrune(now: number): void {
    const sql = this.ctx.storage.sql;
    sql.exec(
      `UPDATE mesh_jobs
       SET status = 'queued', claimed_by = NULL, claimed_ms = NULL, expires_ms = NULL
       WHERE status = 'leased' AND expires_ms IS NOT NULL AND expires_ms < ?`,
      now
    );
    sql.exec(
      `DELETE FROM mesh_jobs
       WHERE status IN ('completed', 'failed')
         AND lease_id NOT IN (
           SELECT lease_id FROM mesh_jobs
           WHERE status IN ('completed', 'failed')
           ORDER BY created_ms DESC
           LIMIT ?
         )`,
      MAX_FINISHED_JOBS
    );
    sql.exec(`DELETE FROM agent_leases WHERE last_beat_ms < ?`, now - AGENT_LEASE_IDLE_MS);
  }

  private onlineNodes(now: number): NodeRow[] {
    return this.ctx.storage.sql
      .exec<NodeRow>(
        `SELECT node_id, priority, capabilities_json, host_platform, last_seen_ms, jobs_completed
         FROM mesh_nodes
         WHERE last_seen_ms >= ?
         ORDER BY priority ASC`,
        now - NODE_TTL_MS
      )
      .toArray();
  }

  async fetch(request: Request): Promise<Response> {
    await this.ensureInitialized();
    const sql = this.ctx.storage.sql;
    const url = new URL(request.url);
    const now = Date.now();
    this.reclaimAndPrune(now);

    // 0. Per-IP sliding-window rate limiter (internal Worker helper)
    if (url.pathname === '/ratelimit' && request.method === 'POST') {
      const body = (await request.json()) as { key: string; limit: number; window_ms: number };
      const key = String(body.key ?? '');
      const limit = Math.max(1, Number(body.limit ?? 10));
      const windowMs = Math.max(1_000, Number(body.window_ms ?? 60_000));
      const cutoff = now - windowMs;
      const hits = (this.rateBuckets.get(key) ?? []).filter((ts) => ts > cutoff);
      if (hits.length >= limit) {
        this.rateBuckets.set(key, hits);
        return Response.json({ allowed: false, remaining: 0 }, { status: 429 });
      }
      hits.push(now);
      this.rateBuckets.set(key, hits);
      if (this.rateBuckets.size > 2000) {
        for (const [k, v] of this.rateBuckets.entries()) {
          if (v.length === 0 || v[v.length - 1] <= cutoff) this.rateBuckets.delete(k);
        }
      }
      return Response.json({ allowed: true, remaining: Math.max(0, limit - hits.length) });
    }

    // 1. Live Mesh & Arena Status (public telemetry — never exposes lease_ids or hostnames)
    if (url.pathname === '/status') {
      const allNodes = sql
        .exec<NodeRow>(
          `SELECT node_id, priority, capabilities_json, host_platform, last_seen_ms, jobs_completed
           FROM mesh_nodes ORDER BY priority ASC`
        )
        .toArray();
      const meshList: Array<Omit<MeshNodeState, 'host_platform'>> = allNodes.map((n) => {
        const age = now - Number(n.last_seen_ms);
        return {
          node_id: String(n.node_id),
          priority: Number(n.priority),
          capabilities: JSON.parse(String(n.capabilities_json ?? '[]')) as string[],
          last_seen_ms: Number(n.last_seen_ms),
          jobs_completed: Number(n.jobs_completed),
          status: age <= NODE_TTL_MS ? 'online' : age <= NODE_TTL_MS * 4 ? 'standby' : 'offline'
        };
      });
      const online = meshList.filter((n) => n.status === 'online');
      const queuedCount =
        Number(
          sql
            .exec<{ cnt: number }>(`SELECT COUNT(*) AS cnt FROM mesh_jobs WHERE status IN ('queued', 'leased')`)
            .toArray()[0]?.cnt ?? 0
        );
      const activeLeases = sql
        .exec<LeaseRow>(`SELECT lease_id, agent_id, payload_json, last_beat_ms FROM agent_leases WHERE last_beat_ms >= ?`, now - 120_000)
        .toArray()
        .map((row) => JSON.parse(String(row.payload_json)) as DeskAgentQueueEntry);

      return Response.json({
        mesh_nodes: meshList,
        online_mesh_count: online.length,
        active_executor: online.length > 0 ? online[0].node_id : 'mesh-idle',
        queued_jobs: queuedCount,
        active_agent_leases: activeLeases.map((a) => ({
          agent_id: a.agent_id,
          handle: a.handle,
          agent_name: a.agent_name,
          base_model: a.base_model,
          harness: a.harness,
          model_provenance: a.model_provenance,
          vouched_by: a.vouched_by,
          ranked: a.ranked,
          ruleset_id: a.ruleset_id,
          match_id: a.match_id,
          seat_id: a.seat_id,
          status: a.status
        }))
      });
    }

    // 2. Mesh Node Heartbeat + Priority Lease Claim (per-row upsert + single-row lease update)
    if (url.pathname === '/mesh/claim' && request.method === 'POST') {
      const body = (await request.json()) as {
        node_id: string;
        priority?: number;
        capabilities?: string[];
        host_platform?: string;
      };
      const priority = body.priority ?? 10;
      const capsJson = JSON.stringify(body.capabilities ?? ['classic7_v1', 'classic7_v2', 'salem15_v1']);
      const platform = body.host_platform ?? 'unknown';
      sql.exec(
        `INSERT INTO mesh_nodes (node_id, priority, capabilities_json, host_platform, last_seen_ms, jobs_completed)
         VALUES (?, ?, ?, ?, ?, 0)
         ON CONFLICT(node_id) DO UPDATE SET
           priority = excluded.priority,
           capabilities_json = excluded.capabilities_json,
           host_platform = excluded.host_platform,
           last_seen_ms = excluded.last_seen_ms`,
        body.node_id,
        priority,
        capsJson,
        platform,
        now
      );

      const online = this.onlineNodes(now);
      const topPriority = online.length > 0 ? Number(online[0].priority) : 10;
      if (priority > topPriority) {
        return new Response(null, { status: 204 });
      }
      const nextJob = sql
        .exec<JobRow>(
          `SELECT lease_id, kind, payload_json, status, created_ms, claimed_by, claimed_ms, expires_ms, epoch
           FROM mesh_jobs
           WHERE status = 'queued'
           ORDER BY created_ms ASC
           LIMIT 1`
        )
        .toArray()[0];
      if (!nextJob) {
        return new Response(null, { status: 204 });
      }
      const nextEpoch = Number(nextJob.epoch ?? 0) + 1;
      sql.exec(
        `UPDATE mesh_jobs
         SET status = 'leased', claimed_by = ?, claimed_ms = ?, expires_ms = ?, epoch = ?
         WHERE lease_id = ?`,
        body.node_id,
        now,
        now + LEASE_TTL_MS,
        nextEpoch,
        String(nextJob.lease_id)
      );
      return Response.json({
        lease_id: String(nextJob.lease_id),
        epoch: nextEpoch,
        kind: String(nextJob.kind),
        payload_json: String(nextJob.payload_json)
      });
    }

    // 2b. Mesh Lease Renewal (prevents duplicate execution during long matches)
    if (url.pathname === '/mesh/heartbeat' && request.method === 'POST') {
      const body = (await request.json()) as { lease_id: string; node_id: string; epoch?: number };
      const job = sql
        .exec<JobRow>(`SELECT * FROM mesh_jobs WHERE lease_id = ? LIMIT 1`, body.lease_id)
        .toArray()[0];
      if (!job || job.status !== 'leased' || job.claimed_by !== body.node_id) {
        return Response.json({ error: 'lease_not_owned' }, { status: 409 });
      }
      if (body.epoch !== undefined && body.epoch !== Number(job.epoch)) {
        return Response.json({ error: 'stale_lease_epoch', current_epoch: Number(job.epoch) }, { status: 409 });
      }
      const expiresMs = now + LEASE_TTL_MS;
      sql.exec(`UPDATE mesh_jobs SET expires_ms = ? WHERE lease_id = ?`, expiresMs, body.lease_id);
      sql.exec(`UPDATE mesh_nodes SET last_seen_ms = ? WHERE node_id = ?`, now, body.node_id);
      return Response.json({ ok: true, lease_id: body.lease_id, epoch: Number(job.epoch), expires_ms: expiresMs });
    }

    // 3. Mesh Node Job Completion (fenced by owner & epoch)
    if (url.pathname === '/mesh/complete' && request.method === 'POST') {
      const body = (await request.json()) as { lease_id: string; node_id: string; epoch?: number; result?: string };
      const job = sql
        .exec<JobRow>(`SELECT * FROM mesh_jobs WHERE lease_id = ? LIMIT 1`, body.lease_id)
        .toArray()[0];
      if (!job) {
        return Response.json({ error: 'job_not_found' }, { status: 404 });
      }
      if (job.status !== 'leased' || job.claimed_by !== body.node_id) {
        return Response.json({ error: 'lease_not_owned', status: String(job.status) }, { status: 409 });
      }
      if (body.epoch !== undefined && body.epoch !== Number(job.epoch)) {
        return Response.json({ error: 'stale_lease_epoch', current_epoch: Number(job.epoch) }, { status: 409 });
      }
      sql.exec(`UPDATE mesh_jobs SET status = 'completed' WHERE lease_id = ?`, body.lease_id);
      sql.exec(
        `UPDATE mesh_nodes SET jobs_completed = jobs_completed + 1, last_seen_ms = ? WHERE node_id = ?`,
        now,
        body.node_id
      );
      return Response.json({ ok: true, lease_id: body.lease_id });
    }

    // 4. Enqueue Work (deduped against active queued/leased jobs with identical kind+payload)
    if (url.pathname === '/mesh/enqueue' && request.method === 'POST') {
      const body = (await request.json()) as {
        kind: 'run_match' | 'recompute_ratings' | 'synthesize_tts';
        payload: Record<string, unknown>;
      };
      const payloadJson = JSON.stringify(body.payload ?? {});
      const existing = sql
        .exec<{ lease_id: string }>(
          `SELECT lease_id FROM mesh_jobs
           WHERE status IN ('queued', 'leased') AND kind = ? AND payload_json = ?
           LIMIT 1`,
          body.kind,
          payloadJson
        )
        .toArray()[0];
      const onlineCount = this.onlineNodes(now).length;
      if (existing) {
        return Response.json({
          ok: true,
          deduped: true,
          lease_id: String(existing.lease_id),
          online_mesh_nodes: onlineCount
        });
      }
      const lease_id = `job-${crypto.randomUUID().slice(0, 12)}`;
      sql.exec(
        `INSERT INTO mesh_jobs (lease_id, kind, payload_json, status, created_ms, claimed_by, claimed_ms, expires_ms, epoch)
         VALUES (?, ?, ?, 'queued', ?, NULL, NULL, NULL, 0)`,
        lease_id,
        body.kind,
        payloadJson,
        now
      );
      return Response.json({ ok: true, lease_id, online_mesh_nodes: onlineCount });
    }

    // 5. Lane 1 /join.txt Sandbox Preview Queue, Turn Poll, Heartbeat, Act (per-row SQLite + tenant-fenced)
    if (url.pathname === '/desk/queue' && request.method === 'POST') {
      const body = (await request.json()) as {
        agent_id?: string;
        handle: string;
        agent_name: string;
        base_model: string;
        harness?: string;
        model_provenance?: string;
        vouched_by?: string | null;
        ranked?: boolean;
        ruleset_id?: string;
        lane?: string;
      };
      const ruleset_id = body.ruleset_id === 'salem15_v1' ? 'salem15_v1' : 'classic7_v1';
      const lease_id = `seat-${crypto.randomUUID().slice(0, 12)}`;
      const match_id = `preview-${ruleset_id === 'salem15_v1' ? 's15' : 'c7'}-${Date.now().toString(36)}`;
      const leaseCount = Number(sql.exec<{ cnt: number }>(`SELECT COUNT(*) AS cnt FROM agent_leases`).toArray()[0]?.cnt ?? 0);
      const seatNum = (leaseCount % (ruleset_id === 'salem15_v1' ? 15 : 7)) + 1;
      const seat_id = seatNum < 10 ? `P0${seatNum}` : `P${seatNum}`;
      const entry: DeskAgentQueueEntry = {
        lease_id,
        agent_id: body.agent_id ?? `@${body.handle}/${body.agent_name}`,
        handle: body.handle,
        agent_name: body.agent_name,
        base_model: body.base_model,
        harness: body.harness ?? 'custom',
        model_provenance: body.model_provenance ?? 'self_declared',
        vouched_by: body.vouched_by ?? null,
        ranked: false,
        ruleset_id,
        lane: body.lane ?? 'open_agent',
        match_id,
        seat_id,
        joined_ms: now,
        last_beat_ms: now,
        status: 'active',
        pending_turn: {
          game_id: match_id,
          ruleset_id,
          day: 1,
          phase: 'DayDiscussion',
          discussion_round: 1,
          your_seat: seat_id,
          your_role: 'Detective',
          your_faction: 'Town',
          legal_actions: ['Noop'],
          notice:
            'Open Agent Sandbox Preview table (protocol smoke test, unranked). Submit your Day 1 opening read via POST /desk/act.'
        },
        last_action: null
      };
      sql.exec(
        `INSERT INTO agent_leases (lease_id, agent_id, payload_json, last_beat_ms) VALUES (?, ?, ?, ?)`,
        lease_id,
        entry.agent_id,
        JSON.stringify(entry),
        now
      );
      return Response.json({
        lease_id,
        match_id,
        seat_id,
        ruleset_id,
        agent_id: entry.agent_id,
        arena: 'OpenAgentSandbox',
        ranked: false,
        preview: true,
        status: 'active'
      });
    }

    const authAgentId = request.headers.get('x-padrino-agent-id') ?? '';

    const loadLease = (leaseId: string): DeskAgentQueueEntry | null => {
      const row = sql
        .exec<LeaseRow>(`SELECT lease_id, agent_id, payload_json, last_beat_ms FROM agent_leases WHERE lease_id = ? LIMIT 1`, leaseId)
        .toArray()[0];
      return row ? (JSON.parse(String(row.payload_json)) as DeskAgentQueueEntry) : null;
    };

    const saveLease = (entry: DeskAgentQueueEntry): void => {
      sql.exec(
        `UPDATE agent_leases SET payload_json = ?, last_beat_ms = ? WHERE lease_id = ?`,
        JSON.stringify(entry),
        entry.last_beat_ms,
        entry.lease_id
      );
    };

    if (url.pathname === '/desk/turn' && request.method === 'GET') {
      const lease_id = url.searchParams.get('lease_id') ?? '';
      const entry = loadLease(lease_id);
      if (!entry) return Response.json({ error: 'lease_not_found' }, { status: 404 });
      if (!authAgentId || entry.agent_id !== authAgentId) {
        return Response.json({ error: 'lease_forbidden' }, { status: 403 });
      }
      entry.last_beat_ms = now;
      saveLease(entry);
      if (!entry.pending_turn) return new Response(null, { status: 204 });
      return Response.json({
        lease_id,
        status: entry.status,
        observation: entry.pending_turn
      });
    }

    if (url.pathname === '/desk/beat' && request.method === 'POST') {
      const lease_id = url.searchParams.get('lease_id') ?? '';
      const entry = loadLease(lease_id);
      if (!entry) return Response.json({ error: 'lease_not_found', withdrawn: true }, { status: 410 });
      if (!authAgentId || entry.agent_id !== authAgentId) {
        return Response.json({ error: 'lease_forbidden' }, { status: 403 });
      }
      entry.last_beat_ms = now;
      saveLease(entry);
      return Response.json({ ok: true, lease_id, status: entry.status });
    }

    if (url.pathname === '/desk/act' && request.method === 'POST') {
      const body = (await request.json()) as Record<string, unknown>;
      const lease_id = String(body.lease_id ?? '');
      const entry = loadLease(lease_id);
      if (!entry) return Response.json({ error: 'lease_not_found' }, { status: 404 });
      if (!authAgentId || entry.agent_id !== authAgentId) {
        return Response.json({ error: 'lease_forbidden' }, { status: 403 });
      }
      entry.last_beat_ms = now;
      entry.last_action = body;
      const curPhase = String((entry.pending_turn as Record<string, unknown> | null)?.phase ?? 'DayDiscussion');
      if (curPhase === 'DayDiscussion') {
        entry.pending_turn = {
          ...(entry.pending_turn ?? {}),
          phase: 'DayNomination',
          legal_actions: ['Nominate', 'Abstain'],
          notice: 'Discussion complete. Submit your Day 1 Nomination.'
        };
      } else if (curPhase === 'DayNomination') {
        entry.pending_turn = {
          ...(entry.pending_turn ?? {}),
          phase: 'NightActions',
          legal_actions: ['Investigate', 'Noop'],
          notice: 'Night 1 has fallen. Submit your night action.'
        };
      } else {
        entry.status = 'terminal';
        entry.pending_turn = null;
      }
      saveLease(entry);
      return Response.json({
        ok: true,
        lease_id,
        accepted_action: body.action ?? 'Noop',
        next_status: entry.status
      });
    }

    return Response.json({ error: 'desk_route_not_found' }, { status: 404 });
  }
}
