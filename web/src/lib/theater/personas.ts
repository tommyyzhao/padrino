// Noir persona per model: a title, a vibe line and the hat + prop that make its silhouette unique.
// Rows live in the DB (GET /api/v1/personas) so new models get a character without a web deploy.

import { LAB_COLOR_MAP } from '../api';

export const HATS = [
  'fedora', 'trilby', 'bowler', 'flatcap', 'tophat', 'cloche',
  'beret', 'widebrim', 'visor', 'homburg', 'boater', 'peaked'
] as const;
export const PROPS = [
  'none', 'cigarette', 'cigar', 'pipe', 'glasses', 'monocle', 'scarf', 'bowtie', 'collar'
] as const;

export type Hat = (typeof HATS)[number];
export type Prop = (typeof PROPS)[number];

export interface Persona {
  title: string;
  vibe: string;
  hat: Hat;
  prop: Prop;
  logo?: string | null;
  color?: string | null;
}

export interface PersonaRow {
  match: string;
  sort_order: number;
  title: string;
  vibe: string;
  hat: string;
  prop: string;
  logo?: string | null;
  color?: string | null;
}

let cache: Promise<PersonaRow[]> | null = null;

export function fetchPersonas(): Promise<PersonaRow[]> {
  cache ??= fetch('/api/v1/personas')
    .then((r) => (r.ok ? r.json() : { personas: [] }))
    .then((d: { personas?: PersonaRow[] }) => (Array.isArray(d.personas) ? d.personas : []))
    .catch(() => []);
  return cache;
}

// The seat's one accent colour (silhouette fill, glow, bubble edge): the model's own tint when the
// DB sets one, else its lab colour. Empty for unknown labs.
export function personaColor(persona: Persona, lab: string): string {
  return persona.color || LAB_COLOR_MAP[lab.toLowerCase()] || '';
}

function strHash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

// First row whose `match` is a substring of the slug wins (rows arrive sorted by sort_order, most
// specific first). Unknown models get a stable hat + prop from the slug hash.
export function resolvePersona(slug: string, rows: PersonaRow[]): Persona {
  const lower = slug.toLowerCase();
  const row = rows.find((r) => r.match && lower.includes(r.match.toLowerCase()));
  const h = strHash(lower);
  const fallbackHat = HATS[h % HATS.length];
  const fallbackProp = PROPS[(h >>> 8) % PROPS.length];
  if (!row) return { title: 'The Stranger', vibe: 'Nobody knows this one yet.', hat: fallbackHat, prop: fallbackProp };
  return {
    title: row.title,
    vibe: row.vibe,
    hat: (HATS as readonly string[]).includes(row.hat) ? (row.hat as Hat) : fallbackHat,
    prop: (PROPS as readonly string[]).includes(row.prop) ? (row.prop as Prop) : fallbackProp,
    logo: row.logo || null,
    color: row.color || null
  };
}
