const MAX_CLIP_CHARS = 400;

function sentenceEnd(text: string, streaming: boolean, minimum = 0, limit = MAX_CLIP_CHARS): number {
  const boundaries = /([.!?。！？।]+)(["”’')\]]*)(?=\s|$)|\n[ \t]*\n/g;
  let end = 0;
  for (const match of text.matchAll(boundaries)) {
    const candidate = match.index + match[0].length;
    if (candidate > limit) break;
    if (candidate < minimum) continue;
    const prefix = text.slice(0, match.index + (match[1] || '').length);
    const next = text.slice(candidate).trimStart();
    // An ellipsis can be a hesitation. Keep it in the same clip as what follows.
    if (/\.{2,}$/.test(prefix)) continue;
    if (/(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|vs|etc|no)|e\.g|i\.e)\.$/i.test(prefix) || /\b(?:[A-Z]\.)+$/.test(prefix)) continue;
    if (match[1] === '.' && streaming && candidate === text.length && /\d\.$/.test(prefix)) continue;
    if (match[2] && (streaming && !next || /^[a-z]/.test(next))) continue;
    end = candidate;
  }
  return end;
}

function longClipEnd(text: string, streaming: boolean, limit = MAX_CLIP_CHARS): number {
  const sentence = sentenceEnd(text, streaming, 0, limit);
  if (sentence) return sentence;
  const prefix = text.slice(0, limit);
  const clause = [...prefix.matchAll(/[,;:—–](?=\s)/g)].at(-1);
  if (clause && clause.index >= limit / 2) return clause.index + 1;
  const word = [...prefix.matchAll(/\s/g)].at(-1);
  if (word && word.index >= limit / 2) return word.index;
  return /[\uD800-\uDBFF]$/.test(prefix) ? limit - 1 : limit;
}

export function speechChunks(text: string, limit = MAX_CLIP_CHARS): string[] {
  let plain = text.replace(/```[^\n]*\n?/g, '').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/([,.;:!?])\s*—+\s*|\s*—+\s*([,.;:!?])|\s*—+\s*/g, (_dash, before, after) => `${before || after || ';'} `)
    .replace(/[*#_`]/g, '').replace(/\s+/g, ' ').trim();
  const chunks: string[] = [];
  while (plain) {
    const end = plain.length > limit ? longClipEnd(plain, false, limit) : plain.length;
    const clip = plain.slice(0, end).trim();
    if (/[\p{L}\p{N}]/u.test(clip)) chunks.push(clip);
    plain = plain.slice(end).trimStart();
  }
  return chunks;
}

/** Commit stable text once while a reply streams. Offsets refer to the raw reply. */
export function speechPortion(text: string, offset: number, final: boolean): { end: number; text: string } | null {
  if (offset >= text.length) return null;
  const pending = text.slice(offset);
  const end = final ? pending.length : pending.length > MAX_CLIP_CHARS ? longClipEnd(pending, true) : sentenceEnd(pending, true, 10);
  return end ? { end: offset + end, text: pending.slice(0, end) } : null;
}
