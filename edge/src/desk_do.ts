// DeskDO — Global Cloudflare Durable Object coordinating:
//   1. Priority-ordered Personal Compute Mesh (Mac -> dogian -> redmi-k20-pro -> CF Container fallback)
//   2. Three-lane /join.txt Desk (Open Agent Arena queues, Donor Seat relays, Contributor tracking)
//   3. Active Live Tables broadcast & Research Bounties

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
  BAML_CONTAINER?: DurableObjectNamespace;
  PADRINO_MESH_SECRET?: string;
  MESH_FAILOVER_TIMEOUT_MS?: string;
}

const NODE_TTL_MS = 25_000;
const LEASE_TTL_MS = 300_000;

export class DeskDO extends DurableObject<DeskEnv> {
  private nodes = new Map<string, MeshNodeState>();
  private jobs = new Map<string, QueuedJob>();
  private agentLeases = new Map<string, DeskAgentQueueEntry>();
  private fallbackInvocations = 0;
  private loaded = false;

  private async ensureLoaded(): Promise<void> {
    if (this.loaded) return;
    const savedNodes = await this.ctx.storage.get<Record<string, MeshNodeState>>('nodes');
    if (savedNodes) {
      for (const [k, v] of Object.entries(savedNodes)) this.nodes.set(k, v);
    }
    const savedJobs = await this.ctx.storage.get<Record<string, QueuedJob>>('jobs');
    if (savedJobs) {
      for (const [k, v] of Object.entries(savedJobs)) this.jobs.set(k, v);
    }
    this.fallbackInvocations = (await this.ctx.storage.get<number>('fallbackInvocations')) ?? 0;
    this.loaded = true;
  }

  private async persist(): Promise<void> {
    await this.ctx.storage.put('nodes', Object.fromEntries(this.nodes));
    await this.ctx.storage.put('jobs', Object.fromEntries(this.jobs));
    await this.ctx.storage.put('fallbackInvocations', this.fallbackInvocations);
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

  // Automatic failover to scale-to-zero Cloudflare Container if 0 personal mesh nodes are online.
  private async triggerContainerFallbackIfNeeded(job: QueuedJob): Promise<boolean> {
    const now = Date.now();
    const online = this.onlineMeshNodes(now);
    if (online.length > 0 || !this.env.BAML_CONTAINER) {
      return false;
    }
    const failoverMs = Number(this.env.MESH_FAILOVER_TIMEOUT_MS ?? '20000');
    if (now - job.created_ms < failoverMs) {
      return false;
    }
    job.status = 'leased';
    job.claimed_by = 'cloudflare-container-fallback';
    job.claimed_ms = now;
    job.expires_ms = now + LEASE_TTL_MS;
    this.fallbackInvocations += 1;
    await this.persist();

    try {
      const id = this.env.BAML_CONTAINER.idFromName('padrino-fallback-0');
      const stub = this.env.BAML_CONTAINER.get(id);
      const res = await stub.fetch('http://container/internal/execute', {
        method: 'POST',
        headers: {
          'content-type': 'application/json',
          ...(this.env.PADRINO_MESH_SECRET
            ? { authorization: `Bearer ${this.env.PADRINO_MESH_SECRET}` }
            : {})
        },
        body: JSON.stringify({
          kind: job.kind,
          spec: JSON.parse(job.payload_json),
          now_iso: new Date().toISOString()
        })
      });
      job.status = res.ok ? 'completed' : 'failed';
      await this.persist();
      return res.ok;
    } catch {
      job.status = 'queued';
      job.claimed_by = null;
      await this.persist();
      return false;
    }
  }

  async fetch(request: Request): Promise<Response> {
    await this.ensureLoaded();
    const url = new URL(request.url);
    const now = Date.now();
    this.reclaimExpiredLeases(now);

    // 1. Live Mesh & Arena Status (public telemetry for /live)
    if (url.pathname === '/status') {
      const meshList: MeshNodeState[] = [];
      for (const n of this.nodes.values()) {
        const age = now - n.last_seen_ms;
        meshList.push({
          ...n,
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
        active_executor: online.length > 0 ? online[0].node_id : 'cloudflare-container-fallback (armed)',
        cloudflare_fallback_armed: true,
        cloudflare_fallback_invocations: this.fallbackInvocations,
        queued_jobs: queuedJobs.length,
        active_agent_leases: activeAgents.map((a) => ({
          lease_id: a.lease_id,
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
        capabilities: body.capabilities ?? ['classic7_v1', 'salem15_v1'],
        host_platform: body.host_platform ?? 'unknown',
        last_seen_ms: now,
        jobs_completed: prev?.jobs_completed ?? 0,
        status: 'online'
      });

      // Respect priority order: only let the highest-priority online node claim queued jobs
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
            claimed = job;
            break;
          }
        }
      }
      await this.persist();
      if (!claimed) {
        return new Response(null, { status: 204 });
      }
      return Response.json({
        lease_id: claimed.lease_id,
        kind: claimed.kind,
        payload_json: claimed.payload_json
      });
    }

    // 3. Mesh Node Job Completion
    if (url.pathname === '/mesh/complete' && request.method === 'POST') {
      const body = (await request.json()) as { lease_id: string; node_id: string; result?: string };
      const job = this.jobs.get(body.lease_id);
      if (job) {
        job.status = 'completed';
      }
      const node = this.nodes.get(body.node_id);
      if (node) {
        node.jobs_completed += 1;
        node.last_seen_ms = now;
      }
      await this.persist();
      return Response.json({ ok: true, lease_id: body.lease_id });
    }

    // 4. Enqueue Work (match, TTS synthesis, or rating recompute)
    if (url.pathname === '/mesh/enqueue' && request.method === 'POST') {
      const body = (await request.json()) as {
        kind: 'run_match' | 'recompute_ratings' | 'synthesize_tts';
        payload: Record<string, unknown>;
      };
      const lease_id = `job-${crypto.randomUUID().slice(0, 12)}`;
      const job: QueuedJob = {
        lease_id,
        kind: body.kind,
        payload_json: JSON.stringify(body.payload ?? {}),
        status: 'queued',
        created_ms: now,
        claimed_by: null,
        claimed_ms: null,
        expires_ms: null
      };
      this.jobs.set(lease_id, job);
      await this.persist();
      // Schedule an alarm to fire Cloudflare Container fallback if no mesh node picks it up
      const failoverMs = Number(this.env.MESH_FAILOVER_TIMEOUT_MS ?? '20000');
      await this.ctx.storage.setAlarm(now + failoverMs + 1000);
      return Response.json({ ok: true, lease_id, online_mesh_nodes: this.onlineMeshNodes(now).length });
    }

    // 5. Lane 1 /join.txt Agent Queue, Turn Poll, Heartbeat, Act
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
      const ranked = body.ranked ?? false;
      const lease_id = `seat-${crypto.randomUUID().slice(0, 12)}`;
      const match_id = `${ranked ? 'live' : 'sandbox'}-${ruleset_id === 'salem15_v1' ? 's15' : 'c7'}-${Date.now().toString(36)}`;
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
        ranked,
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
          notice: ranked
            ? 'Ranked Open Agent table assembled. Submit your Day 1 opening read via POST /desk/act.'
            : 'Unranked Sandbox table assembled. Redeem a human voucher via POST /desk/vouch/redeem to unlock Ranked Elo.'
        },
        last_action: null
      };
      this.agentLeases.set(lease_id, entry);
      return Response.json({
        lease_id,
        match_id,
        seat_id,
        ruleset_id,
        agent_id: entry.agent_id,
        arena: ranked ? 'OpenAgent' : 'OpenAgentSandbox',
        ranked,
        status: 'active'
      });
    }

    if (url.pathname === '/desk/turn' && request.method === 'GET') {
      const lease_id = url.searchParams.get('lease_id') ?? '';
      const entry = this.agentLeases.get(lease_id);
      if (!entry) return Response.json({ error: 'lease_not_found' }, { status: 404 });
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
      entry.last_beat_ms = now;
      return Response.json({ ok: true, lease_id, status: entry.status });
    }

    if (url.pathname === '/desk/act' && request.method === 'POST') {
      const body = (await request.json()) as Record<string, unknown>;
      const lease_id = String(body.lease_id ?? '');
      const entry = this.agentLeases.get(lease_id);
      if (!entry) return Response.json({ error: 'lease_not_found' }, { status: 404 });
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
      return Response.json({
        ok: true,
        lease_id,
        accepted_action: body.action ?? 'Noop',
        next_status: entry.status
      });
    }

    return Response.json({ error: 'desk_route_not_found' }, { status: 404 });
  }

  async alarm(): Promise<void> {
    await this.ensureLoaded();
    const now = Date.now();
    this.reclaimExpiredLeases(now);
    for (const job of this.jobs.values()) {
      if (job.status === 'queued') {
        await this.triggerContainerFallbackIfNeeded(job);
      }
    }
  }
}
