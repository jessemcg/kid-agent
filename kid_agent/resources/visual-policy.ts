// Kid Agent's positive subset of the reviewed pi-openui language. Shared by the
// pre-tool gate and the offline viewer; never pass unvalidated source to the native tool.
import { compile, LANG_VERSION, SPECS, showType, type El } from './src/lang/library.ts';
import { parseProgram, type Expr } from './src/lang/parse.ts';
import { markdownImages } from './src/lang/md.ts';
import { renderTree } from './src/blocks/render.ts';
import { newState, type Target, type WState } from './src/blocks/types.ts';

export { LANG_VERSION };
const allowed = new Set('Stack Text Card Callout Table Metric BarChart LineChart AreaChart PieChart RadarChart Series Dag DagNode Graph GraphNode GraphEdge Tabs TabItem Faq FaqItem Tooltip'.split(' '));
const unsafe = /[\p{Cc}\p{Cs}\p{Cf}]/u;
export const printable = (s: string) => !unsafe.test(s);
const markup = /`|!\s*\[|\[[^\n]*\]\s*[:(\[]|(?:\b(?:https?|ftp|file):|\bwww\.|\bdata:[^\s]+[,;])|<\/?[a-z!][^>]*>/iu;
const markdownSyntax = /^(?: {4}|\s*(?:#{1,6}\s|>|[-*+]\s|\d+\.\s|~{3}|\|))|\*[^*\n]+\*|_[^_\n]+_|~~/m;
const numerals = /(?<![\p{L}\p{N}.,])[-+−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?|(?<![\p{L}\p{N}.,])[-+−]?\.\d+/gu;

export function localTarget(t: Target) {
  return t.kind === 'tab' || t.kind === 'faq' ||
    ((t.kind === 'tip' || t.kind === 'node') && !!(t.tip?.detail || t.tip?.full) && !t.tip?.code && !t.tip?.link);
}

export function layout(root: El, width: number, state: WState) {
  const {block, warnings} = renderTree(root, width, state, {settings: {tableMinCol: 10, scrollStep: 6}});
  if (warnings.length || !block.rows.length || block.rows.length > 180 || block.w > width || block.targets.length > 640)
    throw Error('The widget is too large or could not be drawn. Use a smaller layout.');
  return block;
}

export function validate(source: unknown, body: string): El {
  if (typeof source !== 'string' || !source.trim() || source.length > 16000 || !printable(source.replaceAll('\n', '').replaceAll('\r', '').replaceAll('\t', '')))
    throw Error('Use printable OpenUI source of at most 16,000 characters.');
  const prog = parseProgram(source);
  if (prog.errors.length) throw Error(prog.errors.slice(0, 2).join(' ').slice(0, 300));
  if (prog.order[0] !== 'root' || prog.statements.size > 32) throw Error('Put root first and use at most 32 definitions.');
  // Bound expanded work *before* compile, including arrays reused via references.
  // Also reject unsafe or unrecognized syntax in unreachable definitions.
  let expressions = 0, chars = 0, components = 0;
  function walk(x: Expr, depth: number) {
    if (++expressions > 1200 || depth > 26) throw Error('Use a smaller, less nested widget.');
    switch (x.k) {
      case 'call':
        if (!allowed.has(x.name)) throw Error('Only the local components in the reference are supported.');
        if (++components > 70) throw Error('Use fewer components.');
        x.args.forEach(a => walk(a, depth + 1));
        break;
      case 'arr':
        if (x.items.length > 16) throw Error('Use at most 16 entries in a list.');
        x.items.forEach(a => walk(a, depth + 1));
        break;
      case 'ref': {
        const target = prog.statements.get(x.name);
        if (!target) throw Error('Every reference must be defined.');
        walk(target.expr, depth + 1);
        break;
      }
      case 'str':
        chars += x.v.length;
        if (chars > 6500 || x.v.length > 480 || x.v.split('\n').length > 8) throw Error('Use short labels and explanations.');
        if (!printable(x.v.replaceAll('\n', '')) || markup.test(x.v)) throw Error('Use plain text, without links, pictures, code or controls.');
        break;
      case 'num':
        if (!Number.isFinite(x.v) || Math.abs(x.v) > 1e12) throw Error('Use finite, bounded numbers.');
        break;
      case 'action': case 'obj': throw Error('Actions and objects are not supported.');
    }
  }
  for (const {expr} of prog.statements.values()) {
    // Scan each definition for forbidden syntax, but charge the expansion once from root.
    if (expr === prog.statements.get('root')!.expr) continue;
    const limit = [expressions, chars, components];
    walk(expr, 0);
    [expressions, chars, components] = limit;
  }
  walk(prog.statements.get('root')!.expr, 0);
  const c = compile(source);
  if (!c.ok || !c.root) throw Error(c.errors.slice(0, 2).join(' ').slice(0, 300) || 'Invalid widget.');
  const known = new Set(Array.from(body.matchAll(numerals), m => Number(m[0].replaceAll(',', '').replace('−', '-'))));
  let tabGroups = 0;
  function check(el: El) {
    const p = el.props;
    if (el.type === 'FaqItem' || el.type === 'Tooltip') {
      const detail = (el.type === 'FaqItem' ? p.answer : p.detail) ?? '';
      if (markdownImages(detail).length || markdownSyntax.test(detail)) throw Error('Use plain sentences in reveals and tooltips.');
    }
    if (el.type === 'Tooltip' && ['code', 'language', 'link', 'linkLabel'].some(k => p[k] !== undefined))
      throw Error('Tooltips can only contain plain text.');
    if (el.type === 'Text' && p.variant === 'code') throw Error('Use plain Text variants.');
    if (el.type === 'Tabs' && (++tabGroups > 2 || p.items.length > 4) || el.type === 'Faq' && p.items.length > 5 ||
        el.type === 'Table' && (p.rows.length > 10 || p.columns.length > 5) ||
        ['Graph', 'Dag'].includes(el.type) && (p.nodes.length > 7 || p.edges.length > 10) ||
        p.height !== undefined && (p.height < 3 || p.height > 14)) throw Error('Keep the layout small.');
    if (el.type === 'Faq' && p.firstOpen) throw Error('Start the reveal closed (false).');
    if (el.type === 'Tabs' && (p.items.some((t: El) => !t.props.content.length || !t.props.label.trim()) ||
        new Set(p.items.map((t: El) => t.props.label)).size !== p.items.length)) throw Error('Use distinct, named tabs with content.');
    if (el.type === 'FaqItem' && (!p.question.trim() || !p.answer.trim())) throw Error('Give the reveal a label and an answer.');
    if (p.values && (p.values.length < 2 || p.values.some((v: number) => !known.has(v))))
      throw Error('Chart only comparable values explicitly written in the answer, or use a diagram or comparison.');
    const nested = (value: any) => {
      if (Array.isArray(value)) value.forEach(nested);
      else if (value && typeof value === 'object') check(value);
    };
    Object.values(p).forEach(nested);
  }
  check(c.root);
  for (const width of [20, 78]) {
    // Check hidden tab panels too, including when all their FAQ items are
    // opened. The tree allows at most two groups of four tabs.
    const pending: WState[] = [newState()];
    const seen = new Set<string>();
    while (pending.length) {
      const state = pending.pop()!;
      const key = JSON.stringify(Object.entries(state.tab).filter(([, i]) => i !== 0).sort());
      if (seen.has(key)) continue;
      seen.add(key);
      const block = layout(c.root, width, state);
      const tabs = new Map<string, number>();
      for (const t of block.targets) {
        if (t.kind === 'faq') state.faq[t.id] = true;
        if (t.kind !== 'tab') continue;
        const last = t.id.lastIndexOf(':');
        const group = t.id.slice(4, last);
        const index = Number(t.id.slice(last + 1));
        tabs.set(group, 1 + (tabs.get(group) ?? 0));
        if ((state.tab[group] ?? 0) !== index) pending.push({...newState(), tab: {...state.tab, [group]: index}});
      }
      if (seen.size === 1 && ![...tabs.values()].some(n => n > 1) && !block.targets.some(t => localTarget(t) && t.kind !== 'tab'))
        throw Error('Add a closed reveal, two comparison tabs, or a labelled detail the child can open.');
      if (Object.keys(state.faq).length) layout(c.root, width, state);
    }
  }
  return c.root;
}

export function reference() {
  const signatures = SPECS.filter(s => allowed.has(s.name)).map(s => {
    const params = s.name === 'Tooltip' ? s.params.slice(0, 3) : s.params;
    return `${s.name}(${params.map(p => `${p.name}${p.opt ? '?' : ''}: ${p.name === 'variant' && s.name === 'Text' ? 'title|heading|body|muted' : showType(p.t)}`).join(', ')})`;
  });
  return ['OpenUI Lang: root = Stack([...]) on line 1. One assignment per line; double-quoted strings, positional arguments, arrays. No links, Markdown, pictures, code or sending actions. Use only these components:',
    ...signatures, 'Dag edges are [fromId,toId] pairs; Graph edges are GraphEdge components. Tooltip target for a bar is its label; use hint AND detail. Examples (substitute only facts and numbers from the answer):',
    'root = Stack([BarChart(["Day 1","Day 2","Day 3"],[2,4,7],"Seedling height","cm",[Tooltip("Day 3","Tap for detail","The seedling was 7 cm tall on day 3.")])])',
    'root = Stack([Dag([DagNode("a","Cool air"),DagNode("b","Tiny droplets")],[["a","b"]],"TB","How fog forms"),Faq([FaqItem("Why droplets?","Water vapor condenses as the air cools.")],false)])',
    'root = Stack([Faq([FaqItem("Is a crescent Earth’s shadow?","No. We see only part of the Moon’s sunlit half.")],false)])'].join('\n');
}
