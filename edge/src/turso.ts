// Zero-dependency Turso Hrana HTTP /v2/pipeline client for Cloudflare Workers.

export interface TursoEnv {
  TURSO_DATABASE_URL?: string;
  TURSO_AUTH_TOKEN?: string;
}

type SqlParam = string | number | boolean | null | undefined;

interface HranaCell {
  type: 'null' | 'integer' | 'float' | 'text' | 'blob';
  value?: string | number;
}

interface HranaResult {
  cols: Array<{ name: string }>;
  rows: HranaCell[][];
  affected_row_count?: number;
}

function encodeArg(v: SqlParam): Record<string, unknown> {
  if (v === null || v === undefined) return { type: 'null' };
  if (typeof v === 'boolean') return { type: 'integer', value: v ? '1' : '0' };
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) return { type: 'float', value: 0 };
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

async function tursoPipelineSingle(
  env: TursoEnv,
  sql: string,
  args: SqlParam[] = []
): Promise<HranaResult | null> {
  if (!env.TURSO_DATABASE_URL || !env.TURSO_AUTH_TOKEN) {
    throw new Error('Turso credentials not configured');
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
  return first.response?.result ?? null;
}

export async function tursoQuery<T = Record<string, unknown>>(
  env: TursoEnv,
  sql: string,
  args: SqlParam[] = []
): Promise<T[]> {
  const res = await tursoPipelineSingle(env, sql, args);
  if (!res) return [];
  return res.rows.map((row) => {
    const obj: Record<string, unknown> = {};
    res.cols.forEach((col, i) => {
      obj[col.name] = decodeCell(row[i]);
    });
    return obj as T;
  });
}

export async function tursoExec(
  env: TursoEnv,
  sql: string,
  args: SqlParam[] = []
): Promise<{ affected_row_count: number }> {
  const res = await tursoPipelineSingle(env, sql, args);
  return { affected_row_count: Number(res?.affected_row_count ?? 0) };
}
