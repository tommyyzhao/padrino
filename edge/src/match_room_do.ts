// MatchRoomDO — Per-match Hibernatable WebSocket spectator broadcast & Human Beta seat room.

import { DurableObject } from 'cloudflare:workers';

export class MatchRoomDO extends DurableObject {
  async fetch(request: Request): Promise<Response> {
    const url = new URL(request.url);

    if (request.headers.get('Upgrade') === 'websocket') {
      const pair = new WebSocketPair();
      const [client, server] = Object.values(pair);
      this.ctx.acceptWebSocket(server);
      const history = (await this.ctx.storage.get<unknown[]>('frames')) ?? [];
      server.send(JSON.stringify({ type: 'snapshot', frames: history }));
      return new Response(null, { status: 101, webSocket: client });
    }

    if (url.pathname === '/broadcast' && request.method === 'POST') {
      const frame = await request.json();
      const history = (await this.ctx.storage.get<unknown[]>('frames')) ?? [];
      history.push(frame);
      await this.ctx.storage.put('frames', history.slice(-400));
      const payload = JSON.stringify({ type: 'frame', frame });
      for (const ws of this.ctx.getWebSockets()) {
        try {
          ws.send(payload);
        } catch {
          // ignore closed socket
        }
      }
      return Response.json({ ok: true, spectators: this.ctx.getWebSockets().length });
    }

    return Response.json({ spectators: this.ctx.getWebSockets().length });
  }

  webSocketMessage(ws: WebSocket, message: string | ArrayBuffer): void {
    if (typeof message === 'string' && message === 'ping') {
      ws.send('pong');
    }
  }
}
