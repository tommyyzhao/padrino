// DeskDO — Global Cloudflare Durable Object coordinating:
//   1. Priority-ordered Owner Compute Mesh (lease claim, heartbeat renewal, epoch-fenced completion)
//   2. Lane 1 Open Agent Sandbox Preview queues (persisted, tenant-fenced by agent_id)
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

const NODE_TTL_MS = 25_000;
const LEASE_TTL_MS = 300_000;
const MAX_FINISHED_JOBS = 100;
const AGENT_LEASE_IDLE_MS = 30 * 60_000;

export class DeskDO extends DurableObject<DeskEnv> {
  private nodes = new Map<string, MeshNodeState>();
  private jobs = new Map<string, QueuedJob>();
  private agentLeases = new Map<string, DeskAgentQueueEntry>();
  private rateBuckets = new Map<string, number[]>();
  private loaded = false;

  private async ensureLoaded(): Promise<void> {
    if (this.loaded) return;
    const savedNodes = await this.ctx.storage.get<Record<string, MeshNodeState>>('nodes');
    if (savedNodes) {
      for (const [k, v] of Object.entries(savedNodes)) this.nodes.set(k, v);
    }
    const savedJobs = await this.ctx.storage.get<Record<string, QueuedJob>>('jobs');
    if (savedJobs) {
      for (const [k, v] of Object.entries(savedJobs)) this.jobs.set(k, { ...v, epoch: v.epoch ?? 0 });
    }
    const savedLeases = await this.ctx.storage.get<Record<string, DeskAgentQueueEntry>>('agentLeases');
    if (savedLeases) {
      for (const [k, v] of Object.entries(savedLeases)) this.agentLeases.set(k, v);
    }
    this.loaded = true;
  }

  private pruneState(now: number): void {
    const finished: QueuedJob[] = [];
    for (const job of this.jobs.values()) {
      if (job.status === 'completed' || job.status === 'failed') {
        finished.push(job);
      }
    }
    if (finished.length > MAX_FINISHED_JOBS) {
      finished.sort((a, b) => a.created_ms - b.created_ms);
      for (const old of finished.slice(0, finished.length - MAX_FINISHED_JOBS)) {
        this.jobs.delete(old.lease_id);
      }
    }
    for (const [id, entry] of this.agentLeases.entries()) {
      if (now - entry.last_beat_ms > AGENT_LEASE_IDLE_MS) {
        this.agentLeases.delete(id);
      }
    }
  }

  private async persistMesh(): Promise<void> {
    await this.ctx.storage.put('nodes', Object.fromEntries(this.nodes));
    await this.ctx.storage.put('jobs', Object.fromEntries(this.jobs));
  }

  private async persistLeases(): Promise<void> {
    await this.ctx.storage.put('agentLeases', Object.fromEntries(this.agentLeases));
  }

  private onlineMeshNodes(now: number): MeshNodeState[] {
    const out: MeshNodeState[] = [];
    for (const n of this.nodes.values()) {
      if (now - n.last_seen_ms <= NODE_TTL_MS) {
        out.push({ ...n, status: 'online' });
      }
    }
    return out.sort((a, b) => a.priority - b.priority);
  }

  private reclaimExpiredLeases(now: number): void {
    for (const job of this.jobs.values()) {
      if (job.status === 'leased' && job.expires_ms && now > job.expires_ms) {
        job.status = 'queued';
        job.claimed_by = null;
        job.claimed_ms = null;
        job.expires_ms = null;
      }
    }
  }

  async fetch(request: Request): Promise<Response> {
    await this.ensureLoaded();
    const url = new URL(request.url);
    const now = Date.now();
    this.reclaimExpiredLeases(now);
    this.pruneState(now);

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
      // Bound map growth
      if (this.rateBuckets.size > 2000) {
        for (const [k, v] of this.rateBuckets.entries()) {
          if (v.length === 0 || v[v.length - 1] <= cutoff) this.rateBuckets.delete(k);
        }
      }
      return Response.json({ allowed: true, remaining: Math.max(0, limit - hits.length) });
    }

    // 1. Live Mesh & Arena Status (public telemetry — never exposes lease_ids or hostnames)
    if (url.pathname === '/status') {
      const meshList: Array<Omit<MeshNodeState, 'host_platform'>> = [];
      for (const n of this.nodes.values()) {
        const age = now - n.last_seen_ms;
        meshList.push({
          node_id: n.node_id,
          priority: n.priority,
          capabilities: n.capabilities,
          last_seen_ms: n.last_seen_ms,
          jobs_completed: n.jobs_completed,
          status: age <= NODE_TTL_MS ? 'online' : age <= NODE_TTL_MS * 4 ? 'standby' : 'offline'
        });
      }
      meshList.sort((a, b) => a.priority - b.priority);
      const online = this.onlineMeshNodes(now);
      const queuedJobs = [...this.jobs.values()].filter((j) => j.status === 'queued' || j.status === 'leased');
      const activeAgents = [...this.agentLeases.values()].filter((a) => now - a.last_beat_ms < 120_000);
      return Response.json({
        mesh_nodes: meshList,
        online_mesh_count: online.length,
        active_executor: online.length > 0 ? online[0].node_id : 'mesh-idle',
        queued_jobs: queuedJobs.length,
        active_agent_leases: activeAgents.map((a) => ({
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

    // 2. Mesh Node Heartbeat + Priority Lease Claim
    if (url.pathname === '/mesh/claim' && request.method === 'POST') {
      const body = (await request.json()) as {
        node_id: string;
        priority?: number;
        capabilities?: string[];
        host_platform?: string;
      };
      const prev = this.nodes.get(body.node_id);
      this.nodes.set(body.node_id, {
        node_id: body.node_id,
        priority: body.priority ?? 10,
        capabilities: body.capabilities ?? ['classic7_v1', 'classic7_v2', 'salem15_v1'],
        host_platform: body.host_platform ?? 'unknown',
        last_seen_ms: now,
        jobs_completed: prev?.jobs_completed ?? 0,
        status: 'online'
      });

      const online = this.onlineMeshNodes(now);
      const topPriority = online[0]?.priority ?? 10;
      const myPriority = body.priority ?? 10;

      let claimed: QueuedJob | null = null;
      if (myPriority <= topPriority) {
        for (const job of this.jobs.values()) {
          if (job.status === 'queued') {
            job.status = 'leased';
            job.claimed_by = body.node_id;
            job.claimed_ms = now;
            job.expires_ms = now + LEASE_TTL_MS;
            job.epoch = (job.epoch ?? 0) + 1;
            claimed = job;
            break;
          }
        }
      }
      await this.persistMesh();
      if (!claimed) {
        return new Response(null, { status: 204 });
      }
      return Response.json({
        lease_id: claimed.lease_id,
        epoch: claimed.epoch,
        kind: claimed.kind,
        payload_json: claimed.payload_json
      });
    }

    // 2b. Mesh Lease Renewal (prevents duplicate execution during long matches)
    if (url.pathname === '/mesh/heartbeat' && request.method === 'POST') {
      const body = (await request.json()) as { lease_id: string; node_id: string; epoch?: number };
      const job = this.jobs.get(body.lease_id);
      if (!job || job.status !== 'leased' || job.claimed_by !== body.node_id) {
        return Response.json({ error: 'lease_not_owned' }, { status: 409 });
      }
      if (body.epoch !== undefined && body.epoch !== job.epoch) {
        return Response.json({ error: 'stale_lease_epoch', current_epoch: job.epoch }, { status: 409 });
      }
      job.expires_ms = now + LEASE_TTL_MS;
      const node = this.nodes.get(body.node_id);
      if (node) node.last_seen_ms = now;
      await this.persistMesh();
      return Response.json({ ok: true, lease_id: job.lease_id, epoch: job.epoch, expires_ms: job.expires_ms });
    }

    // 3. Mesh Node Job Completion (fenced by owner & epoch)
    if (url.pathname === '/mesh/complete' && request.method === 'POST') {
      const body = (await request.json()) as { lease_id: string; node_id: string; epoch?: number; result?: string };
      const job = this.jobs.get(body.lease_id);
      if (!job) {
        return Response.json({ error: 'job_not_found' }, { status: 404 });
      }
      if (job.status !== 'leased' || job.claimed_by !== body.node_id) {
        return Response.json({ error: 'lease_not_owned', status: job.status }, { status: 409 });
      }
      if (body.epoch !== undefined && body.epoch !== job.epoch) {
        return Response.json({ error: 'stale_lease_epoch', current_epoch: job.epoch }, { status: 409 });
      }
      job.status = 'completed';
      const node = this.nodes.get(body.node_id);
      if (node) {
        node.jobs_completed += 1;
        node.last_seen_ms = now;
      }
      await this.persistMesh();
      return Response.json({ ok: true, lease_id: body.lease_id });
    }

    // 4. Enqueue Work (deduped against active queued/leased jobs with identical kind+payload)
    if (url.pathname === '/mesh/enqueue' && request.method === 'POST') {
      const body = (await request.json()) as {
        kind: 'run_match' | 'recompute_ratings' | 'synthesize_tts';
        payload: Record<string, unknown>;
      };
      const payloadJson = JSON.stringify(body.payload ?? {});
      for (const existing of this.jobs.values()) {
        if (
          (existing.status === 'queued' || existing.status === 'leased') &&
          existing.kind === body.kind &&
          existing.payload_json === payloadJson
        ) {
          return Response.json({
            ok: true,
            deduped: true,
            lease_id: existing.lease_id,
            online_mesh_nodes: this.onlineMeshNodes(now).length
          });
        }
      }
      const lease_id = `job-${crypto.randomUUID().slice(0, 12)}`;
      const job: QueuedJob = {
        lease_id,
        kind: body.kind,
        payload_json: payloadJson,
        status: 'queued',
        created_ms: now,
        claimed_by: null,
        claimed_ms: null,
        expires_ms: null,
        epoch: 0
      };
      this.jobs.set(lease_id, job);
      await this.persistMesh();
      return Response.json({ ok: true, lease_id, online_mesh_nodes: this.onlineMeshNodes(now).length });
    }

    // 5. Lane 1 /join.txt Sandbox Preview Queue, Turn Poll, Heartbeat, Act (tenant-fenced)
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
      const seatNum = (this.agentLeases.size % (ruleset_id === 'salem15_v1' ? 15 : 7)) + 1;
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
      this.agentLeases.set(lease_id, entry);
      await this.persistLeases();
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

    if (url.pathname === '/desk/turn' && request.method === 'GET') {
      const lease_id = url.searchParams.get('lease_id') ?? '';
      const entry = this.agentLeases.get(lease_id);
      if (!entry) return Response.json({ error: 'lease_not_found' }, { status: 404 });
      if (!authAgentId || entry.agent_id !== authAgentId) {
        return Response.json({ error: 'lease_forbidden' }, { status: 403 });
      }
      entry.last_beat_ms = now;
      if (!entry.pending_turn) return new Response(null, { status: 204 });
      return Response.json({
        lease_id,
        status: entry.status,
        observation: entry.pending_turn
      });
    }

    if (url.pathname === '/desk/beat' && request.method === 'POST') {
      const lease_id = url.searchParams.get('lease_id') ?? '';
      const entry = this.agentLeases.get(lease_id);
      if (!entry) return Response.json({ error: 'lease_not_found', withdrawn: true }, { status: 410 });
      if (!authAgentId || entry.agent_id !== authAgentId) {
        return Response.json({ error: 'lease_forbidden' }, { status: 403 });
      }
      entry.last_beat_ms = now;
      return Response.json({ ok: true, lease_id, status: entry.status });
    }

    if (url.pathname === '/desk/act' && request.method === 'POST') {
      const body = (await request.json()) as Record<string, unknown>;
      const lease_id = String(body.lease_id ?? '');
      const entry = this.agentLeases.get(lease_id);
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
      await this.persistLeases();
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
