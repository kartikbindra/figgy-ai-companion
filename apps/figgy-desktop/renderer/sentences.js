// Splits a reply so its first sentence can play while the next one is synthesised.
const boundary = /[.!?]+["'”’)\]]*(?=\s)|\n\s*\n/g;
const abbreviation = /(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|Jr|Sr|vs|etc|e\.g|i\.e)|\b(?!I\b)[A-Z])\.$/;
const shortest = 12;
const longest = 3400; // Kokoro accepts 4000 characters in one request.
const spoken = /[\p{L}\p{N}]/u;

function fit(piece) {
  const parts = [];
  while (piece.length > longest) {
    const space = piece.lastIndexOf(' ', longest);
    const end = space > 0 ? space : longest;
    parts.push(piece.slice(0, end).trim());
    piece = piece.slice(end).trim();
  }
  if (piece) parts.push(piece);
  return parts;
}

export function splitSentences(text) {
  const whole = text.trim();
  const pieces = [];
  let start = 0;
  for (const match of whole.matchAll(boundary)) {
    const end = match.index + match[0].length;
    const piece = whole.slice(start, end).trim();
    // Too short to be worth a request, an ellipsis, an abbreviation, or a sentence that carries on.
    if (piece.length < shortest || match[0].startsWith('..') || abbreviation.test(piece) ||
        /^\s*\p{Ll}/u.test(whole.slice(end))) continue;
    pieces.push(piece);
    start = end;
  }
  const rest = whole.slice(start).trim();
  if (rest && !spoken.test(rest) && pieces.length) pieces.push(pieces.pop() + ' ' + rest);
  else if (rest) pieces.push(rest);
  // Never cut inside a sentence: the join is a stop of about 0.8 s, against 0.1 to 0.2 s for a dash spoken whole.
  return pieces.flatMap(fit);
}
