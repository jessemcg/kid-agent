// Model-free worker. No Pi dependencies, image service, files, or message/clipboard hooks.
import { layout, LANG_VERSION, localTarget, printable, validate } from './visual-policy.ts';
import { activate, panKey, readingOrder, reveal } from './src/blocks/interact.ts';
import { newState, type Block, type Target } from './src/blocks/types.ts';
import { createPalette } from './src/diagram/palette.ts';
import type { El } from './src/lang/library.ts';

const MAX = 256 * 1024;
const style = (token: string) => (s: string) => token + s;
const series = [...'01234567'].map(style);
const palette = createPalette({
  good: style('g'), bad: style('r'), warn: style('w'), accent: style('a'), info: style('a'),
  muted: style('m'), dim: style('m'), bold: style('B'), italic: style('I'), underline: style('U'), strike: style('S'),
  code: style(''), keyword: style(''), string: style(''), number: style(''), comment: style(''), fn: style(''),
  type: style(''), link: style(''), series, lit: style('B'), bubble: style('B'),
  pie: (a, b) => style(`${a ?? ''}${b === null ? '' : 'JKLMNOPQ'[b % 8]}`),
});
const state = newState();
let root: El | undefined, block: Block, width: number, serial = 0;
let targets = new Map<string, Target>();
const forbidden = () => { throw Error('Not a local action'); };
const env = {send: forbidden, copy: forbidden, note: forbidden};
const size = (w: unknown): number => {
  if (typeof w !== 'number' || !Number.isInteger(w) || w < 20 || w > 120) throw Error('Invalid width');
  return w;
};

function render(id: number) {
  block = layout(root!, width, state);
  targets = new Map();
  const hits = [];
  for (const t of readingOrder(block)) {
    const pan = t.kind === 'pan' && t.scroll?.part !== 'track';
    if (!pan && !localTarget(t)) continue;
    const {x, y, w, h} = t.rect;
    const left = Math.max(0, x), right = Math.min(block.w, x + w);
    if (left >= right || y < 0 || h < 1 || y + h > block.rows.length) continue;
    const label = t.label.trim();
    if (!label || label.length > 512 || !printable(label) || !printable(t.id) || t.id.length > 600) continue;
    const k = t.id.lastIndexOf(':');
    const active = t.kind === 'tab' ? (state.tab[t.id.slice(4, k)] ?? 0) === Number(t.id.slice(k + 1)) :
      t.kind === 'faq' ? !!state.faq[t.id] : state.tip === t.id;
    targets.set(t.id, t);
    hits.push({id: t.id, kind: pan ? 'pan' : t.kind === 'node' ? 'tip' : t.kind, label, active, x: left, y, w: right-left, h});
  }
  if (hits.length > 80) throw Error('Too many controls');
  const rows = block.rows.map(row => {
    const runs: [string, string][] = [];
    for (const c of row) {
      if (!c.ch) continue; // continuation of a wide cell
      if (!printable(c.ch)) throw Error('Non-printable cell');
      const token = palette(c.role)?.('') ?? '';
      if (!/^[agmwrBIUS0-7J-Q]{0,6}$/.test(token)) throw Error('Unknown style');
      if (runs.at(-1)?.[0] === token) runs.at(-1)![1] += c.ch;
      else runs.push([token, c.ch]);
    }
    return runs;
  });
  const line = JSON.stringify({v: 1, id, rows, hits, width}) + '\n';
  if (Buffer.byteLength(line) >= MAX) throw Error('Frame too large');
  process.stdout.write(line);
}

function handle(raw: Buffer) {
  const m = JSON.parse(new TextDecoder('utf-8', {fatal: true}).decode(raw));
  if (m.v !== 1 || m.id !== serial + 1) throw Error('Invalid frame order');
  if (!serial && m.kind === 'load' && m.lang === LANG_VERSION && typeof m.body === 'string' && m.body.length <= 32000) {
    width = size(m.width);
    root = validate(m.source, m.body);
  } else if (serial && m.kind === 'resize') {
    width = size(m.width);
  } else if (serial && m.kind === 'activate' && m.from === serial) {
    const t = targets.get(m.target);
    if (!t) throw Error('Unknown target');
    if (t.kind === 'pan' && (m.key === 'left' || m.key === 'right')) panKey(block, state, t.id, m.key);
    else if (m.key === null) {
      activate(t, state, env);
      reveal(t, state);
    } else throw Error('Unknown activation');
  } else throw Error('Invalid command');
  render(++serial);
}

let buffer = Buffer.alloc(0);
process.stdin.on('data', (chunk: Buffer) => {
  try {
    buffer = Buffer.concat([buffer, chunk]);
    for (let end; (end = buffer.indexOf(10)) >= 0;) {
      if (end >= MAX) throw Error('Request too large');
      handle(buffer.subarray(0, end));
      buffer = buffer.subarray(end + 1);
    }
    if (buffer.length >= MAX) throw Error('Request too large');
  } catch {
    process.exit(1);
  }
});
process.stdin.on('end', () => process.exit(buffer.length ? 1 : 0));
process.stdout.on('error', () => process.exit(1));
