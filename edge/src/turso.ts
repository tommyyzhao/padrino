// Minimal Turso (libSQL) HTTP /v2/pipeline client for Cloudflare Workers.
// Zero ORM, zero heavy SDKs, single-round-trip parameterized queries.

export interface TursoEnv {
  TURSO_DATABASE_URL?: string;
  TURSO_AUTH_TOKEN?: string;
}

export type SqlParam = string | number | null;

interface HranaCell {
  type: string;
  value?: string | number | null;
}

interface HranaResult {
  cols: { name: string }[];
  rows: HranaCell[][];
}

function encodeArg(v: SqlParam): Record<string, unknown> {
  if (v === null) return { type: 'null' };
  if (typeof v === 'number') {
    return Number.isInteger(v)
      ? { type: 'integer', value: String(v) }
      : { type: 'float', value: v };
  }
  return { type: 'text', value: v };
}

function decodeCell(cell: HranaCell): string | number | null {
  if (!cell || cell.type === 'null' || cell.value === undefined) return null;
  if (cell.type === 'integer') return Number(cell.value);
  if (cell.type === 'float') return Number(cell.value);
  return String(cell.value);
}

export async function tursoQuery<T = Record<string, unknown>>(
  env: TursoEnv,
  sql: string,
  args: SqlParam[] = []
): Promise<T[]> {
  if (!env.TURSO_DATABASE_URL || !env.TURSO_AUTH_TOKEN) {
    return [];
  }
  const baseUrl = env.TURSO_DATABASE_URL.replace(/^libsql:\/\//, 'https://').replace(/\/$/, '');
  const resp = await fetch(`${baseUrl}/v2/pipeline`, {
    method: 'POST',
    headers: {
      authorization: `Bearer ${env.TURSO_AUTH_TOKEN}`,
      'content-type': 'application/json'
    },
    body: JSON.stringify({
      requests: [
        { type: 'execute', stmt: { sql, args: args.map(encodeArg) } },
        { type: 'close' }
      ]
    })
  });
  if (!resp.ok) {
    const txt = await resp.text();
    throw new Error(`Turso HTTP ${resp.status}: ${txt.slice(0, 240)}`);
  }
  const body = (await resp.json()) as {
    results?: Array<{ type: string; response?: { result?: HranaResult }; error?: { message: string } }>;
  };
  const first = body.results?.[0];
  if (!first || first.type === 'error') {
    throw new Error(`Turso SQL error: ${first?.error?.message ?? 'unknown'}`);
  }
  const res = first.response?.result;
  if (!res) return [];
  return res.rows.map((row) => {
    const obj: Record<string, unknown> = {};
    res.cols.forEach((col, i) => {
      obj[col.name] = decodeCell(row[i]);
    });
    return obj as T;
  });
}

export async function tursoExec(env: TursoEnv, sql: string, args: SqlParam[] = []): Promise<void> {
  await tursoQuery(env, sql, args);
}
