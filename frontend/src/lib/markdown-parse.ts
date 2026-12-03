/**
 * A tiny markdown parser for Ask answers. It only understands what answers use: headings,
 * bullet and numbered lists, paragraphs, **bold**, `inline code` and [cN] source markers.
 * It produces plain data (no HTML), so the renderer can stay free of raw model text.
 */

export type Inline =
  | { type: 'text'; text: string }
  | { type: 'bold'; text: string }
  | { type: 'code'; text: string }
  | { type: 'cite'; label: string };

export type Block =
  | { type: 'heading'; level: number; inline: Inline[] }
  | { type: 'paragraph'; inline: Inline[] }
  | { type: 'list'; ordered: boolean; items: Inline[][] };

const INLINE_RE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[c\d+\])/g;
const HEADING_RE = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const BULLET_RE = /^\s*[-*+]\s+(.*)$/;
const ORDERED_RE = /^\s*\d+[.)]\s+(.*)$/;
// A marker that is still being typed at the end of a streamed answer: "[", "[c", "[c12".
const PARTIAL_MARKER_RE = /\[c?\d*$/;

export function parseInline(text: string): Inline[] {
  const out: Inline[] = [];
  for (const part of text.split(INLINE_RE)) {
    if (part === '') continue;
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      out.push({ type: 'bold', text: part.slice(2, -2) });
    } else if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      out.push({ type: 'code', text: part.slice(1, -1) });
    } else if (/^\[c\d+\]$/.test(part)) {
      out.push({ type: 'cite', label: part.slice(1, -1) });
    } else {
      out.push({ type: 'text', text: part });
    }
  }
  return out;
}

export function parseMarkdown(source: string, streaming = false): Block[] {
  const text = streaming ? source.replace(PARTIAL_MARKER_RE, '') : source;
  const blocks: Block[] = [];
  let paragraph: string[] = [];
  let list: { ordered: boolean; items: Inline[][] } | null = null;

  const closeParagraph = () => {
    if (paragraph.length > 0) {
      blocks.push({ type: 'paragraph', inline: parseInline(paragraph.join(' ')) });
      paragraph = [];
    }
  };
  const closeList = () => {
    if (list) {
      blocks.push({ type: 'list', ...list });
      list = null;
    }
  };
  const addItem = (ordered: boolean, item: string) => {
    closeParagraph();
    if (list && list.ordered !== ordered) closeList();
    list ??= { ordered, items: [] };
    list.items.push(parseInline(item));
  };

  for (const line of text.split(/\r?\n/)) {
    const heading = HEADING_RE.exec(line);
    const bullet = BULLET_RE.exec(line);
    const ordered = ORDERED_RE.exec(line);
    if (line.trim() === '') {
      closeParagraph();
      closeList();
    } else if (heading) {
      closeParagraph();
      closeList();
      blocks.push({ type: 'heading', level: heading[1].length, inline: parseInline(heading[2]) });
    } else if (bullet) {
      addItem(false, bullet[1]);
    } else if (ordered) {
      addItem(true, ordered[1]);
    } else {
      closeList();
      paragraph.push(line.trim());
    }
  }
  closeParagraph();
  closeList();
  return blocks;
}

/** Labels like "c2" in the order they first appear; the Nth one is the Nth citation. */
export function citeOrder(text: string): string[] {
  const seen: string[] = [];
  for (const match of text.matchAll(/\[(c\d+)\]/g)) {
    if (!seen.includes(match[1])) seen.push(match[1]);
  }
  return seen;
}
