/**
 * A small part of Markdown, turned into plain data. The text comes from a model, so it is not
 * trusted: HTML stays text, pictures become their description, and only https links are links.
 * `at` is where a piece starts, which makes a stable key while text is still arriving.
 */
export type Inline =
  | { type: "text" | "code"; at: number; text: string }
  | { type: "bold"; at: number; children: Inline[] }
  | { type: "link"; at: number; text: string; url: string; host: string };

export interface Line {
  at: number;
  children: Inline[];
}

export type Block =
  | { type: "paragraph" | "heading"; at: number; children: Inline[] }
  | { type: "code"; at: number; text: string }
  | {
      type: "list";
      at: number;
      ordered: boolean;
      start: number;
      items: (Line & { depth: number })[];
    }
  | { type: "table"; at: number; head: Line[]; rows: { at: number; cells: Line[] }[] };

// The lengths are limited so that no input makes these slow.
const INLINE =
  /`([^`\n]{1,2000})`|\*\*([^*\n]{1,2000})\*\*|!\[([^\]\n]{0,300})\]\([^)\n]{0,2000}\)|\[([^\]\n]{1,300})\]\(([^)\s]{0,2000})\)|(https:\/\/[^\s<>()"'`*]{1,2000})/g;
const ITEM = /^(\s{0,12})(?:[-*+]|(\d{1,6})[.)])\s+(.*)$/;
const HEADING = /^#{1,6}\s+(.*)$/;
const FENCE = /^\s{0,3}```/;
const TABLE_RULE = /^\s*\|?[\s:|-]*-[\s:|-]*$/;

function safeLink(at: number, text: string, address: string): Inline {
  const url = URL.canParse(address) ? new URL(address) : null;
  if (url?.protocol !== "https:" || url.username || url.password) return { type: "text", at, text };
  return { type: "link", at, text, url: url.href, host: url.host };
}

export function parseInline(source: string): Inline[] {
  const out: Inline[] = [];
  let end = 0;
  const addText = (text: string, at: number) => {
    if (text) out.push({ type: "text", at, text });
  };
  for (const match of source.matchAll(INLINE)) {
    const [whole, code, bold, picture, label, address, bare] = match;
    const at = match.index;
    addText(source.slice(end, at), end);
    end = at + whole.length;
    if (code !== undefined) out.push({ type: "code", at, text: code });
    else if (bold !== undefined) out.push({ type: "bold", at, children: parseInline(bold) });
    else if (picture !== undefined) addText(picture, at);
    else if (label !== undefined) out.push(safeLink(at, label, address ?? ""));
    else if (bare !== undefined) {
      const trimmed = bare.replace(/[.,;:!?\]]{1,5}$/, "");
      out.push(safeLink(at, trimmed, trimmed));
      end = at + trimmed.length;
    }
  }
  addText(source.slice(end), end);
  return out;
}

const line = (text: string, at: number): Line => ({ at, children: parseInline(text) });

const tableCells = (row: string): Line[] =>
  row
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell, at) => line(cell.trim(), at));

const startsTable = (lines: readonly string[], i: number): boolean => {
  const next = lines[i + 1];
  return !!lines[i]?.includes("|") && !!next?.includes("|") && TABLE_RULE.test(next);
};

export function parseMarkdown(source: string): Block[] {
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  const at = () => lines[i] ?? "";
  while (i < lines.length) {
    const start = i;
    if (!at().trim()) {
      i++;
    } else if (FENCE.test(at())) {
      const code: string[] = [];
      // A block that has no end yet is still arriving.
      for (i++; i < lines.length && !FENCE.test(at()); i++) code.push(at());
      i++;
      blocks.push({ type: "code", at: start, text: code.join("\n") });
    } else if (startsTable(lines, i)) {
      const head = tableCells(at());
      const rows: { at: number; cells: Line[] }[] = [];
      for (i += 2; i < lines.length && at().includes("|"); i++) {
        rows.push({ at: i, cells: tableCells(at()) });
      }
      blocks.push({ type: "table", at: start, head, rows });
    } else if (ITEM.test(at())) {
      i = parseList(lines, i, blocks);
    } else if (HEADING.test(at())) {
      const text = HEADING.exec(at())?.[1] ?? "";
      blocks.push({ type: "heading", at: start, children: parseInline(text) });
      i++;
    } else {
      const text: string[] = [];
      do text.push(at().trim());
      while (++i < lines.length && at().trim() && !startsOther(lines, i));
      blocks.push({ type: "paragraph", at: start, children: parseInline(text.join("\n")) });
    }
  }
  return blocks;
}

function startsOther(lines: readonly string[], i: number): boolean {
  const text = lines[i] ?? "";
  return FENCE.test(text) || ITEM.test(text) || HEADING.test(text) || startsTable(lines, i);
}

function parseList(lines: readonly string[], from: number, blocks: Block[]): number {
  const first = ITEM.exec(lines[from] ?? "");
  const ordered = first?.[2] !== undefined;
  const items: (Line & { depth: number })[] = [];
  let i = from;
  for (; i < lines.length; i++) {
    const match = ITEM.exec(lines[i] ?? "");
    if (!match) break;
    const depth = Math.min(3, Math.floor((match[1]?.length ?? 0) / 2));
    if (depth === 0 && (match[2] !== undefined) !== ordered) break;
    items.push({ ...line(match[3] ?? "", i), depth });
  }
  blocks.push({ type: "list", at: from, ordered, start: Number(first?.[2] ?? 1), items });
  return i;
}
