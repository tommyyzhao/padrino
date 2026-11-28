// Browser-native 60fps Deterministic Noir Cinema Stage Renderer (Canvas2D).
// Directly extends Padrino's film-noir visual language (team-shaped dossiers, hatched vs solid role bands,
// amber vote/whisper twine, lab badges, Jailor split-screen, Last Will flips) for BOTH Classic 7 and Full Salem 15.

import type { CastMember, TheaterBeat, TheaterTimeline } from '../types';
import { LAB_COLOR_MAP } from '../api';

export const STAGE_W = 1920;
export const STAGE_H = 1080;

export interface SeatBox {
  seat_id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  cx: number;
  cy: number;
}

export interface RenderOptions {
  godMode: boolean;
  viewerSuspects: Set<string>;
  logoImages: Record<string, HTMLImageElement>;
  audioLevel: number;
}

export interface StageStateSnapshot {
  alive: Record<string, boolean>;
  revealedByTable: Set<string>;
  votes: Record<string, string>;
  activeWhisper: { from: string; to: string; text: string } | null;
  activeLastWill: { seat: string; name: string; role: string; text: string } | null;
  activeJail: { jailor: string; prisoner: string; speaker: string; text: string } | null;
  mayorRevealed: Set<string>;
}

const PALETTE = {
  MAFIA: '#B3122E',
  MAFIA_PAPER: '#6E101E',
  MAFIA_INK: '#F6E9DC',
  TOWN: '#3F607B',
  TOWN_PAPER: '#D9D5C9',
  TOWN_INK: '#15140F',
  NEUTRAL: '#B58428',
  NEUTRAL_PAPER: '#3A2C12',
  NEUTRAL_INK: '#F9EED7',
  UNKNOWN_PAPER: '#23201C',
  UNKNOWN_INK: '#E8E1D4',
  TWINE: '#ECD58A',
  CREAM: '#F3ECE0',
  BG_DAY: '#141210',
  BG_NIGHT: '#08090E',
  BG_TRIAL: '#181010'
};

// Computes non-overlapping dossier card coordinates for 7-seat Classic horseshoe OR 15-seat Salem council.
export function computeSeatLayout(cast: CastMember[]): SeatBox[] {
  const n = cast.length;
  if (n <= 8) {
    // Classic 7 symmetrical horseshoe arch with guaranteed >= 30px horizontal separation
    const w = 224;
    const h = 114;
    const marginX = 152;
    const spanX = STAGE_W - marginX * 2;
    return cast.map((c, idx) => {
      const frac = n === 1 ? 0.5 : idx / (n - 1);
      const norm = frac * 2 - 1; // -1 .. +1
      const px = marginX + frac * spanX;
      const py = 215 + norm * norm * 255; // smooth dramatic arch
      return {
        seat_id: c.seat_id,
        x: Math.round(px - w / 2),
        y: Math.round(py - h / 2),
        w,
        h,
        cx: Math.round(px),
        cy: Math.round(py)
      };
    });
  }

  // Full Salem 15: Two clean horizontal/curved dossier tiers (8 top, 7 middle) leaving center-bottom stage clear
  const w = 198;
  const h = 98;
  const topCount = Math.ceil(n / 2); // 8
  const botCount = n - topCount; // 7
  const boxes: SeatBox[] = [];

  for (let i = 0; i < n; i++) {
    const isTop = i < topCount;
    const rowIdx = isTop ? i : i - topCount;
    const rowLen = isTop ? topCount : botCount;
    const marginX = isTop ? 130 : 210;
    const spanX = STAGE_W - marginX * 2;
    const stepX = rowLen > 1 ? spanX / (rowLen - 1) : 0;
    const px = marginX + rowIdx * stepX;
    // Slight noir council bow
    const norm = rowLen > 1 ? (rowIdx / (rowLen - 1)) * 2 - 1 : 0;
    const py = isTop ? 185 + Math.abs(norm) * 34 : 375 + Math.abs(norm) * 28;
    boxes.push({
      seat_id: cast[i].seat_id,
      x: Math.round(px - w / 2),
      y: Math.round(py - h / 2),
      w,
      h,
      cx: Math.round(px),
      cy: Math.round(py)
    });
  }
  return boxes;
}

// Pure layout auditor (run in Vitest!) proving 0 card overlaps and 0 out-of-bounds cards for 7 & 15 seats.
export function auditStageLayout(cast: CastMember[]): {
  overlaps: Array<[string, string]>;
  outOfBounds: string[];
} {
  const boxes = computeSeatLayout(cast);
  const overlaps: Array<[string, string]> = [];
  const outOfBounds: string[] = [];

  for (const b of boxes) {
    if (b.x < 16 || b.y < 16 || b.x + b.w > STAGE_W - 16 || b.y + b.h > 720) {
      outOfBounds.push(b.seat_id);
    }
  }
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i];
      const b = boxes[j];
      const sepX = a.x + a.w + 8 <= b.x || b.x + b.w + 8 <= a.x;
      const sepY = a.y + a.h + 8 <= b.y || b.y + b.h + 8 <= a.y;
      if (!sepX && !sepY) {
        overlaps.push([a.seat_id, b.seat_id]);
      }
    }
  }
  return { overlaps, outOfBounds };
}

export function deriveSnapshotAtBeat(timeline: TheaterTimeline, beatIndex: number): StageStateSnapshot {
  const alive: Record<string, boolean> = {};
  const revealedByTable = new Set<string>();
  const votes: Record<string, string> = {};
  const mayorRevealed = new Set<string>();
  let activeWhisper: StageStateSnapshot['activeWhisper'] = null;
  let activeLastWill: StageStateSnapshot['activeLastWill'] = null;
  let activeJail: StageStateSnapshot['activeJail'] = null;

  for (const c of timeline.cast) alive[c.seat_id] = true;
  const castBy = Object.fromEntries(timeline.cast.map((c) => [c.seat_id, c]));

  const end = Math.min(beatIndex, timeline.beats.length - 1);
  for (let i = 0; i <= end; i++) {
    const b = timeline.beats[i];
    if (b.kind === 'phase') {
      if (b.phase.includes('Night') || b.phase === 'DayDiscussion') {
        for (const k of Object.keys(votes)) delete votes[k];
      }
      activeWhisper = null;
      activeLastWill = null;
      if (!b.phase.includes('Jail')) activeJail = null;
    } else if (b.kind === 'nomination' || b.kind === 'vote') {
      if (b.actor_seat && b.target_seat && b.meta?.verdict !== 'INNOCENT' && b.meta?.verdict !== 'ABSTAIN') {
        votes[b.actor_seat] = b.target_seat;
      }
    } else if (b.kind === 'mayor_reveal' && b.actor_seat) {
      mayorRevealed.add(b.actor_seat);
      revealedByTable.add(b.actor_seat);
    } else if (b.kind === 'death' && b.target_seat) {
      alive[b.target_seat] = false;
      if (b.meta?.cleaned !== 'true') {
        revealedByTable.add(b.target_seat);
      }
      if (i === end && b.meta?.last_will) {
        const cm = castBy[b.target_seat];
        activeLastWill = {
          seat: b.target_seat,
          name: cm?.display_name ?? b.target_seat,
          role: b.meta?.revealed_role ?? cm?.role ?? 'UNKNOWN',
          text: b.meta.last_will
        };
      }
    } else if ((b.kind === 'whisper_announce' || b.kind === 'whisper_secret') && b.actor_seat && b.target_seat) {
      if (i >= end - 1) {
        const prevText: string = activeWhisper !== null ? activeWhisper.text : '';
        activeWhisper = {
          from: b.actor_seat,
          to: b.target_seat,
          text: b.kind === 'whisper_secret' ? b.text : prevText
        };
      }
    } else if (b.kind === 'jail_chat' && b.actor_seat && b.target_seat) {
      if (i === end) {
        activeJail = {
          jailor: b.meta?.speaker_role === 'JAILOR' ? b.actor_seat : 'JAILOR',
          prisoner: b.target_seat,
          speaker: b.actor_seat,
          text: b.text
        };
      }
    }
  }

  return { alive, revealedByTable, votes, activeWhisper, activeLastWill, activeJail, mayorRevealed };
}

function drawTeamShape(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  faction: string
): void {
  ctx.beginPath();
  if (faction === 'Mafia') {
    const cut = 12;
    ctx.moveTo(x + cut, y);
    ctx.lineTo(x + w - cut, y);
    ctx.lineTo(x + w, y + cut);
    ctx.lineTo(x + w, y + h - cut);
    ctx.lineTo(x + w - cut, y + h);
    ctx.lineTo(x + cut, y + h);
    ctx.lineTo(x, y + h - cut);
    ctx.lineTo(x, y + cut);
    ctx.closePath();
  } else if (faction === 'NeutralKilling' || faction === 'NeutralEvil') {
    const cut = 16;
    ctx.moveTo(x + cut, y);
    ctx.lineTo(x + w - cut, y);
    ctx.lineTo(x + w, y + h / 2);
    ctx.lineTo(x + w - cut, y + h);
    ctx.lineTo(x + cut, y + h);
    ctx.lineTo(x, y + h / 2);
    ctx.closePath();
  } else {
    ctx.roundRect(x, y, w, h, 8);
  }
}

function drawHatch(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  color: string
): void {
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, w, h);
  ctx.clip();
  ctx.strokeStyle = color;
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  for (let k = -h; k < w + h; k += 10) {
    ctx.moveTo(x + k, y + h);
    ctx.lineTo(x + k + h, y);
  }
  ctx.stroke();
  ctx.restore();
}

function wrapLines(ctx: CanvasRenderingContext2D, text: string, maxWidth: number, maxLines: number): string[] {
  const words = text.trim().split(/\s+/);
  const lines: string[] = [];
  let cur = '';
  for (const w of words) {
    const test = cur ? `${cur} ${w}` : w;
    if (ctx.measureText(test).width <= maxWidth) {
      cur = test;
    } else {
      if (cur) lines.push(cur);
      cur = w;
      if (lines.length >= maxLines) break;
    }
  }
  if (cur && lines.length < maxLines) lines.push(cur);
  return lines;
}

export function renderNoirFrame(
  ctx: CanvasRenderingContext2D,
  timeline: TheaterTimeline,
  beatIndex: number,
  opts: RenderOptions
): void {
  const beat: TheaterBeat | undefined = timeline.beats[beatIndex];
  const snap = deriveSnapshotAtBeat(timeline, beatIndex);
  const boxes = computeSeatLayout(timeline.cast);
  const boxBy = Object.fromEntries(boxes.map((b) => [b.seat_id, b]));
  const castBy = Object.fromEntries(timeline.cast.map((c) => [c.seat_id, c]));

  const isNight = beat?.phase.toLowerCase().includes('night') ?? false;
  const isTrial = beat?.phase.toLowerCase().includes('trial') || beat?.phase.toLowerCase().includes('defense');

  // 1. Noir atmospheric backdrop
  const bg = ctx.createRadialGradient(STAGE_W / 2, 260, 80, STAGE_W / 2, STAGE_H / 2, 1180);
  if (isNight) {
    bg.addColorStop(0, '#141927');
    bg.addColorStop(1, PALETTE.BG_NIGHT);
  } else if (isTrial) {
    bg.addColorStop(0, '#2A1417');
    bg.addColorStop(1, PALETTE.BG_TRIAL);
  } else {
    bg.addColorStop(0, '#211D18');
    bg.addColorStop(1, PALETTE.BG_DAY);
  }
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, STAGE_W, STAGE_H);

  // Subtle noir grid / corkboard evidence lines
  ctx.strokeStyle = 'rgba(243, 236, 224, 0.035)';
  ctx.lineWidth = 1;
  for (let x = 80; x < STAGE_W; x += 80) {
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, STAGE_H);
    ctx.stroke();
  }

  // 2. Top-left Phase Dossier Chip & Top-right Mode Badge
  ctx.save();
  ctx.fillStyle = 'rgba(12, 11, 10, 0.85)';
  ctx.strokeStyle = isNight ? '#4C6B94' : isTrial ? '#B3122E' : '#9A8446';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.roundRect(42, 30, 420, 56, 6);
  ctx.fill();
  ctx.stroke();

  ctx.fillStyle = PALETTE.CREAM;
  ctx.font = '700 28px "Bebas Neue", sans-serif';
  const phaseLabel = beat ? `DAY ${beat.day}  ·  ${beat.phase.replace(/([A-Z])/g, ' $1').trim().toUpperCase()}` : 'DOSSIER READY';
  ctx.fillText(phaseLabel, 64, 68);

  // Ruleset + Mode pill top-right
  ctx.fillStyle = 'rgba(12, 11, 10, 0.85)';
  ctx.strokeStyle = opts.godMode ? '#B3122E' : '#3F607B';
  ctx.beginPath();
  ctx.roundRect(STAGE_W - 410, 30, 368, 56, 6);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = opts.godMode ? '#FF7085' : '#9CC0DC';
  ctx.font = '600 18px "JetBrains Mono", monospace';
  ctx.fillText(
    `${timeline.ruleset_id.toUpperCase()}  ·  ${opts.godMode ? 'GOD MODE X-RAY' : 'FOG-OF-WAR PLAY'}`,
    STAGE_W - 388,
    64
  );
  ctx.restore();

  // 3. Vote / Nomination Amber Twine Arrows
  for (const [voter, target] of Object.entries(snap.votes)) {
    const a = boxBy[voter];
    const b = boxBy[target];
    if (!a || !b) continue;
    ctx.save();
    ctx.strokeStyle = 'rgba(236, 213, 138, 0.72)';
    ctx.lineWidth = 3;
    ctx.beginPath();
    const mx = (a.cx + b.cx) / 2;
    const my = (a.cy + b.cy) / 2 - 28;
    ctx.moveTo(a.cx, a.cy);
    ctx.quadraticCurveTo(mx, my, b.cx, b.cy);
    ctx.stroke();
    ctx.restore();
  }

  // 4. Active Whisper Dashed Gold Arc
  if (snap.activeWhisper) {
    const a = boxBy[snap.activeWhisper.from];
    const b = boxBy[snap.activeWhisper.to];
    if (a && b) {
      ctx.save();
      ctx.setLineDash([10, 8]);
      ctx.strokeStyle = '#F5C451';
      ctx.lineWidth = 4;
      ctx.beginPath();
      const mx = (a.cx + b.cx) / 2;
      const my = (a.cy + b.cy) / 2 - 70;
      ctx.moveTo(a.cx, a.cy);
      ctx.quadraticCurveTo(mx, my, b.cx, b.cy);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = '#0C0B0A';
      ctx.fillRect(mx - 82, my - 18, 164, 30);
      ctx.fillStyle = '#F5C451';
      ctx.font = '700 16px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText('WHISPERED', mx, my + 3);
      ctx.restore();
    }
  }

  // 5. Seat Dossier Cards
  for (const box of boxes) {
    const c = castBy[box.seat_id];
    const isAlive = snap.alive[box.seat_id] ?? true;
    const tableKnows = snap.revealedByTable.has(box.seat_id);
    const showRole = opts.godMode || tableKnows;
    const isSpeaker = beat?.actor_seat === box.seat_id;
    const isTarget = beat?.target_seat === box.seat_id;
    const isSuspectedByViewer = !opts.godMode && opts.viewerSuspects.has(box.seat_id);

    ctx.save();
    if (!isAlive) ctx.globalAlpha = 0.56;

    // Speaker spotlight glow (pulsed by audio level)
    if (isSpeaker) {
      ctx.shadowColor = c.faction === 'Mafia' && showRole ? '#FF3A56' : '#ECD58A';
      ctx.shadowBlur = 24 + opts.audioLevel * 28;
    } else if (isTarget && beat?.kind === 'death') {
      ctx.shadowColor = '#FF2A44';
      ctx.shadowBlur = 32;
    }

    const effFaction = showRole ? c.faction : 'Unknown';
    drawTeamShape(ctx, box.x, box.y, box.w, box.h, effFaction);

    ctx.fillStyle =
      effFaction === 'Mafia'
        ? PALETTE.MAFIA_PAPER
        : effFaction === 'Town'
          ? PALETTE.TOWN_PAPER
          : effFaction === 'NeutralKilling' || effFaction === 'NeutralEvil'
            ? PALETTE.NEUTRAL_PAPER
            : PALETTE.UNKNOWN_PAPER;
    ctx.fill();

    ctx.lineWidth = isSpeaker ? 4 : isSuspectedByViewer ? 3.5 : 2;
    ctx.strokeStyle = isSpeaker
      ? '#ECD58A'
      : isSuspectedByViewer
        ? '#FF5964'
        : effFaction === 'Mafia'
          ? PALETTE.MAFIA
          : effFaction === 'Town'
            ? PALETTE.TOWN
            : effFaction === 'NeutralKilling' || effFaction === 'NeutralEvil'
              ? PALETTE.NEUTRAL
              : '#4A443C';
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Lab brand tab on left edge
    const labColor = LAB_COLOR_MAP[c.lab.toLowerCase()] ?? '#9A8446';
    ctx.fillStyle = labColor;
    ctx.fillRect(box.x + 4, box.y + 10, 6, box.h - 20);

    // Role top band (hatched = only viewer knows in God Mode; solid = table learned via death flip/Mayor)
    const bandH = 26;
    if (showRole) {
      ctx.fillStyle =
        c.faction === 'Mafia'
          ? PALETTE.MAFIA
          : c.faction === 'Town'
            ? PALETTE.TOWN
            : PALETTE.NEUTRAL;
      ctx.fillRect(box.x + 12, box.y + 4, box.w - 24, bandH);
      if (!tableKnows) {
        drawHatch(ctx, box.x + 12, box.y + 4, box.w - 24, bandH, 'rgba(0,0,0,0.28)');
      }
      ctx.fillStyle = '#FFFFFF';
      ctx.font = '700 13px "JetBrains Mono", monospace';
      ctx.fillText(
        `${c.role.toUpperCase()}${tableKnows ? ' ✓' : ''}`,
        box.x + 20,
        box.y + 22
      );
    } else {
      ctx.fillStyle = '#332E28';
      ctx.fillRect(box.x + 12, box.y + 4, box.w - 24, bandH);
      ctx.fillStyle = '#A89F91';
      ctx.font = '600 12px "JetBrains Mono", monospace';
      ctx.fillText(isSuspectedByViewer ? 'MARKED SUSPECT' : 'ROLE HIDDEN', box.x + 20, box.y + 21);
    }

    // Seat name & model label
    const ink =
      effFaction === 'Town'
        ? PALETTE.TOWN_INK
        : effFaction === 'Mafia'
          ? PALETTE.MAFIA_INK
          : effFaction === 'NeutralKilling' || effFaction === 'NeutralEvil'
            ? PALETTE.NEUTRAL_INK
            : PALETTE.UNKNOWN_INK;

    ctx.fillStyle = ink;
    ctx.font = `700 ${boxes.length > 8 ? 22 : 26}px "Bebas Neue", sans-serif`;
    ctx.fillText(`${c.seat_id}  ${c.display_name.toUpperCase()}`, box.x + 18, box.y + 56);

    ctx.fillStyle = effFaction === 'Town' ? '#3B3934' : '#C9C0B1';
    ctx.font = `500 ${boxes.length > 8 ? 12 : 14}px "Inter", sans-serif`;
    const modelShort = c.model_label.length > 20 ? `${c.model_label.slice(0, 19)}…` : c.model_label;
    ctx.fillText(modelShort, box.x + 18, box.y + (boxes.length > 8 ? 78 : 86));

    // Lab logo right side
    const img = opts.logoImages[c.lab.toLowerCase()];
    if (img && img.complete && img.naturalWidth > 0) {
      ctx.drawImage(img, box.x + box.w - 38, box.y + box.h - 38, 24, 24);
    }

    // ELIMINATED red noir rubber stamp
    if (!isAlive) {
      ctx.save();
      ctx.translate(box.cx, box.cy);
      ctx.rotate(-0.16);
      ctx.strokeStyle = '#E04258';
      ctx.lineWidth = 3;
      ctx.strokeRect(-62, -16, 124, 32);
      ctx.fillStyle = 'rgba(12, 11, 10, 0.85)';
      ctx.fillRect(-60, -14, 120, 28);
      ctx.fillStyle = '#FF6074';
      ctx.font = '700 18px "Special Elite", monospace';
      ctx.textAlign = 'center';
      ctx.fillText('ELIMINATED', 0, 7);
      ctx.restore();
    }

    ctx.restore();
  }

  // 6. Bottom Dramatic Dialogue / Last Will / Jail / Verdict Theater Bay (y = 740..1040)
  ctx.save();
  const bayX = 64;
  const bayY = 744;
  const bayW = STAGE_W - 128;
  const bayH = 294;

  ctx.fillStyle = 'rgba(12, 11, 10, 0.92)';
  ctx.strokeStyle =
    beat?.kind === 'mafia_chat'
      ? '#B3122E'
      : beat?.kind === 'jail_chat'
        ? '#5891C8'
        : beat?.kind === 'death' || beat?.kind === 'verdict'
          ? '#E04258'
          : '#5C5243';
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  ctx.roundRect(bayX, bayY, bayW, bayH, 10);
  ctx.fill();
  ctx.stroke();

  if (beat) {
    const actor = beat.actor_seat ? castBy[beat.actor_seat] : null;
    const tagText =
      beat.kind === 'mafia_chat'
        ? 'MAFIA BACKROOM EAVESDROP'
        : beat.kind === 'jail_chat'
          ? 'NIGHT JAIL INTERROGATION'
          : beat.kind === 'defense'
            ? 'TRIAL STAND — DEFENSE SPEECH'
            : beat.kind === 'death'
              ? 'ELIMINATION DOSSIER'
              : beat.kind === 'verdict'
                ? 'FINAL VERDICT'
                : beat.kind === 'whisper_announce' || beat.kind === 'whisper_secret'
                  ? 'DAYTIME WHISPER'
                  : 'TABLE FLOOR';

    // Channel pill
    ctx.fillStyle =
      beat.kind === 'mafia_chat' || beat.kind === 'death'
        ? '#8F1626'
        : beat.kind === 'jail_chat'
          ? '#274A68'
          : '#2C261F';
    ctx.beginPath();
    ctx.roundRect(bayX + 28, bayY + 22, 310, 32, 4);
    ctx.fill();
    ctx.fillStyle = PALETTE.CREAM;
    ctx.font = '700 15px "JetBrains Mono", monospace';
    ctx.fillText(tagText, bayX + 42, bayY + 43);

    // Speaker header
    if (actor) {
      ctx.fillStyle = '#ECD58A';
      ctx.font = '700 32px "Bebas Neue", sans-serif';
      const showRole = opts.godMode || snap.revealedByTable.has(actor.seat_id);
      const roleSuffix = showRole ? `  ·  ${actor.role.toUpperCase()}` : '';
      ctx.fillText(
        `${actor.seat_id} ${actor.display_name.toUpperCase()}  (${actor.model_label})${roleSuffix}`,
        bayX + 358,
        bayY + 48
      );
    }

    // Main caption text (respects Fog-of-War masking for secret Mafia/Whisper/Jail beats!)
    const isSecretChannel =
      beat.visibility === 'Mafia' || beat.visibility === 'Whisper' || beat.visibility === 'Jail';
    const displayText =
      isSecretChannel && !opts.godMode
        ? '[CLASSIFIED CHANNEL — SWITCH TO GOD MODE X-RAY TO EAVESDROP]'
        : beat.kind === 'verdict'
          ? `${timeline.winner_faction} VICTORY — ${timeline.reason.replaceAll('_', ' ')}`
          : beat.kind === 'death'
            ? `${castBy[beat.target_seat ?? '']?.display_name ?? beat.target_seat ?? 'A player'} was eliminated (${beat.meta?.cause ?? 'unknown'}).${beat.meta?.revealed_role ? ` Role flipped: ${beat.meta.revealed_role}.` : ''}`
            : beat.text || `${beat.kind} · ${beat.phase}`;

    ctx.fillStyle = isSecretChannel && !opts.godMode ? '#8C8275' : PALETTE.CREAM;
    ctx.font = '400 30px "Courier Prime", Georgia, serif';
    const lines = wrapLines(ctx, displayText, bayW - 96, 4);
    lines.forEach((ln, idx) => {
      ctx.fillText(ln, bayX + 34, bayY + 106 + idx * 42);
    });

    // Optional Last Will paper slip on right of theater bay during death beats!
    if (snap.activeLastWill) {
      const wx = bayX + bayW - 540;
      const wy = bayY + 20;
      ctx.fillStyle = '#EFE7D4';
      ctx.fillRect(wx, wy, 512, 250);
      ctx.strokeStyle = '#9A8446';
      ctx.lineWidth = 2;
      ctx.strokeRect(wx, wy, 512, 250);
      ctx.fillStyle = '#8F1626';
      ctx.font = '700 18px "Special Elite", monospace';
      ctx.fillText(`LAST WILL OF ${snap.activeLastWill.name.toUpperCase()}`, wx + 18, wy + 34);
      ctx.fillStyle = '#1B1814';
      ctx.font = '400 19px "Courier Prime", monospace';
      wrapLines(ctx, snap.activeLastWill.text, 476, 7).forEach((ln, i) => {
        ctx.fillText(ln, wx + 18, wy + 68 + i * 26);
      });
    }
  }
  ctx.restore();
}
