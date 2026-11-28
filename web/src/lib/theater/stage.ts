// Browser-native 60fps Deterministic Noir Cinema Stage Renderer (Canvas2D).
// Renders Classic 7 (horseshoe) and Full Salem 15 (double council) with zero raw enum jargon.

import type { CastMember, TheaterBeat, TheaterTimeline } from '../types';
import { LAB_COLOR_MAP } from '../api';
import { formatFaction, formatPhase, formatReason, formatRole, formatRuleset } from '../format';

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
  MAFIA_PAPER: '#5F111D',
  MAFIA_INK: '#F6E9DC',
  TOWN: '#3A5E7A',
  TOWN_PAPER: '#DDD8CC',
  TOWN_INK: '#15140F',
  NEUTRAL: '#B58428',
  NEUTRAL_PAPER: '#3A2C12',
  NEUTRAL_INK: '#F9EED7',
  UNKNOWN_PAPER: '#221F1B',
  UNKNOWN_INK: '#E8E1D4',
  TWINE: '#ECD58A',
  CREAM: '#F3ECE0',
  BG_DAY: '#141210',
  BG_NIGHT: '#080A10',
  BG_TRIAL: '#181010'
};

export function computeSeatLayout(cast: CastMember[]): SeatBox[] {
  const n = cast.length;
  if (n <= 8) {
    const w = 224;
    const h = 114;
    const marginX = 152;
    const spanX = STAGE_W - marginX * 2;
    return cast.map((c, idx) => {
      const frac = n === 1 ? 0.5 : idx / (n - 1);
      const norm = frac * 2 - 1;
      const px = marginX + frac * spanX;
      const py = 215 + norm * norm * 255;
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

  const w = 198;
  const h = 98;
  const topCount = Math.ceil(n / 2);
  const botCount = n - topCount;
  const boxes: SeatBox[] = [];

  for (let i = 0; i < n; i++) {
    const isTop = i < topCount;
    const rowIdx = isTop ? i : i - topCount;
    const rowLen = isTop ? topCount : botCount;
    const marginX = isTop ? 130 : 210;
    const spanX = STAGE_W - marginX * 2;
    const stepX = rowLen > 1 ? spanX / (rowLen - 1) : 0;
    const px = marginX + rowIdx * stepX;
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
          role: formatRole(b.meta?.revealed_role ?? cm?.role ?? 'Unknown'),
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
          jailor: b.meta?.speaker_role === 'JAILOR' ? b.actor_seat : 'Jailor',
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
    ctx.roundRect(x, y, w, h, 9);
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

export function formatBeatCaption(
  beat: TheaterBeat,
  timeline: TheaterTimeline,
  castBy: Record<string, CastMember>,
  godMode: boolean
): { channel: string; headline: string; body: string } {
  const actor = beat.actor_seat ? castBy[beat.actor_seat] : null;
  const target = beat.target_seat ? castBy[beat.target_seat] : null;
  const isSecret = beat.visibility === 'Mafia' || beat.visibility === 'Whisper' || beat.visibility === 'Jail';

  const channel =
    beat.kind === 'mafia_chat'
      ? 'Mafia Backroom'
      : beat.kind === 'jail_chat'
        ? 'Jail Interrogation'
        : beat.kind === 'defense'
          ? 'Defense on Trial'
          : beat.kind === 'death'
            ? 'Elimination'
            : beat.kind === 'verdict'
              ? 'Final Verdict'
              : beat.kind === 'mayor_reveal'
                ? 'Mayor Reveals'
                : beat.kind === 'whisper_announce' || beat.kind === 'whisper_secret'
                  ? 'Private Whisper'
                  : beat.kind === 'nomination' || beat.kind === 'vote'
                    ? 'Vote Cast'
                    : beat.kind === 'phase'
                      ? formatPhase(beat.phase)
                      : 'Table Discussion';

  const headline = actor ? `${actor.display_name} · ${actor.model_label}` : formatPhase(beat.phase);

  if (isSecret && !godMode) {
    return {
      channel,
      headline,
      body: 'Hidden channel — enable "Show All Roles" in Settings to eavesdrop.'
    };
  }
  if (beat.kind === 'verdict') {
    return {
      channel,
      headline: `${formatFaction(timeline.winner_faction)} Victory`,
      body: formatReason(timeline.reason)
    };
  }
  if (beat.kind === 'death') {
    const victimName = target?.display_name ?? beat.target_seat ?? 'A player';
    const cause =
      beat.meta?.cause === 'TrialExecution'
        ? 'voted out at trial'
        : beat.meta?.cause === 'MafiaKill'
          ? 'eliminated by the Mafia'
          : beat.meta?.cause === 'SerialKill'
            ? 'eliminated by the Serial Killer'
            : beat.meta?.cause === 'JailExecute'
              ? 'executed by the Jailor'
              : beat.meta?.cause === 'VigilanteShoot'
                ? 'shot by the Vigilante'
                : 'eliminated';
    const flip = beat.meta?.revealed_role ? ` Role revealed: ${formatRole(beat.meta.revealed_role)}.` : '';
    return { channel, headline: `${victimName} Eliminated`, body: `${victimName} was ${cause}.${flip}` };
  }
  if (beat.kind === 'phase') {
    const descMap: Record<string, string> = {
      Night0MafiaIntro: 'The Mafia meet in private to plan their opening bluffs.',
      DayDiscussion: `Day ${beat.day} begins. Players debate claims and look for contradictions.`,
      DayNomination: `Day ${beat.day} nominations open to put a suspect on trial.`,
      DayDefense: 'The accused takes the stand to defend themselves.',
      DayTrialVote: 'The table casts final Guilty or Innocent votes.',
      NightJail: 'The Jailor privately interrogates a detainee under cover of night.',
      NightMafiaChat: 'The Mafia confer in secret to choose tonight’s target.',
      NightActions: 'Night falls as special roles act in the dark.'
    };
    return {
      channel,
      headline: `Day ${beat.day} · ${formatPhase(beat.phase)}`,
      body: descMap[beat.phase] ?? `Transitioning to ${formatPhase(beat.phase)}.`
    };
  }
  if (beat.kind === 'vote' && actor && target) {
    const v = (beat.meta?.verdict ?? 'GUILTY').toLowerCase();
    return {
      channel,
      headline,
      body: `${actor.display_name} voted ${v} on ${target.display_name}.`
    };
  }
  if (beat.kind === 'nomination' && actor && target) {
    return {
      channel,
      headline,
      body: `${actor.display_name} nominated ${target.display_name} for trial.`
    };
  }
  if (beat.kind === 'mayor_reveal' && actor) {
    return {
      channel,
      headline,
      body: `${actor.display_name} revealed as the Mayor (votes now count 3×).`
    };
  }
  if (beat.kind === 'whisper_announce' && actor && target) {
    return {
      channel,
      headline,
      body: `${actor.display_name} whispered privately to ${target.display_name}.`
    };
  }
  return {
    channel,
    headline,
    body: beat.text || formatPhase(beat.phase)
  };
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

  // 1. Atmospheric noir gradient
  const bg = ctx.createRadialGradient(STAGE_W / 2, 260, 80, STAGE_W / 2, STAGE_H / 2, 1180);
  if (isNight) {
    bg.addColorStop(0, '#141a29');
    bg.addColorStop(1, PALETTE.BG_NIGHT);
  } else if (isTrial) {
    bg.addColorStop(0, '#2a1417');
    bg.addColorStop(1, PALETTE.BG_TRIAL);
  } else {
    bg.addColorStop(0, '#211d18');
    bg.addColorStop(1, PALETTE.BG_DAY);
  }
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, STAGE_W, STAGE_H);

  // Subtle vertical framing lines
  ctx.strokeStyle = 'rgba(243, 236, 224, 0.03)';
  ctx.lineWidth = 1;
  for (let x = 120; x < STAGE_W; x += 120) {
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, STAGE_H);
    ctx.stroke();
  }

  // 2. Clean Top Phase Header & Quiet Ruleset Tag
  ctx.save();
  ctx.fillStyle = 'rgba(12, 11, 10, 0.76)';
  ctx.strokeStyle = isNight ? '#4C6B94' : isTrial ? '#B3122E' : '#7E6E46';
  ctx.lineWidth = 1.8;
  ctx.beginPath();
  ctx.roundRect(42, 30, 460, 52, 10);
  ctx.fill();
  ctx.stroke();

  ctx.fillStyle = PALETTE.CREAM;
  ctx.font = '700 26px "Bebas Neue", sans-serif';
  const phaseLabel = beat
    ? beat.day === 0
      ? formatPhase(beat.phase).toUpperCase()
      : `DAY ${beat.day}  ·  ${formatPhase(beat.phase).toUpperCase()}`
    : 'READY TO PLAY';
  ctx.fillText(phaseLabel, 64, 65);

  ctx.fillStyle = 'rgba(12, 11, 10, 0.72)';
  ctx.strokeStyle = 'rgba(243, 236, 224, 0.14)';
  ctx.beginPath();
  ctx.roundRect(STAGE_W - 372, 30, 330, 52, 10);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = opts.godMode ? '#ECD58A' : '#9CC0DC';
  ctx.font = '600 17px "Inter", sans-serif';
  ctx.textAlign = 'right';
  ctx.fillText(
    `${formatRuleset(timeline.ruleset_id)}  ·  ${opts.godMode ? 'Roles Visible' : 'Spoiler-Free'}`,
    STAGE_W - 64,
    62
  );
  ctx.restore();

  // 3. Vote Twine Arrows
  for (const [voter, target] of Object.entries(snap.votes)) {
    const a = boxBy[voter];
    const b = boxBy[target];
    if (!a || !b) continue;
    ctx.save();
    ctx.strokeStyle = 'rgba(236, 213, 138, 0.65)';
    ctx.lineWidth = 3;
    ctx.beginPath();
    const mx = (a.cx + b.cx) / 2;
    const my = (a.cy + b.cy) / 2 - 28;
    ctx.moveTo(a.cx, a.cy);
    ctx.quadraticCurveTo(mx, my, b.cx, b.cy);
    ctx.stroke();
    ctx.restore();
  }

  // 4. Active Whisper Arc
  if (snap.activeWhisper) {
    const a = boxBy[snap.activeWhisper.from];
    const b = boxBy[snap.activeWhisper.to];
    if (a && b) {
      ctx.save();
      ctx.setLineDash([10, 8]);
      ctx.strokeStyle = '#F5C451';
      ctx.lineWidth = 3.5;
      ctx.beginPath();
      const mx = (a.cx + b.cx) / 2;
      const my = (a.cy + b.cy) / 2 - 66;
      ctx.moveTo(a.cx, a.cy);
      ctx.quadraticCurveTo(mx, my, b.cx, b.cy);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = '#0C0B0A';
      ctx.beginPath();
      ctx.roundRect(mx - 68, my - 16, 136, 28, 6);
      ctx.fill();
      ctx.fillStyle = '#F5C451';
      ctx.font = '700 14px "Inter", sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('WHISPER', mx, my + 3);
      ctx.restore();
    }
  }

  // 5. Seat Cards
  for (const box of boxes) {
    const c = castBy[box.seat_id];
    const isAlive = snap.alive[box.seat_id] ?? true;
    const tableKnows = snap.revealedByTable.has(box.seat_id);
    const showRole = opts.godMode || tableKnows;
    const isSpeaker = beat?.actor_seat === box.seat_id;
    const isTarget = beat?.target_seat === box.seat_id;
    const isSuspectedByViewer = !opts.godMode && opts.viewerSuspects.has(box.seat_id);

    ctx.save();
    if (!isAlive) ctx.globalAlpha = 0.5;

    if (isSpeaker) {
      ctx.shadowColor = c.faction === 'Mafia' && showRole ? '#FF3A56' : '#ECD58A';
      ctx.shadowBlur = 26 + opts.audioLevel * 30;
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

    // Lab color accent bar
    const labColor = LAB_COLOR_MAP[c.lab.toLowerCase()] ?? '#9A8446';
    ctx.fillStyle = labColor;
    ctx.fillRect(box.x + 4, box.y + 10, 5, box.h - 20);

    // Role band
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
        drawHatch(ctx, box.x + 12, box.y + 4, box.w - 24, bandH, 'rgba(0,0,0,0.24)');
      }
      ctx.fillStyle = '#FFFFFF';
      ctx.font = '700 13px "Inter", sans-serif';
      ctx.fillText(
        `${formatRole(c.role).toUpperCase()}${tableKnows ? ' ✓' : ''}`,
        box.x + 20,
        box.y + 22
      );
    } else {
      ctx.fillStyle = '#332E28';
      ctx.fillRect(box.x + 12, box.y + 4, box.w - 24, bandH);
      ctx.fillStyle = isSuspectedByViewer ? '#FF8596' : '#A89F91';
      ctx.font = '600 12px "Inter", sans-serif';
      ctx.fillText(isSuspectedByViewer ? 'SUSPECT' : 'HIDDEN ROLE', box.x + 20, box.y + 21);
    }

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
    ctx.fillText(c.display_name.toUpperCase(), box.x + 18, box.y + 56);

    ctx.fillStyle = effFaction === 'Town' ? '#3B3934' : '#C9C0B1';
    ctx.font = `500 ${boxes.length > 8 ? 12 : 14}px "Inter", sans-serif`;
    const modelShort = c.model_label.length > 20 ? `${c.model_label.slice(0, 19)}…` : c.model_label;
    ctx.fillText(modelShort, box.x + 18, box.y + (boxes.length > 8 ? 78 : 86));

    const img = opts.logoImages[c.lab.toLowerCase()];
    if (img && img.complete && img.naturalWidth > 0) {
      ctx.drawImage(img, box.x + box.w - 36, box.y + box.h - 36, 22, 22);
    }

    if (!isAlive) {
      ctx.save();
      ctx.translate(box.cx, box.cy);
      ctx.rotate(-0.15);
      ctx.strokeStyle = '#E04258';
      ctx.lineWidth = 3;
      ctx.strokeRect(-58, -15, 116, 30);
      ctx.fillStyle = 'rgba(12, 11, 10, 0.88)';
      ctx.fillRect(-56, -13, 112, 26);
      ctx.fillStyle = '#FF6074';
      ctx.font = '700 17px "Special Elite", monospace';
      ctx.textAlign = 'center';
      ctx.fillText('OUT', 0, 6);
      ctx.restore();
    }

    ctx.restore();
  }

  // 6. Cinematic Bottom Subtitle Bay (y = 744..1038)
  ctx.save();
  const bayX = 64;
  const bayY = 748;
  const bayW = STAGE_W - 128;
  const bayH = 286;

  ctx.fillStyle = 'rgba(12, 11, 10, 0.9)';
  ctx.strokeStyle =
    beat?.kind === 'mafia_chat'
      ? '#B3122E'
      : beat?.kind === 'jail_chat'
        ? '#5891C8'
        : beat?.kind === 'death' || beat?.kind === 'verdict'
          ? '#E04258'
          : 'rgba(243, 236, 224, 0.16)';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.roundRect(bayX, bayY, bayW, bayH, 14);
  ctx.fill();
  ctx.stroke();

  if (beat) {
    const actor = beat.actor_seat ? castBy[beat.actor_seat] : null;
    const caption = formatBeatCaption(beat, timeline, castBy, opts.godMode);

    // Channel pill
    ctx.fillStyle =
      beat.kind === 'mafia_chat' || beat.kind === 'death'
        ? '#8F1626'
        : beat.kind === 'jail_chat'
          ? '#274A68'
          : '#29241E';
    ctx.beginPath();
    ctx.roundRect(bayX + 28, bayY + 24, 240, 32, 6);
    ctx.fill();
    ctx.fillStyle = PALETTE.CREAM;
    ctx.font = '600 15px "Inter", sans-serif';
    ctx.fillText(caption.channel.toUpperCase(), bayX + 42, bayY + 45);

    // Speaker header
    ctx.fillStyle = '#ECD58A';
    ctx.font = '700 32px "Bebas Neue", sans-serif';
    const roleSuffix =
      actor && (opts.godMode || snap.revealedByTable.has(actor.seat_id))
        ? `  ·  ${formatRole(actor.role).toUpperCase()}`
        : '';
    ctx.fillText(`${caption.headline.toUpperCase()}${roleSuffix}`, bayX + 288, bayY + 50);

    // Readable dialogue body
    const textWidth = snap.activeLastWill ? bayW - 600 : bayW - 72;
    ctx.fillStyle = PALETTE.CREAM;
    ctx.font = '400 32px "Inter", -apple-system, sans-serif';
    const lines = wrapLines(ctx, caption.body, textWidth, 4);
    lines.forEach((ln, idx) => {
      ctx.fillText(ln, bayX + 32, bayY + 112 + idx * 44);
    });

    // Optional Last Will card on right during eliminations
    if (snap.activeLastWill) {
      const wx = bayX + bayW - 532;
      const wy = bayY + 20;
      ctx.fillStyle = '#EFE7D4';
      ctx.beginPath();
      ctx.roundRect(wx, wy, 506, 246, 8);
      ctx.fill();
      ctx.strokeStyle = '#9A8446';
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.fillStyle = '#8F1626';
      ctx.font = '700 17px "Inter", sans-serif';
      ctx.fillText(`LAST WILL · ${snap.activeLastWill.name.toUpperCase()}`, wx + 18, wy + 34);
      ctx.fillStyle = '#1B1814';
      ctx.font = '400 19px "Courier Prime", monospace';
      wrapLines(ctx, snap.activeLastWill.text, 470, 7).forEach((ln, i) => {
        ctx.fillText(ln, wx + 18, wy + 68 + i * 26);
      });
    }
  }
  ctx.restore();
}
