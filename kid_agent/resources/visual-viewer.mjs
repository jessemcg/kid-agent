// src/lang/md.ts
var IMAGE_LINE = /^\s*!\[([^\]]*)\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:\s+"([^"]*)")?\s*\)\s*$/;
function imageLine(line) {
  const m = IMAGE_LINE.exec(line);
  if (!m) return null;
  const src = (m[2] ?? m[3] ?? "").trim();
  if (!src) return null;
  return { alt: m[1].trim(), src, ...m[4] ? { caption: m[4] } : {} };
}
var FENCE_OPEN = /^\s*```\s*([\w+-]*)\s*$/;
var FENCE_CLOSE = /^\s*```\s*$/;
function markdownImages(text2) {
  const out = [];
  const lines = String(text2 ?? "").replace(/\r/g, "").split("\n");
  for (let i = 0; i < lines.length; i++) {
    if (FENCE_OPEN.test(lines[i])) {
      i++;
      while (i < lines.length && !FENCE_CLOSE.test(lines[i])) i++;
      continue;
    }
    if (/^\s*>/.test(lines[i])) continue;
    const im = imageLine(lines[i]);
    if (im) out.push(im);
  }
  return out;
}

// src/lang/parse.ts
function tokenize(src, errors) {
  const out = [];
  let i = 0;
  let line = 1;
  while (i < src.length) {
    const c = src[i];
    if (c === "\n") {
      line++;
      i++;
      continue;
    }
    if (c === " " || c === "	" || c === "\r") {
      i++;
      continue;
    }
    if (c === "/" && src[i + 1] === "/") {
      while (i < src.length && src[i] !== "\n") i++;
      continue;
    }
    if (c === '"') {
      let j = i + 1;
      let s = "";
      let closed = false;
      while (j < src.length) {
        const d = src[j];
        if (d === "\\") {
          const e2 = src[j + 1];
          if (e2 === "n") s += "\n";
          else if (e2 === "t") s += "	";
          else if (e2 === "r") s += "\r";
          else if (e2 === "u" && /^[0-9a-fA-F]{4}$/.test(src.slice(j + 2, j + 6))) {
            s += String.fromCharCode(parseInt(src.slice(j + 2, j + 6), 16));
            j += 4;
          } else if (e2 !== void 0) s += e2;
          j += 2;
          continue;
        }
        if (d === '"') {
          closed = true;
          break;
        }
        if (d === "\n") line++;
        s += d;
        j++;
      }
      if (!closed) errors.push(`line ${line}: a string is not closed (missing a double quote)`);
      out.push({ t: "str", v: s, line });
      i = j + 1;
      continue;
    }
    if (/[0-9]/.test(c) || c === "-" && /[0-9.]/.test(src[i + 1] ?? "")) {
      const m = /^-?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?/.exec(src.slice(i));
      if (m) {
        out.push({ t: "num", v: m[0], line });
        i += m[0].length;
        continue;
      }
    }
    if (/[A-Za-z_$]/.test(c)) {
      let j = i + 1;
      while (j < src.length && /[A-Za-z0-9_$]/.test(src[j])) j++;
      out.push({ t: "id", v: src.slice(i, j), line });
      i = j;
      continue;
    }
    if (c === "@") {
      let j = i + 1;
      while (j < src.length && /[A-Za-z0-9_]/.test(src[j])) j++;
      out.push({ t: "at", v: src.slice(i + 1, j), line });
      i = j;
      continue;
    }
    if ("=()[]{},:".includes(c)) {
      out.push({ t: "p", v: c, line });
      i++;
      continue;
    }
    errors.push(`line ${line}: unexpected character "${c}"`);
    i++;
  }
  return out;
}
var MAX_NESTING = 48;
function parseProgram(src) {
  const errors = [];
  const toks = tokenize(String(src ?? ""), errors);
  const statements = /* @__PURE__ */ new Map();
  const order = [];
  let p2 = 0;
  const peek = () => toks[p2];
  const isP = (v) => toks[p2]?.t === "p" && toks[p2].v === v;
  class ParseError extends Error {
  }
  const fail = (line, msg) => {
    throw new ParseError(`line ${line}: ${msg}`);
  };
  let level = 0;
  const expr = () => {
    if (++level > MAX_NESTING) {
      level = 0;
      return fail(peek()?.line ?? 1, `brackets are nested more than ${MAX_NESTING} deep`);
    }
    try {
      return exprInner();
    } finally {
      if (level > 0) level--;
    }
  };
  const exprInner = () => {
    const t = peek();
    if (!t) return fail(toks[toks.length - 1]?.line ?? 1, "the statement ends too early");
    if (t.t === "str") {
      p2++;
      return { k: "str", v: t.v, line: t.line };
    }
    if (t.t === "num") {
      p2++;
      return { k: "num", v: Number(t.v), line: t.line };
    }
    if (t.t === "at") {
      p2++;
      if (!isP("(")) return fail(t.line, `@${t.v} needs arguments: @${t.v}(...)`);
      const args = argList(t.line);
      return { k: "action", name: t.v, args, line: t.line };
    }
    if (t.t === "p" && t.v === "[") {
      p2++;
      const items = [];
      while (!isP("]")) {
        if (!peek()) return fail(t.line, "an array is not closed (missing ])");
        items.push(expr());
        if (isP(",")) p2++;
        else if (!isP("]")) return fail(peek()?.line ?? t.line, `expected "," or "]" in an array`);
      }
      p2++;
      return { k: "arr", items, line: t.line };
    }
    if (t.t === "p" && t.v === "{") {
      p2++;
      const entries = [];
      while (!isP("}")) {
        const key = peek();
        if (!key) return fail(t.line, "an object is not closed (missing })");
        if (key.t !== "id" && key.t !== "str") return fail(key.line, "an object key must be a name or a string");
        p2++;
        if (!isP(":")) return fail(key.line, `an object key needs ":" after it`);
        p2++;
        entries.push([key.v, expr()]);
        if (isP(",")) p2++;
        else if (!isP("}")) return fail(peek()?.line ?? t.line, `expected "," or "}" in an object`);
      }
      p2++;
      return { k: "obj", entries, line: t.line };
    }
    if (t.t === "id") {
      p2++;
      if (t.v === "true" || t.v === "false") return { k: "bool", v: t.v === "true", line: t.line };
      if (t.v === "null") return { k: "null", line: t.line };
      if (isP("(")) {
        const args = argList(t.line);
        return { k: "call", name: t.v, args, line: t.line };
      }
      return { k: "ref", name: t.v, line: t.line };
    }
    return fail(t.line, `unexpected "${t.v}"`);
  };
  const argList = (line) => {
    p2++;
    const args = [];
    while (!isP(")")) {
      const t = peek();
      if (!t) return fail(line, "a call is not closed (missing a closing parenthesis)");
      if (t.t === "id" && toks[p2 + 1]?.t === "p" && toks[p2 + 1].v === ":") return fail(t.line, `named argument "${t.v}:" is not supported. Arguments are positional: write the value in order, use null to skip an optional one`);
      args.push(expr());
      if (isP(",")) p2++;
      else if (!isP(")")) return fail(peek()?.line ?? line, `expected "," or ")" in a call`);
    }
    p2++;
    return args;
  };
  while (p2 < toks.length) {
    const start = toks[p2];
    try {
      if (start.t !== "id" || !(toks[p2 + 1]?.t === "p" && toks[p2 + 1].v === "=")) return fail(start.line, `expected a statement like  name = Component(...)  but found "${start.v}"`);
      const name = start.v;
      p2 += 2;
      const e2 = expr();
      if (statements.has(name)) errors.push(`line ${start.line}: "${name}" is defined twice (the later definition wins)`);
      else order.push(name);
      statements.set(name, { expr: e2, line: start.line });
    } catch (e2) {
      if (!(e2 instanceof ParseError)) throw e2;
      errors.push(e2.message);
      p2++;
      while (p2 < toks.length && !(toks[p2].t === "id" && toks[p2 + 1]?.t === "p" && toks[p2 + 1].v === "=")) p2++;
    }
  }
  return { statements, order, errors };
}

// src/lang/library.ts
var LIMITS = {
  /** characters of OpenUI Lang in one widget */
  source: 1e5,
  /** errors reported at once */
  errors: 25,
  /** components nested inside each other */
  depth: 16,
  /** components in one widget */
  elements: 1500,
  /** characters in one string, unless the argument says otherwise */
  string: 2e3,
  /** characters in one table cell */
  cell: 300,
  text: 8e3,
  markdown: 3e4,
  code: 3e4,
  codeLines: 400,
  answer: 4e3,
  /** an Image src: a path, or a small data: URI. Larger pictures belong in a file */
  src: 1e5,
  children: 40,
  tabs: 12,
  tableRows: 100,
  tableCols: 16,
  bars: 40,
  points: 200,
  series: 8,
  axes: 16,
  dagNodes: 60,
  dagEdges: 150,
  /** a Graph: every edge is a route, and a loop gets a lane of its own, so it is kept small enough to read */
  graphNodes: 16,
  graphEdges: 32,
  /** characters in a Graph node's label and in an edge's label */
  graphLabel: 28,
  graphEdgeLabel: 32,
  /** edges from one node to another (a>b and b>a count apart; a node's loops count together) */
  graphPair: 6,
  entities: 20,
  fields: 30,
  relations: 40,
  zones: 8,
  zoneNodes: 12,
  /** nodes and links in one InfraMap: every link is a route search, and the cost climbs steeply past about 30 nodes */
  infraNodes: 30,
  infraLinks: 45,
  /** links on a GeoMap */
  links: 60,
  geoPoints: 100,
  faq: 30,
  steps: 100,
  /** pictures in one widget: Image components and `![alt](path)` lines together. Each can be megabytes */
  images: 12,
  /** Choice questions in one widget: they share one Send answers bar and one message */
  choices: 12,
  /** options of one Choice (the lower bound is 2) */
  choiceOptions: 6,
  /** characters in a Choice question and in one of its options (the message carries them as written) */
  question: 200,
  option: 120,
  /** characters of the user's own Other answer */
  other: 500
};
var S = "string";
var strs = { arr: S };
var kids = { arr: "child", max: LIMITS.children };
var tips = { arr: { comp: ["Tooltip"] } };
var p = (name, t, opt = false, max) => ({ name, t, opt, ...max ? { max } : {} });
var e = (...v) => ({ enum: v });
var SPECS = [
  { name: "Stack", params: [p("children", kids), p("direction", e("row", "column"), true), p("gap", e("none", "xs", "s", "m", "l", "xl"), true), p("wrap", "boolean", true)], desc: 'Layout container. direction "column" (default) or "row". gap none|xs|s|m|l|xl (default m). wrap lets a row wrap.' },
  { name: "Text", params: [p("text", S, false, LIMITS.text), p("variant", e("title", "heading", "body", "muted", "code"), true)], desc: "A line or paragraph of text (default body)." },
  { name: "Card", params: [p("children", kids), p("title", S, true)], desc: "Bordered panel with an optional title." },
  { name: "Metric", params: [p("label", S), p("value", S), p("delta", S, true), p("tone", e("good", "warn", "bad", "neutral"), true), p("tooltips", tips, true)], desc: "KPI tile. value and delta are strings. tone colours the delta." },
  { name: "Table", params: [p("columns", { arr: S, max: LIMITS.tableCols }), p("rows", { arr: { arr: "cell", max: LIMITS.tableCols }, max: LIMITS.tableRows }), p("tooltips", tips, true), p("pin", { arr: S, max: LIMITS.tableCols }, true)], desc: "Data table. rows is an array of rows, each the same length as columns (strings or numbers). pin (4th argument, a list of header names) keeps those columns in place while a table wider than the reader's screen scrolls sideways. Nothing is pinned unless you list it: leave pin out when the rows are readable without a fixed column. Pin only the one or two narrow columns that identify each row (a name, an id). Pinned columns take at most half the width, and one that would not fit is not pinned: the table then just scrolls whole." },
  { name: "BarChart", params: [p("labels", { arr: S, max: LIMITS.bars }), p("values", { arr: "number", max: LIMITS.bars }), p("title", S, true), p("unit", S, true), p("tooltips", tips, true)], desc: "Bar chart of one series. labels and values are parallel arrays. unit is a suffix such as %." },
  { name: "Callout", params: [p("text", S), p("tone", e("info", "success", "warn", "error"), true)], desc: "Highlighted note." },
  { name: "Button", params: [p("label", S), p("action", "action", true)], desc: "Clickable button. Without an action it sends its label to the assistant." },
  { name: "TabItem", helper: true, params: [p("label", S), p("content", kids)], desc: "One tab. Only valid inside Tabs." },
  { name: "Tabs", params: [p("items", { arr: { comp: ["TabItem"] }, min: 1, max: LIMITS.tabs })], desc: "Tabbed container." },
  { name: "Markdown", params: [p("text", S, false, LIMITS.markdown)], desc: 'Rich text from markdown: headings, **bold**, *italic*, `code`, lists, > quotes, tables, fenced code, ---. A line that is only ![alt](path "caption") draws a picture (a local file or data: URI, as for Image).' },
  { name: "CodeBlock", params: [p("code", S, false, LIMITS.code), p("language", S, true), p("title", S, true)], desc: "Syntax highlighted code. language: python|js|ts|bash|sql|yaml|json|go|rust (others unhighlighted). Click copies it." },
  { name: "Image", params: [p("src", S, false, LIMITS.src), p("alt", S, true), p("caption", S, true), p("tooltips", tips, true)], desc: "An image. A terminal grid cannot hold bitmaps, so it is drawn as a labelled frame with the file name and size." },
  { name: "DagNode", helper: true, params: [p("id", S), p("label", S), p("status", e("done", "running", "failed", "pending", "skipped"), true)], desc: "One DAG node." },
  { name: "Dag", params: [p("nodes", { arr: { comp: ["DagNode"] }, min: 1, max: LIMITS.dagNodes }), p("edges", { arr: { arr: S }, max: LIMITS.dagEdges }), p("direction", e("LR", "TB"), true), p("title", S, true), p("tooltips", tips, true)], desc: "Directed graph with automatic layered layout. edges are [fromId, toId] pairs. direction omitted = automatic. Acyclic only: an edge that closes a loop is drawn dashed and has no label; for loops use Graph." },
  { name: "GraphNode", helper: true, params: [p("id", S), p("label", S, false, LIMITS.graphLabel), p("kind", e("state", "start", "end"), true), p("status", e("done", "running", "failed", "pending", "skipped"), true)], desc: 'One Graph node. kind "state" (default) is a box. "start" is a filled dot where the flow begins and "end" a ring where it finishes: give each its OWN node (GraphNode("begin", "", "start") with GraphEdge("begin", "first")), never the state you return to. An edge may leave a start and enter an end, never the reverse. status marks the current state or the progress.' },
  { name: "GraphEdge", helper: true, params: [p("from", S), p("to", S), p("label", S, true, LIMITS.graphEdgeLabel), p("style", e("solid", "dashed"), true)], desc: "An arrow between two GraphNode ids, with the event or condition as its label. from == to is a loop on the node." },
  { name: "Graph", params: [p("nodes", { arr: { comp: ["GraphNode"] }, min: 1, max: LIMITS.graphNodes }), p("edges", { arr: { comp: ["GraphEdge"] }, max: LIMITS.graphEdges }), p("direction", e("LR", "TB"), true), p("title", S, true), p("tooltips", tips, true)], desc: "Directed graph that may have loops, for state machines and for a review or retry loop (an implementer and a reviewer, up to 3 times). Every edge can have a label; an edge that goes back is an arc outside the graph. edges are GraphEdge components, not [from, to] pairs. direction omitted = automatic. For a pipeline with no loops use Dag." },
  { name: "Entity", helper: true, params: [p("name", S), p("fields", { arr: S, max: LIMITS.fields })], desc: 'ERD table. fields are strings like "id uuid PK", "user_id uuid FK", "email text UNIQUE".' },
  { name: "Relation", helper: true, params: [p("from", S), p("to", S), p("kind", e("1:1", "1:N", "N:1", "N:M"), true), p("label", S, true)], desc: "ERD relation between two entity names. 1:N (default): the first entity is the one side." },
  { name: "Erd", params: [p("entities", { arr: { comp: ["Entity"] }, min: 1, max: LIMITS.entities }), p("relations", { arr: { comp: ["Relation"] }, max: LIMITS.relations }), p("title", S, true), p("tooltips", tips, true)], desc: "Entity-relationship diagram with crow's-foot relations." },
  { name: "GeoPoint", helper: true, params: [p("label", S), p("lat", "number"), p("lon", "number"), p("tone", e("good", "warn", "bad", "info", "neutral"), true)], desc: "Map pin in decimal degrees." },
  { name: "GeoMap", params: [p("points", { arr: { comp: ["GeoPoint"] }, min: 1, max: LIMITS.geoPoints }), p("links", { arr: { arr: S }, max: LIMITS.links }, true), p("title", S, true), p("tooltips", tips, true)], desc: "Offline world map (coarse coastlines) zoomed to fit the pins. links are [labelA, labelB] pairs drawn dashed." },
  { name: "FaqItem", helper: true, params: [p("question", S), p("answer", S, false, LIMITS.answer)], desc: "One Q&A entry (answer is markdown). Only valid inside Faq." },
  { name: "Faq", params: [p("items", { arr: { comp: ["FaqItem"] }, min: 1, max: LIMITS.faq }), p("firstOpen", "boolean", true)], desc: "Collapsible Q&A list." },
  { name: "Choice", params: [p("question", S, false, LIMITS.question), p("options", { arr: S, min: 2, max: LIMITS.choiceOptions }), p("hint", S, true), p("multiple", "boolean", true), p("other", "boolean", true)], desc: "A question for the USER. Answers are staged and sent together as ONE message when the user presses Send answers. multiple (4th argument) true allows several options. other (5th argument, default true) adds an Other... row where the user types their own answer; false hides it." },
  { name: "Series", helper: true, params: [p("category", S), p("values", { arr: "number", max: LIMITS.points })], desc: "One data series: name and numbers parallel to the chart labels." },
  { name: "LineChart", params: [p("labels", { arr: S, max: LIMITS.points }), p("series", { arr: { comp: ["Series"] }, min: 1, max: LIMITS.series }), p("variant", e("linear", "natural", "step"), true), p("xLabel", S, true), p("yLabel", S, true), p("height", "number", true), p("tooltips", tips, true)], desc: "Line chart over categories, several series. variant natural (smooth, default), linear or step." },
  { name: "AreaChart", params: [p("labels", { arr: S, max: LIMITS.points }), p("series", { arr: { comp: ["Series"] }, min: 1, max: LIMITS.series }), p("variant", e("linear", "natural", "step"), true), p("xLabel", S, true), p("yLabel", S, true), p("height", "number", true), p("tooltips", tips, true)], desc: "Filled STACKED area chart: series stack into a growing total." },
  { name: "PieChart", params: [p("labels", strs), p("values", { arr: "number" }), p("variant", e("pie", "donut"), true), p("appearance", e("circular", "semiCircular"), true), p("tooltips", tips, true)], desc: "Parts of a whole, at most 8 slices. Values are raw numbers, not percentages." },
  { name: "RadarChart", params: [p("labels", { arr: S, min: 3, max: LIMITS.axes }), p("series", { arr: { comp: ["Series"] }, min: 1, max: LIMITS.series }), p("tooltips", tips, true)], desc: "Radar chart: one axis per label, each series parallel to labels." },
  { name: "InfraNode", helper: true, params: [p("id", S), p("label", S), p("kind", e("client", "gateway", "service", "gpu", "database", "storage", "queue", "cloud"), true), p("status", e("up", "degraded", "down", "unknown"), true), p("detail", S, true)], desc: "One box inside an InfraZone. id is unique across the map." },
  { name: "InfraZone", helper: true, params: [p("name", S), p("nodes", { arr: { comp: ["InfraNode"] }, min: 1, max: LIMITS.zoneNodes }), p("tone", e("neutral", "info", "good", "warn", "bad"), true)], desc: "A labelled box that groups nodes." },
  { name: "InfraLink", helper: true, params: [p("from", S), p("to", S), p("label", S, true), p("style", e("solid", "dashed"), true)], desc: "An arrow between two InfraNode ids." },
  { name: "InfraMap", params: [p("zones", { arr: { comp: ["InfraZone"] }, min: 1, max: LIMITS.zones }), p("links", { arr: { comp: ["InfraLink"] }, max: LIMITS.infraLinks }), p("title", S, true), p("direction", e("LR", "TB"), true), p("tooltips", tips, true)], desc: "Infrastructure map: zones are columns (LR, default) or rows (TB)." },
  { name: "SeqParticipant", helper: true, params: [p("id", S), p("label", S), p("kind", e("actor", "service", "database", "queue", "external"), true)], desc: "One column of a SequenceDiagram." },
  { name: "SeqMessage", helper: true, params: [p("from", S), p("to", S), p("label", S), p("style", e("sync", "async", "return"), true), p("id", S, true)], desc: "An arrow between participant ids. from == to is a self-call." },
  { name: "SeqNote", helper: true, params: [p("over", S), p("text", S), p("to", S, true)], desc: "A note over a participant, or spanning to another." },
  { name: "SeqGroup", helper: true, params: [p("kind", e("alt", "opt", "loop", "par")), p("label", S), p("steps", { arr: { comp: ["SeqMessage", "SeqNote", "SeqGroup"] }, max: LIMITS.steps }), p("elseSteps", { arr: { comp: ["SeqMessage", "SeqNote", "SeqGroup"] }, max: LIMITS.steps }, true), p("elseLabel", S, true)], desc: "A frame around steps. elseSteps adds a dashed divider and a second branch." },
  { name: "SequenceDiagram", params: [p("participants", { arr: { comp: ["SeqParticipant"] }, min: 1, max: 10 }), p("steps", { arr: { comp: ["SeqMessage", "SeqNote", "SeqGroup"] }, max: LIMITS.steps }), p("title", S, true), p("numbered", "boolean", true), p("tooltips", tips, true)], desc: "Calls between participants: columns left to right, steps top to bottom." },
  { name: "Tooltip", helper: true, params: [p("target", S), p("hint", S, true), p("detail", S, true), p("code", S, true), p("language", S, true), p("tone", e("info", "good", "warn", "bad"), true), p("link", S, true), p("linkLabel", S, true)], desc: "Hover hint with an optional click-to-open panel for one element of the host component." }
];
var LIB = new Map(SPECS.map((s) => [s.name, s]));
var TOP_LEVEL = SPECS.filter((s) => !s.helper).map((s) => s.name);
var TARGET_HELP = {
  Dag: "Use a DagNode id.",
  Graph: "Use a GraphNode id, or <fromId>><toId> for an edge (one edge between the pair).",
  Erd: "Use an Entity name or entity.column.",
  InfraMap: "Use an InfraNode id, zone:<zone name>, or <fromId>><toId> for a link.",
  SequenceDiagram: "Use a SeqParticipant id or a SeqMessage id (a message needs an id to carry a tooltip).",
  Table: "Use row:N (1-based), col:<header> or cell:N.<header>.",
  Metric: "Use the metric's own label.",
  BarChart: "Use a bar label.",
  GeoMap: "Use a GeoPoint label, or A>B for a link.",
  Image: "Use the word image.",
  LineChart: "Use an x label (a category) or series:<name>.",
  AreaChart: "Use an x label (a category) or series:<name>.",
  PieChart: "Use a slice label.",
  RadarChart: "Use an axis label or series:<name>."
};
function graphEdgeKeys(edges) {
  const count = /* @__PURE__ */ new Map();
  return edges.map((e2) => {
    const base = `${e2.from}>${e2.to}`;
    const n = (count.get(base) ?? 0) + 1;
    count.set(base, n);
    return n === 1 ? base : `${base}#${n}`;
  });
}
function tipTargets(el) {
  const pr = el.props;
  const names = (xs, key) => (xs ?? []).map((x) => String(x.props?.[key] ?? "")).filter(Boolean);
  switch (el.type) {
    case "Dag":
      return names(pr.nodes, "id");
    case "Graph":
      return [...names(pr.nodes, "id"), ...(pr.edges ?? []).map((x) => `${x.props.from}>${x.props.to}`)];
    case "Erd":
      return (pr.entities ?? []).flatMap((e2) => [String(e2.props.name), ...(e2.props.fields ?? []).map((f) => `${e2.props.name}.${String(f).trim().split(/\s+/)[0]}`)]);
    case "InfraMap":
      return [...(pr.zones ?? []).flatMap((z) => [`zone:${z.props.name}`, ...names(z.props.nodes, "id")]), ...(pr.links ?? []).map((l) => `${l.props.from}>${l.props.to}`)];
    case "SequenceDiagram": {
      const ids = names(pr.participants, "id");
      const walk = (steps) => {
        for (const s of steps ?? []) {
          if (s.type === "SeqMessage" && s.props.id) ids.push(String(s.props.id));
          else if (s.type === "SeqGroup") {
            walk(s.props.steps);
            walk(s.props.elseSteps);
          }
        }
      };
      walk(pr.steps);
      return ids;
    }
    case "Table": {
      const cols = (pr.columns ?? []).map(String);
      const rows = pr.rows ?? [];
      return [...rows.map((_, i) => `row:${i + 1}`), ...cols.map((c) => `col:${c}`), ...rows.flatMap((_, i) => cols.map((c) => `cell:${i + 1}.${c}`))];
    }
    case "Metric":
      return [String(pr.label ?? "")];
    case "BarChart":
    case "PieChart":
      return (pr.labels ?? []).map(String);
    case "GeoMap":
      return [...names(pr.points, "label"), ...(pr.links ?? []).map((l) => `${l[0]}>${l[1]}`)];
    case "Image":
      return ["image"];
    case "LineChart":
    case "AreaChart":
    case "RadarChart":
      return [...(pr.labels ?? []).map(String), ...names(pr.series, "category").map((c) => `series:${c}`)];
  }
  return [];
}
function expectedComponents(t) {
  if (typeof t === "string" || "enum" in t) return [];
  return "arr" in t ? expectedComponents(t.arr) : t.comp;
}
var LANG_VERSION = 1;
var ALIASES = {};
var MIGRATIONS = [];
function renameCalls(source, aliases) {
  const names = Object.keys(aliases);
  if (!names.length) return source;
  let out = "";
  let i = 0;
  while (i < source.length) {
    const ch = source[i];
    if (ch === '"') {
      let j = i + 1;
      while (j < source.length && source[j] !== '"') j += source[j] === "\\" ? 2 : 1;
      out += source.slice(i, j + 1);
      i = j + 1;
      continue;
    }
    const m = /^[A-Za-z_][A-Za-z0-9_]*/.exec(source.slice(i, i + 80));
    if (m) {
      const word2 = m[0];
      const after = source.slice(i + word2.length).match(/^\s*\(/);
      out += after && Object.prototype.hasOwnProperty.call(aliases, word2) ? aliases[word2] : word2;
      i += word2.length;
      continue;
    }
    out += ch;
    i++;
  }
  return out;
}
function upgrade(source, opts) {
  const from = opts.from ?? 1;
  let text2 = source;
  for (const m of [...opts.migrations ?? MIGRATIONS].sort((a, b2) => a.from - b2.from)) if (m.from >= from) text2 = m.run(text2);
  return renameCalls(text2, opts.aliases ?? ALIASES);
}
function compile(source, opts = {}) {
  try {
    const restoring = opts.mode === "restore";
    let text2 = String(source ?? "");
    if (text2.length > LIMITS.source) return { ok: false, errors: [`the source is ${Math.round(text2.length / 1e3)} KB; the limit is ${LIMITS.source / 1e3} KB. Show less data, or split it into several widgets`], warnings: [], notes: [] };
    if (restoring) text2 = upgrade(text2, opts);
    const c = compileProgram(text2, restoring);
    if (c.errors.length > LIMITS.errors) {
      const more = c.errors.length - LIMITS.errors;
      const kept = c.errors.slice(0, LIMITS.errors);
      const errorComponents = c.errorComponents?.filter((name) => kept.some((message) => new RegExp(`\\b${name}\\b`).test(message)));
      return { ...c, errors: [...kept, `... and ${more} more error${more === 1 ? "" : "s"}; fix these first`], errorComponents, root: void 0, ok: false };
    }
    return c;
  } catch (e2) {
    return { ok: false, errors: [`the widget could not be read: ${e2.message}. Make it smaller and less nested`], warnings: [], notes: [] };
  }
}
function compileProgram(source, restore = false) {
  const prog = parseProgram(source);
  const errors = [...prog.errors];
  const warnings = [];
  const errorComponents = /* @__PURE__ */ new Set();
  const error = (message, ...components) => {
    errors.push(message);
    for (const name of components) if (LIB.has(name)) errorComponents.add(name);
  };
  const notes = [];
  if (!prog.statements.has("root")) {
    errors.push("define the entry point: root = Stack([...]) (put it on the first line)");
    return { ok: false, errors, warnings, notes };
  }
  if (prog.order[0] !== "root") warnings.push("root is not the first statement; put it first so the shell appears immediately");
  const nameOf = /* @__PURE__ */ new Map();
  for (const [stmtName, st] of prog.statements) if (st.expr.k === "call") nameOf.set(st.expr, stmtName);
  const used = /* @__PURE__ */ new Set(["root"]);
  const visiting = [];
  const where = (line) => `line ${line}: `;
  const deref = (x) => {
    let cur2 = x;
    const chain = [];
    while (cur2.k === "ref") {
      const st = prog.statements.get(cur2.name);
      if (!st) {
        errors.push(`${where(cur2.line)}"${cur2.name}" is used but never defined`);
        return null;
      }
      if (chain.includes(cur2.name) || visiting.includes(cur2.name)) {
        errors.push(`${where(cur2.line)}"${cur2.name}" refers to itself (a cycle)`);
        return null;
      }
      chain.push(cur2.name);
      used.add(cur2.name);
      cur2 = st.expr;
    }
    return cur2;
  };
  const withVisit = (x, f) => {
    if (x.k === "ref") visiting.push(x.name);
    try {
      return f();
    } finally {
      if (x.k === "ref") visiting.pop();
    }
  };
  const label = (x) => x.k === "call" ? x.name : x.k === "str" ? "a string" : x.k === "num" ? "a number" : x.k === "bool" ? "a boolean" : x.k === "arr" ? "an array" : x.k === "obj" ? "an object" : x.k === "null" ? "null" : x.k === "action" ? `@${x.name}` : "a reference";
  const plain = (x) => {
    const d = deref(x);
    if (!d) return null;
    switch (d.k) {
      case "str":
      case "num":
      case "bool":
        return d.v;
      case "null":
        return null;
      case "arr":
        return d.items.map(plain);
      case "obj":
        return Object.fromEntries(d.entries.map(([k, v]) => [k, plain(v)]));
      default:
        return null;
    }
  };
  const fitString = (v, max, ctx, line, owner) => {
    if (v.length <= max) return v;
    if (restore) {
      notes.push(`${where(line)}${ctx} is ${v.length} characters; the limit is ${max}, so it was cut to ${max}`);
      return v.slice(0, max);
    }
    error(`${where(line)}${ctx} is ${v.length} characters; the limit is ${max}. Shorten it`, owner);
    return v;
  };
  const nameHint = (d) => {
    const first = d.args[0] ? deref(d.args[0]) : null;
    const key = LIB.get(d.name)?.params[0]?.name;
    if (!first || first.k !== "str" || !["id", "name", "label"].includes(key ?? "")) return "";
    return `. Name a ${d.name} by its ${key} string, "${first.v}" (the first argument of ${d.name}), not by the component or its variable name`;
  };
  const resolve = (x, t, ctx, owner, maxChars = LIMITS.string) => {
    const fail = (message) => error(message, owner, ...expectedComponents(t));
    const d0 = x;
    const d = deref(x);
    if (!d) return void 0;
    return withVisit(d0, () => {
      const bad = (want, hint = "") => {
        fail(`${where(d.line)}${ctx} expects ${want} but got ${label(d)}${hint}`);
        return void 0;
      };
      if (typeof t === "string") {
        switch (t) {
          case "string":
            if (d.k !== "str") return bad("a string", d.k === "call" ? nameHint(d) : "");
            return fitString(d.v, maxChars, ctx, d.line, owner);
          case "number":
            return d.k === "num" ? d.v : bad("a number");
          case "boolean":
            return d.k === "bool" ? d.v : bad("true or false");
          case "cell":
            if (d.k !== "str" && d.k !== "num") return bad("a string or a number");
            return d.k === "str" ? fitString(d.v, LIMITS.cell, ctx, d.line, owner) : d.v;
          case "any":
            return plain(d);
          case "action": {
            const steps = [];
            const add = (a) => {
              const da = deref(a);
              if (!da) return;
              if (da.k === "action") {
                if (da.name === "ToAssistant") {
                  const msg = da.args[0] ? plain(da.args[0]) : void 0;
                  if (typeof msg !== "string" || !msg) fail(`${where(da.line)}@ToAssistant needs a message string`);
                  else {
                    if (msg.length > 500) fail(`${where(da.line)}@ToAssistant messages are limited to 500 characters (this one has ${msg.length})`);
                    steps.push({ name: "ToAssistant", args: [msg, da.args[1] ? plain(da.args[1]) : void 0] });
                  }
                } else if (da.name === "OpenUrl") {
                  const url = da.args[0] ? plain(da.args[0]) : void 0;
                  if (typeof url !== "string") fail(`${where(da.line)}@OpenUrl needs a url string`);
                  else steps.push({ name: "OpenUrl", args: [url] });
                } else fail(`${where(da.line)}unknown action step @${da.name} (use @ToAssistant or @OpenUrl)`);
              } else if (da.k === "call" && da.name === "Action") {
                const inner = da.args[0] ? deref(da.args[0]) : null;
                if (!inner || inner.k !== "arr") fail(`${where(da.line)}Action needs an array of steps: Action([@ToAssistant("...")])`);
                else inner.items.forEach(add);
              } else fail(`${where(da.line)}an action must be @ToAssistant("..."), @OpenUrl("...") or Action([...])`);
            };
            add(d);
            return { steps };
          }
          case "child": {
            if (d.k !== "call") return bad("a component, such as Text(...) or Card(...)");
            const spec = LIB.get(d.name);
            if (spec?.helper) {
              error(`${where(d.line)}${d.name} is not a standalone component: it only belongs inside its parent (${helperParent(d.name)}). Put the layout component there instead`, owner, d.name);
              return void 0;
            }
            return build4(d);
          }
        }
      }
      if ("enum" in t) {
        if (d.k !== "str") return bad(`one of ${t.enum.map((v) => JSON.stringify(v)).join(", ")}`);
        if (!t.enum.includes(d.v)) {
          fail(`${where(d.line)}${ctx} must be one of ${t.enum.map((v) => JSON.stringify(v)).join(", ")}, not ${JSON.stringify(d.v)}`);
          return void 0;
        }
        return d.v;
      }
      if ("arr" in t) {
        if (d.k !== "arr") return bad("an array [...]");
        const out = d.items.map((it, i) => resolve(it, t.arr, `${ctx}[${i + 1}]`, owner)).filter((v) => v !== void 0);
        if (t.min !== void 0 && d.items.length < t.min) fail(`${where(d.line)}${ctx} needs at least ${t.min} item(s)`);
        if (t.max !== void 0 && d.items.length > t.max) {
          if (restore) {
            notes.push(`${where(d.line)}${ctx} allows at most ${t.max} item(s), got ${d.items.length}; the extra ones were dropped`);
            return out.slice(0, t.max);
          }
          fail(`${where(d.line)}${ctx} allows at most ${t.max} item(s), got ${d.items.length}`);
        }
        return out;
      }
      if (d.k !== "call") return bad(t.comp.join(" or "));
      if (!t.comp.includes(d.name)) {
        fail(`${where(d.line)}${ctx} expects ${t.comp.join(" or ")} but got ${d.name}`);
        return void 0;
      }
      return build4(d);
    });
  };
  const helperParent = (name) => {
    const parents = SPECS.filter((s) => s.params.some((q2) => JSON.stringify(q2.t).includes(`"${name}"`))).map((s) => s.name);
    return parents.join(" or ") || "its parent";
  };
  let depth = 0;
  let built = 0;
  let pictures = 0;
  let choices = 0;
  const build4 = (call) => {
    const spec = LIB.get(call.name);
    if (!spec) {
      errors.push(`${where(call.line)}unknown component "${call.name}". Components: ${TOP_LEVEL.join(", ")}`);
      return void 0;
    }
    if (depth >= LIMITS.depth) {
      error(`${where(call.line)}${spec.name} is nested more than ${LIMITS.depth} components deep. Flatten the layout`, spec.name);
      return void 0;
    }
    if (++built === LIMITS.elements + 1) errors.push(`${where(call.line)}the widget has more than ${LIMITS.elements} components. Show less, or split it into several widgets`);
    if (built > LIMITS.elements) return void 0;
    depth++;
    try {
      return buildInner(call, spec);
    } finally {
      depth--;
    }
  };
  const buildInner = (call, spec) => {
    if (call.args.length > spec.params.length) {
      if (restore) notes.push(`${where(call.line)}${spec.name} takes at most ${spec.params.length} argument(s), got ${call.args.length}; the extra ones were ignored`);
      else error(`${where(call.line)}${spec.name} takes at most ${spec.params.length} argument(s), got ${call.args.length}`, spec.name);
    }
    const props = {};
    spec.params.forEach((param, i) => {
      const arg = call.args[i];
      const d = arg ? deref(arg) : null;
      if (!arg || d && d.k === "null") {
        if (!param.opt) error(`${where(call.line)}${spec.name} is missing the required argument "${param.name}" (position ${i + 1})`, spec.name, ...expectedComponents(param.t));
        return;
      }
      if (spec.name === "Choice" && param.name === "hint" && d && d.k === "bool") {
        error(`${where(d.line)}Choice argument "hint" expects a string but got ${d.v}. hint is the third argument: write null for a skipped optional argument, e.g. Choice("Which checks?", ["Disk", "Memory"], null, true)`, spec.name);
        return;
      }
      if (spec.name === "Choice" && (param.name === "multiple" || param.name === "other") && d && d.k !== "bool") {
        error(`${where(d.line)}Choice argument "${param.name}" expects true or false but got ${label(d)}. It is the ${i + 1}th argument: write null for each skipped optional argument, e.g. Choice("Which checks?", ["Disk", "Memory"], null, true)`.replace("1th", "1st").replace("2th", "2nd").replace("3th", "3rd"), spec.name);
        return;
      }
      if (spec.name === "Graph" && param.name === "edges" && d && d.k === "arr" && d.items.some((it) => deref(it)?.k === "arr")) {
        error(`${where(d.line)}Graph argument "edges" holds [from, to] pairs, which is Dag's form. Graph edges are GraphEdge(from, to, label?, style?) components: write GraphEdge("a", "b") for each arrow, and give a loop a label, e.g. GraphEdge("review", "implement", "changes requested")`, "Graph", "GraphEdge");
        return;
      }
      if (spec.name === "Dag" && param.name === "edges" && d && d.k === "arr" && d.items.some((it) => {
        const x = deref(it);
        return x?.k === "call" && x.name === "GraphEdge";
      })) {
        error(`${where(d.line)}Dag argument "edges" holds GraphEdge components, which belong to Graph. Dag edges are ["fromId", "toId"] pairs with no label; for a loop or a labelled arrow use Graph(nodes, edges) with GraphNode and GraphEdge`, "Dag", "Graph");
        return;
      }
      const before = errors.length;
      props[param.name] = resolve(arg, param.t, `${spec.name} argument "${param.name}"`, spec.name, param.max);
      if (errors.length > before && ["edges", "links"].includes(param.name) && Array.isArray(props[param.name])) props[param.name] = props[param.name].filter((x) => !Array.isArray(x) || x.length === 2);
    });
    const el = { type: spec.name, props, line: call.line, ...nameOf.has(call) ? { name: nameOf.get(call) } : {} };
    crossCheck(el);
    return el;
  };
  const checkTips = (el) => {
    const tipsList = el.props.tooltips ?? [];
    if (!tipsList.length) return;
    const valid = tipTargets(el);
    const err = (line, m) => error(`${where(line)}${el.type}: ${m}`, el.type, "Tooltip");
    const seenTargets = /* @__PURE__ */ new Set();
    for (const t of tipsList) {
      const pr = t.props;
      const target = String(pr.target ?? "");
      if (!valid.includes(target)) {
        const shown = valid.slice(0, 14).join(", ") + (valid.length > 14 ? ", ..." : "");
        err(t.line, `Tooltip target "${target}" matches nothing here. ${TARGET_HELP[el.type] ?? ""} Valid targets: ${shown || "(none)"}`.replace("  ", " "));
      }
      if (seenTargets.has(target)) err(t.line, `two Tooltips aim at "${target}"; use one`);
      seenTargets.add(target);
      if (typeof pr.hint === "string" && pr.hint.length > 140) err(t.line, `Tooltip hint is ${pr.hint.length} characters; keep it to 140 or move the rest into detail`);
      if (typeof pr.detail === "string" && pr.detail.length > 800) err(t.line, `Tooltip detail is ${pr.detail.length} characters; keep it to 800`);
      if (typeof pr.code === "string" && pr.code.split("\n").length > 40) err(t.line, "Tooltip code has more than 40 lines");
      if (typeof pr.link === "string" && !/^https?:\/\//i.test(pr.link)) err(t.line, "Tooltip link must start with http:// or https://");
    }
    if (tipsList.length > 12) error(`${where(el.line)}${el.type}: ${tipsList.length} Tooltips is a lot; use about 8 at most`, el.type, "Tooltip");
  };
  const crossCheck = (el) => {
    const pr = el.props;
    const err = (m) => error(`${where(el.line)}${el.type}: ${m}`, el.type);
    checkTips(el);
    const mdText = el.type === "Markdown" ? pr.text : el.type === "FaqItem" ? pr.answer : void 0;
    const here = el.type === "Image" ? 1 : mdText !== void 0 ? markdownImages(mdText).length : 0;
    if (here) {
      const before = pictures;
      pictures += here;
      if (before <= LIMITS.images && pictures > LIMITS.images) err(`this is picture ${LIMITS.images + 1}: a widget has at most ${LIMITS.images} (Image components and ![alt](path) lines together). Show fewer`);
    }
    const dupes = (xs) => xs.filter((x, i) => xs.indexOf(x) !== i);
    switch (el.type) {
      case "Table":
        if (Array.isArray(pr.columns) && Array.isArray(pr.rows))
          pr.rows.forEach((r, i) => {
            if (r.length !== pr.columns.length) err(`row ${i + 1} has ${r.length} cells but there are ${pr.columns.length} columns`);
          });
        if (Array.isArray(pr.pin) && Array.isArray(pr.columns)) {
          const header = (c) => String(c ?? "").replace(/\s+/g, " ").trim();
          const heads = pr.columns.map(header);
          const kept = [];
          for (const name of pr.pin) {
            const h = header(name);
            if (!heads.includes(h)) {
              if (restore) notes.push(`${where(el.line)}Table: pin "${h}" is not a column, so it was dropped`);
              else err(`pin "${h}" is not a column. Columns: ${heads.join(", ")}`);
            } else if (kept.includes(h)) {
              if (restore) notes.push(`${where(el.line)}Table: pin lists "${h}" twice, so the second was dropped`);
              else err(`pin lists "${h}" twice`);
            } else kept.push(h);
          }
          if (restore) pr.pin = kept;
        }
        break;
      case "BarChart":
      case "PieChart":
        if (Array.isArray(pr.labels) && Array.isArray(pr.values) && pr.labels.length !== pr.values.length) err(`labels (${pr.labels.length}) and values (${pr.values.length}) must be the same length`);
        if (el.type === "PieChart" && Array.isArray(pr.values)) {
          if (pr.values.length > 8) err("use at most 8 slices");
          if (pr.values.some((v) => v < 0)) err("values must not be negative");
        }
        break;
      case "LineChart":
      case "AreaChart":
      case "RadarChart":
        if (Array.isArray(pr.labels) && Array.isArray(pr.series)) {
          for (const s of pr.series) if (s?.props?.values && s.props.values.length !== pr.labels.length) err(`series "${s.props.category}" has ${s.props.values.length} values but there are ${pr.labels.length} labels`);
        }
        break;
      case "Dag": {
        const ids = (pr.nodes ?? []).map((n) => n.props.id);
        for (const d of dupes(ids)) err(`duplicate node id "${d}"`);
        for (const ed of pr.edges ?? []) {
          if (ed.length !== 2) err(`an edge must be [fromId, toId], got ${ed.length} item(s)`);
          else for (const id of ed) if (!ids.includes(id)) err(`edge refers to "${id}", which is not a DagNode id. Use the id strings, not variable names. Ids: ${ids.join(", ")}`);
        }
        break;
      }
      case "Graph": {
        const nodes = pr.nodes ?? [];
        const edges = pr.edges ?? [];
        const ids = nodes.map((n) => String(n.props.id));
        for (const d of [...new Set(dupes(ids))]) err(`duplicate node id "${d}"`);
        const kind = new Map(nodes.map((n) => [String(n.props.id), n.props.kind ?? "state"]));
        const byLabel = new Map(nodes.map((n) => [String(n.props.label).replace(/\s+/g, " ").trim().toLowerCase(), String(n.props.id)]));
        const reported = /* @__PURE__ */ new Set();
        for (const x of edges) {
          const { from, to } = x.props;
          for (const end of ["from", "to"]) {
            const id = String(x.props[end]);
            if (ids.includes(id) || reported.has(`${end}:${id}`)) continue;
            reported.add(`${end}:${id}`);
            const named = byLabel.get(id.replace(/\s+/g, " ").trim().toLowerCase());
            err(`edge ${from} -> ${to} has ${end} "${id}", which is not a GraphNode id. Use the id strings, not variable names or labels${named ? ` ("${id}" is a label; the id is "${named}")` : ""}. Ids: ${ids.join(", ")}`);
          }
          if (kind.get(String(to)) === "start" && !reported.has(`start:${to}`) && reported.add(`start:${to}`)) err(`edge ${from} -> ${to} enters "${to}", a start node. A start node is only the dot where the flow begins and nothing may enter it. Leave kind out of "${to}" so it is a normal state, and give the entry its own dot: GraphNode("begin", "", "start") with GraphEdge("begin", "${to}")`);
          if (kind.get(String(from)) === "end" && !reported.has(`end:${from}`) && reported.add(`end:${from}`)) err(`edge ${from} -> ${to} leaves "${from}", an end node. An end node is only the ring where the flow finishes and nothing may leave it. Leave kind out of "${from}" so it is a normal state, and give the finish its own ring: GraphNode("finish", "", "end") with GraphEdge("${from}", "finish")`);
        }
        const twice = /* @__PURE__ */ new Set();
        const perPair = /* @__PURE__ */ new Map();
        for (const x of edges) {
          const key = `${x.props.from}\0${x.props.to}`;
          perPair.set(key, (perPair.get(key) ?? 0) + 1);
          const same = `${key}\0${x.props.label ?? ""}`;
          if (twice.has(same)) err(`the edge ${x.props.from} -> ${x.props.to}${x.props.label ? ` labelled "${x.props.label}"` : " with no label"} is there twice. Remove one, or give the two different labels`);
          twice.add(same);
        }
        for (const [key, n] of perPair) if (n > LIMITS.graphPair) err(`${n} edges from "${key.split("\0")[0]}" to "${key.split("\0")[1]}"; the limit is ${LIMITS.graphPair} between one pair. Merge them, or split the graph`);
        for (const t of pr.tooltips ?? []) {
          const m = String(t.props.target ?? "");
          const same = edges.filter((x) => `${x.props.from}>${x.props.to}` === m);
          if (same.length > 1 && !ids.includes(m)) error(`${where(t.line)}Graph: Tooltip target "${m}" names ${same.length} edges. Put the tooltip on a node, or keep one edge for that pair`, "Graph", "Tooltip");
        }
        break;
      }
      case "Erd": {
        const names = (pr.entities ?? []).map((n) => n.props.name);
        for (const d of dupes(names)) err(`duplicate entity "${d}"`);
        for (const r of pr.relations ?? []) for (const k of ["from", "to"]) if (r.props[k] && !names.includes(r.props[k])) err(`relation ${k} "${r.props[k]}" is not an Entity name. Names: ${names.join(", ")}`);
        break;
      }
      case "Choice": {
        if (++choices === LIMITS.choices + 1) err(`this is Choice ${LIMITS.choices + 1}: a widget has at most ${LIMITS.choices} Choices. Ask fewer questions, or split them into several widgets`);
        const blank2 = (v) => String(v ?? "").replace(/[\p{Cc}\p{Cf}\s]/gu, "") === "";
        if (blank2(pr.question)) err("the question is empty. Write the question the user answers");
        (pr.options ?? []).forEach((o, i) => {
          if (blank2(o)) err(`option ${i + 1} is empty. Give every option some text`);
          else if (o.length > LIMITS.option) err(`option ${i + 1} is ${o.length} characters; the limit is ${LIMITS.option}. Shorten it`);
        });
        break;
      }
      case "CodeBlock":
        if (typeof pr.code === "string" && pr.code.split("\n").length > LIMITS.codeLines) err(`the code has more than ${LIMITS.codeLines} lines; show the part that matters`);
        break;
      case "InfraMap": {
        const ids = (pr.zones ?? []).flatMap((z) => (z.props.nodes ?? []).map((n) => n.props.id));
        if (ids.length > LIMITS.infraNodes) err(`${ids.length} nodes in total; the limit is ${LIMITS.infraNodes}. Draw the parts that matter, or split it into several maps`);
        for (const d of dupes(ids)) err(`node id "${d}" is used twice (ids are unique across the whole map)`);
        for (const l of pr.links ?? []) for (const k of ["from", "to"]) if (l.props[k] && !ids.includes(l.props[k])) err(`link ${k} "${l.props[k]}" is not an InfraNode id. Ids: ${ids.join(", ")}`);
        break;
      }
      case "GeoMap": {
        const labels = (pr.points ?? []).map((n) => n.props.label);
        for (const d of dupes(labels)) err(`duplicate point label "${d}"`);
        for (const l of pr.links ?? []) for (const x of l) if (!labels.includes(x)) err(`link refers to "${x}", which is not a GeoPoint label. Labels: ${labels.join(", ")}`);
        for (const pt of pr.points ?? []) {
          if (pt.props.lat < -90 || pt.props.lat > 90) err(`latitude of "${pt.props.label}" must be between -90 and 90`);
          if (pt.props.lon < -180 || pt.props.lon > 180) err(`longitude of "${pt.props.label}" must be between -180 and 180`);
        }
        break;
      }
      case "SequenceDiagram": {
        const ids = (pr.participants ?? []).map((n) => n.props.id);
        for (const d of dupes(ids)) err(`duplicate participant id "${d}"`);
        const walk = (steps) => {
          for (const s of steps ?? []) {
            if (s.type === "SeqMessage") {
              for (const k of ["from", "to"]) if (!ids.includes(s.props[k])) err(`message ${k} "${s.props[k]}" is not a SeqParticipant id. Ids: ${ids.join(", ")}`);
            } else if (s.type === "SeqNote") {
              for (const k of ["over", "to"]) if (s.props[k] && !ids.includes(s.props[k])) err(`note ${k} "${s.props[k]}" is not a SeqParticipant id. Ids: ${ids.join(", ")}`);
            } else if (s.type === "SeqGroup") {
              walk(s.props.steps);
              walk(s.props.elseSteps);
            }
          }
        };
        walk(pr.steps);
        break;
      }
    }
  };
  const rootStmt = prog.statements.get("root");
  visiting.push("root");
  let rootEl = resolve(rootStmt.expr, "child", "root", "");
  visiting.pop();
  if (rootEl && rootEl.type !== "Stack") {
    warnings.push(`root was a ${rootEl.type}; it was drawn inside a Stack`);
    rootEl = { type: "Stack", props: { children: [rootEl] }, line: rootStmt.line };
  }
  for (const name of prog.order) {
    if (used.has(name)) continue;
    const line = where(prog.statements.get(name).line);
    if (restore) notes.push(`${line}"${name}" is defined but not reachable from root, so it is not drawn`);
    else errors.push(`${line}"${name}" is defined but not reachable from root, so it would not render. Add it to its parent's children or items array`);
  }
  const seen = /* @__PURE__ */ new Set();
  const uniq = errors.filter((m) => seen.has(m) ? false : (seen.add(m), true));
  return { ok: uniq.length === 0 && !!rootEl, errors: uniq, errorComponents: [...errorComponents], warnings, notes: [...new Set(notes)], root: uniq.length === 0 ? rootEl : void 0 };
}

// src/diagram/wide.ts
var WIDE = [
  4352,
  4446,
  8986,
  8987,
  9001,
  9002,
  9193,
  9196,
  9200,
  9200,
  9203,
  9203,
  9725,
  9726,
  9748,
  9749,
  9776,
  9783,
  9800,
  9811,
  9855,
  9855,
  9866,
  9871,
  9875,
  9875,
  9889,
  9889,
  9898,
  9899,
  9917,
  9918,
  9924,
  9925,
  9934,
  9934,
  9940,
  9940,
  9962,
  9962,
  9970,
  9971,
  9973,
  9973,
  9978,
  9978,
  9981,
  9981,
  9989,
  9989,
  9994,
  9995,
  10024,
  10024,
  10060,
  10060,
  10062,
  10062,
  10067,
  10069,
  10071,
  10071,
  10133,
  10135,
  10160,
  10160,
  10175,
  10175,
  11035,
  11036,
  11088,
  11088,
  11093,
  11093,
  11904,
  11929,
  11931,
  12019,
  12032,
  12245,
  12272,
  12329,
  12336,
  12350,
  12353,
  12438,
  12443,
  12543,
  12549,
  12591,
  12593,
  12643,
  12645,
  12686,
  12688,
  12773,
  12783,
  12830,
  12832,
  12871,
  12880,
  42124,
  42128,
  42182,
  43360,
  43388,
  44032,
  55203,
  63744,
  64255,
  65040,
  65049,
  65072,
  65106,
  65108,
  65126,
  65128,
  65131,
  65281,
  65376,
  65504,
  65510,
  94176,
  94179,
  94194,
  94198,
  94208,
  101589,
  101631,
  101662,
  101760,
  101874,
  110576,
  110579,
  110581,
  110587,
  110589,
  110590,
  110592,
  110882,
  110898,
  110898,
  110928,
  110930,
  110933,
  110933,
  110948,
  110951,
  110960,
  111355,
  119552,
  119638,
  119648,
  119670,
  126980,
  126980,
  127183,
  127183,
  127374,
  127374,
  127377,
  127386,
  127462,
  127490,
  127504,
  127547,
  127552,
  127560,
  127568,
  127569,
  127584,
  127589,
  127744,
  127776,
  127789,
  127797,
  127799,
  127868,
  127870,
  127891,
  127904,
  127946,
  127951,
  127955,
  127968,
  127984,
  127988,
  127988,
  127992,
  128062,
  128064,
  128064,
  128066,
  128252,
  128255,
  128317,
  128331,
  128334,
  128336,
  128359,
  128378,
  128378,
  128405,
  128406,
  128420,
  128420,
  128507,
  128591,
  128640,
  128709,
  128716,
  128716,
  128720,
  128722,
  128725,
  128729,
  128732,
  128735,
  128747,
  128748,
  128756,
  128764,
  128992,
  129003,
  129008,
  129008,
  129292,
  129338,
  129340,
  129349,
  129351,
  129535,
  129648,
  129660,
  129664,
  129734,
  129736,
  129736,
  129740,
  129757,
  129759,
  129771,
  129775,
  129786,
  131072,
  196605,
  196608,
  262141
];

// src/diagram/canvas.ts
var seg = typeof Intl !== "undefined" && Intl.Segmenter ? new Intl.Segmenter(void 0, { granularity: "grapheme" }) : null;
function graphemes(s) {
  return seg ? Array.from(seg.segment(s), (x) => x.segment) : Array.from(s);
}
var table = WIDE;
function isWide(cp) {
  let lo = 0;
  let hi = table.length / 2 - 1;
  while (lo <= hi) {
    const mid = lo + hi >> 1;
    if (cp < table[mid * 2]) hi = mid - 1;
    else if (cp > table[mid * 2 + 1]) lo = mid + 1;
    else return true;
  }
  return false;
}
function cpWidth(cp) {
  if (cp === 0 || cp < 32 || cp >= 127 && cp < 160) return 0;
  if (cp >= 768 && cp <= 879 || cp >= 8203 && cp <= 8207 || cp >= 65024 && cp <= 65039 || cp >= 8400 && cp <= 8447) return 0;
  return isWide(cp) ? 2 : 1;
}
function gWidth(g) {
  let w = 0;
  let sawVs16 = false;
  for (const ch of g) {
    const cp = ch.codePointAt(0);
    if (cp === 65039) sawVs16 = true;
    w = Math.max(w, cpWidth(cp));
  }
  return sawVs16 ? 2 : w;
}
function textWidth(s) {
  let w = 0;
  for (const g of graphemes(s)) w += gWidth(g);
  return w;
}
function truncateText(s, max, ell = "…") {
  if (max <= 0) return "";
  if (textWidth(s) <= max) return s;
  const ew = textWidth(ell);
  if (max <= ew) return graphemes(ell).slice(0, max).join("");
  let out = "";
  let w = 0;
  for (const g of graphemes(s)) {
    const gw = gWidth(g);
    if (w + gw > max - ew) break;
    out += g;
    w += gw;
  }
  return out + ell;
}
function oneLine(s) {
  return String(s ?? "").replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim();
}
var pool = /* @__PURE__ */ new Map();
var pooled = 0;
var POOL_MAX = 5e4;
function cell(ch, role = "") {
  let byCh = pool.get(role);
  if (!byCh) pool.set(role, byCh = /* @__PURE__ */ new Map());
  let c = byCh.get(ch);
  if (!c) {
    c = Object.freeze({ ch, role });
    if (pooled < POOL_MAX) {
      byCh.set(ch, c);
      pooled++;
    }
  }
  return c;
}
var EMPTY = cell(" ");
var Canvas = class {
  w;
  h;
  ch;
  role;
  constructor(w, h) {
    this.w = w;
    this.h = h;
    this.ch = new Array(w * h).fill(" ");
    this.role = new Array(w * h).fill("");
  }
  inb(x, y) {
    return x >= 0 && y >= 0 && x < this.w && y < this.h;
  }
  set(x, y, ch, role = "") {
    if (!this.inb(x, y)) return;
    this.ch[y * this.w + x] = ch;
    this.role[y * this.w + x] = role;
  }
  getCh(x, y) {
    return this.inb(x, y) ? this.ch[y * this.w + x] : " ";
  }
  getRole(x, y) {
    return this.inb(x, y) ? this.role[y * this.w + x] : "";
  }
  isBlank(x, y) {
    return this.inb(x, y) && this.ch[y * this.w + x] === " " && this.role[y * this.w + x] === "";
  }
  /** Write text starting at (x, y). Returns the number of columns written. */
  text(x, y, s, role = "") {
    let cx = x;
    for (const g of graphemes(s)) {
      const gw = gWidth(g);
      if (gw === 0) continue;
      this.set(cx, y, g, role);
      if (gw === 2) this.set(cx + 1, y, "", role);
      cx += gw;
    }
    return cx - x;
  }
  rows() {
    const out = [];
    for (let y = 0; y < this.h; y++) {
      const row = [];
      for (let x = 0; x < this.w; x++) row.push(cell(this.ch[y * this.w + x], this.role[y * this.w + x]));
      out.push(row);
    }
    return out;
  }
};

// src/blocks/braille.ts
var BITS = [
  [1, 2, 4, 64],
  [8, 16, 32, 128]
];
var Dots = class {
  cols;
  rows;
  w;
  h;
  bits;
  owner;
  constructor(cols, rows) {
    this.cols = cols;
    this.rows = rows;
    this.w = cols * 2;
    this.h = rows * 4;
    this.bits = new Uint8Array(cols * rows);
    this.owner = new Int16Array(cols * rows).fill(-1);
  }
  set(x, y, owner) {
    x = Math.round(x);
    y = Math.round(y);
    if (x < 0 || y < 0 || x >= this.w || y >= this.h) return;
    const c = (y >> 2) * this.cols + (x >> 1);
    this.bits[c] |= BITS[x & 1][y & 3];
    this.owner[c] = owner;
  }
  line(x0, y0, x1, y1, owner) {
    x0 = Math.round(x0);
    y0 = Math.round(y0);
    x1 = Math.round(x1);
    y1 = Math.round(y1);
    const dx = Math.abs(x1 - x0);
    const dy = -Math.abs(y1 - y0);
    const sx = x0 < x1 ? 1 : -1;
    const sy = y0 < y1 ? 1 : -1;
    let err = dx + dy;
    for (let guard = 0; guard < 1e5; guard++) {
      this.set(x0, y0, owner);
      if (x0 === x1 && y0 === y1) break;
      const e2 = 2 * err;
      if (e2 >= dy) {
        err += dy;
        x0 += sx;
      }
      if (e2 <= dx) {
        err += dx;
        y0 += sy;
      }
    }
  }
  rows2cells(roleFor) {
    const out = [];
    for (let r = 0; r < this.rows; r++) {
      const row = [];
      for (let c = 0; c < this.cols; c++) {
        const b2 = this.bits[r * this.cols + c];
        row.push(b2 ? cell(String.fromCharCode(10240 + b2), roleFor(this.owner[r * this.cols + c])) : EMPTY);
      }
      out.push(row);
    }
    return out;
  }
};
function niceNum(x, round) {
  if (x <= 0) return 1;
  const exp = Math.floor(Math.log10(x));
  const f = x / 10 ** exp;
  const nf = round ? f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10 : f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10;
  return nf * 10 ** exp;
}
function fmtNum(v) {
  if (!Number.isFinite(v)) return "?";
  const a = Math.abs(v);
  if (a >= 1e6) return `${+(v / 1e6).toFixed(1)}M`;
  if (a >= 1e4) return `${+(v / 1e3).toFixed(1)}k`;
  if (Number.isInteger(v)) return String(v);
  return String(+v.toFixed(a < 1 ? 3 : a < 100 ? 2 : 1));
}
function monotone(xs, ys) {
  const n = xs.length;
  if (n === 1) return () => ys[0];
  const d = [];
  const m = new Array(n).fill(0);
  for (let i = 0; i < n - 1; i++) d.push((ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i] || 1));
  m[0] = d[0];
  m[n - 1] = d[n - 2];
  for (let i = 1; i < n - 1; i++) m[i] = d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2;
  for (let i = 0; i < n - 1; i++) {
    if (d[i] === 0) {
      m[i] = 0;
      m[i + 1] = 0;
      continue;
    }
    const a = m[i] / d[i];
    const b2 = m[i + 1] / d[i];
    const s = a * a + b2 * b2;
    if (s > 9) {
      const t = 3 / Math.sqrt(s);
      m[i] = t * a * d[i];
      m[i + 1] = t * b2 * d[i];
    }
  }
  return (x) => {
    let i = 0;
    while (i < n - 2 && x > xs[i + 1]) i++;
    const h = xs[i + 1] - xs[i] || 1;
    const t = Math.min(1, Math.max(0, (x - xs[i]) / h));
    const t2 = t * t;
    const t3 = t2 * t;
    return (2 * t3 - 3 * t2 + 1) * ys[i] + (t3 - 2 * t2 + t) * h * m[i] + (-2 * t3 + 3 * t2) * ys[i + 1] + (t3 - t2) * h * m[i + 1];
  };
}

// src/blocks/util.ts
function textCells(s, role = "") {
  const out = [];
  for (const g of graphemes(s)) {
    const w = gWidth(g);
    if (w === 0) continue;
    out.push(cell(g, role));
    if (w === 2) out.push(cell("", role));
  }
  return out;
}
function padRow(row, w) {
  if (row.length === w) return row;
  if (row.length > w) {
    const cut = row.slice(0, w);
    if (cut.length && cut[cut.length - 1].ch !== "" && w < row.length && row[w].ch === "") cut[cut.length - 1] = EMPTY;
    return cut;
  }
  return row.concat(Array.from({ length: w - row.length }, () => EMPTY));
}
var blank = (w, h) => ({ w, rows: Array.from({ length: h }, () => Array.from({ length: w }, () => EMPTY)), targets: [] });
function fromRows(w, rows, targets2 = []) {
  return { w, rows: rows.map((r) => padRow(r, w)), targets: targets2 };
}
function wrapRuns(runs, width2) {
  width2 = Math.max(1, width2);
  const lines = [[]];
  let col = 0;
  const cur2 = () => lines[lines.length - 1];
  const newline = () => {
    lines.push([]);
    col = 0;
  };
  for (const run of runs) {
    const parts = run.t.split("\n");
    parts.forEach((part, pi) => {
      if (pi > 0) newline();
      for (const tok of part.match(/\s+|\S+/g) ?? []) {
        const isSpace = /^\s+$/.test(tok);
        const tw = textWidth(tok);
        if (isSpace) {
          if (col === 0 || col + tw > width2) continue;
          cur2().push(...textCells(tok, run.role));
          col += tw;
          continue;
        }
        if (col + tw > width2 && col > 0) {
          while (cur2().length && cur2()[cur2().length - 1].ch === " ") cur2().pop();
          newline();
        }
        if (tw <= width2) {
          cur2().push(...textCells(tok, run.role));
          col += tw;
        } else {
          for (const g of graphemes(tok)) {
            const gw = gWidth(g);
            if (col + gw > width2) newline();
            cur2().push(...textCells(g, run.role));
            col += gw;
          }
        }
      }
    });
  }
  while (lines.length > 1 && lines[lines.length - 1].length === 0) lines.pop();
  for (const l of lines) while (l.length && l[l.length - 1].ch === " ") l.pop();
  return lines;
}
var wrapText = (s, width2, role = "") => wrapRuns([{ t: s, role }], width2);
function shiftTargets(ts, dx, dy) {
  return ts.map((t) => ({ ...t, rect: { ...t.rect, x: t.rect.x + dx, y: t.rect.y + dy }, ...t.cells ? { cells: t.cells.map(([x, y]) => [x + dx, y + dy]) } : {} }));
}
function vstack(blocks, gap, w) {
  const width2 = w ?? Math.max(0, ...blocks.map((b2) => b2.w));
  const rows = [];
  const targets2 = [];
  blocks.forEach((b2, i) => {
    if (!b2.rows.length) return;
    if (rows.length && gap > 0) for (let g = 0; g < gap; g++) rows.push(Array.from({ length: width2 }, () => EMPTY));
    targets2.push(...shiftTargets(b2.targets, 0, rows.length));
    for (const r of b2.rows) rows.push(padRow(r, width2));
    void i;
  });
  return { w: width2, rows, targets: targets2 };
}
function hstack(blocks, gap) {
  const h = Math.max(0, ...blocks.map((b2) => b2.rows.length));
  const w = blocks.reduce((a, b2, i) => a + b2.w + (i ? gap : 0), 0);
  const rows = Array.from({ length: h }, () => []);
  const targets2 = [];
  let x = 0;
  blocks.forEach((b2, i) => {
    if (i) for (const r of rows) for (let g = 0; g < gap; g++) r.push(EMPTY);
    for (let y = 0; y < h; y++) rows[y].push(...b2.rows[y] ?? Array.from({ length: b2.w }, () => EMPTY));
    targets2.push(...shiftTargets(b2.targets, x, 0));
    x += b2.w + gap;
  });
  return { w, rows, targets: targets2 };
}
function boxed(inner, opts) {
  if (opts.title && textWidth(opts.title) > Math.max(1, inner.w + 2 * (opts.padX ?? 1) - 4 - (opts.tag ? textWidth(opts.tag) + 2 : 0))) {
    const head = wrapText(opts.title, Math.max(1, inner.w), opts.titleRole ?? opts.role).map((r) => padRow(r, inner.w));
    return boxed({ w: inner.w, rows: [...head, ...inner.rows], targets: shiftTargets(inner.targets, 0, head.length) }, { ...opts, title: void 0 });
  }
  const padX = opts.padX ?? 1;
  const w = inner.w + 2 + 2 * padX;
  const role = opts.role;
  const hz = opts.dashed ? "╌" : "─";
  const vt = opts.dashed ? "╎" : "│";
  const top = [cell("╭", role)];
  for (let i = 0; i < w - 2; i++) top.push(cell(hz, role));
  top.push(cell("╮", role));
  if (opts.title) {
    const t = truncateText(opts.title, Math.max(1, w - 6 - (opts.tag ? textWidth(opts.tag) + 2 : 0)));
    const cells2 = textCells(` ${t} `, opts.titleRole ?? role);
    for (let i = 0; i < cells2.length && 2 + i < w - 1; i++) top[2 + i] = cells2[i];
  }
  if (opts.tag) {
    const cells2 = textCells(` ${opts.tag} `, opts.tagRole ?? role);
    const start = w - 2 - cells2.length;
    for (let i = 0; i < cells2.length; i++) if (start + i > 1) top[start + i] = cells2[i];
  }
  const rows = [top];
  for (const r of inner.rows) rows.push([cell(vt, role), ...Array.from({ length: padX }, () => EMPTY), ...padRow(r, inner.w), ...Array.from({ length: padX }, () => EMPTY), cell(vt, role)]);
  rows.push([cell("╰", role), ...Array.from({ length: w - 2 }, () => cell(hz, role)), cell("╯", role)]);
  return { w, rows, targets: shiftTargets(inner.targets, 1 + padX, 1) };
}
function textBlock(s, width2, role = "") {
  const lines = wrapText(s, width2, role);
  return fromRows(width2, lines);
}

// src/blocks/charts.ts
var SER = (i) => `series.${(i % 8 + 8) % 8}`;
var EIGHTHS = ["", "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█"];
function legendRow(names, width2) {
  const cells2 = [];
  const rects = [];
  names.forEach((n, i) => {
    if (i) cells2.push(cell(" "), cell(" "));
    const x0 = cells2.length;
    cells2.push(cell("■", SER(i)), cell(" "), ...textCells(truncateText(n, 24), "chart.legend"));
    rects.push({ x: x0, y: 0, w: cells2.length - x0, h: 1 });
  });
  return { block: fromRows(width2, [cells2]), rects };
}
function titleRow(t, width2) {
  return t ? [fromRows(width2, [textCells(truncateText(t, width2), "chart.title")])] : [];
}
function barChart(el, width2) {
  const labels = el.props.labels ?? [];
  const values = (el.props.values ?? []).map((v) => Number.isFinite(v) ? v : 0);
  const unit = String(el.props.unit ?? "");
  const anchors = /* @__PURE__ */ new Map();
  const n = labels.length;
  const max = Math.max(0, ...values);
  const hasNeg = values.some((v) => v < 0);
  const lw = Math.max(1, ...labels.map((l) => textWidth(l)));
  const colW = Math.min(14, Math.max(6, lw + 1));
  const head = titleRow(el.props.title, width2);
  if (!n) return { block: vstack(head, 0, width2), anchors };
  if (!hasNeg && n * colW <= width2 - 1) {
    const H = 8;
    const bw = colW - 2;
    const rows2 = [];
    const heights = values.map((v) => max > 0 ? Math.round(v / max * H * 8) : 0);
    for (let r = H - 1; r >= 0; r--) {
      const row = [];
      values.forEach((_, i) => {
        const inner = heights[i] - r * 8;
        const ch = inner >= 8 ? "█" : inner > 0 ? EIGHTHS[inner] : " ";
        row.push(cell(" "));
        for (let k = 0; k < bw; k++) row.push(cell(ch, ch === " " ? "" : SER(0)));
        row.push(cell(" "));
      });
      rows2.push(row);
    }
    const vals = [];
    values.forEach((v, i) => {
      const t = truncateText(fmtNum(v) + unit, colW);
      const pad = Math.floor((colW - textWidth(t)) / 2);
      for (let k = 0; k < pad; k++) vals.push(cell(" "));
      vals.push(...textCells(t, "chart.value"));
      for (let k = 0; k < colW - pad - textWidth(t); k++) vals.push(cell(" "));
      void i;
    });
    const axis = Array.from({ length: n * colW }, () => cell("─", "chart.axis"));
    const labs = [];
    labels.forEach((l) => {
      const t = truncateText(l, colW - 1);
      const pad = Math.floor((colW - textWidth(t)) / 2);
      for (let k = 0; k < pad; k++) labs.push(cell(" "));
      labs.push(...textCells(t, "chart.label"));
      for (let k = 0; k < colW - pad - textWidth(t); k++) labs.push(cell(" "));
    });
    const body = fromRows(n * colW, [vals, ...rows2, axis, labs]);
    const off = 1 + head.length;
    labels.forEach((l, i) => anchors.set(l, { rect: { x: i * colW, y: head.length, w: colW, h: body.rows.length } }));
    void off;
    return { block: vstack([...head, body], 0, width2), anchors };
  }
  const lab = Math.min(lw, Math.max(6, Math.floor(width2 * 0.3)));
  const vw = Math.max(...values.map((v) => textWidth(fmtNum(v) + unit)));
  const bwid = Math.max(4, width2 - lab - vw - 4);
  const lo = Math.min(0, ...values);
  const span = max - lo || 1;
  const rows = [];
  values.forEach((v, i) => {
    const zero = Math.round(-lo / span * bwid);
    const end = Math.round((v - lo) / span * bwid);
    const from = Math.min(zero, end);
    const to = Math.max(zero, end);
    const t = truncateText(labels[i], lab);
    const row = [...textCells(t, "chart.label"), ...Array.from({ length: lab - textWidth(t) + 1 }, () => cell(" "))];
    for (let x = 0; x < bwid; x++) row.push(x >= from && x < to ? cell("█", SER(0)) : x === zero ? cell("│", "chart.axis") : cell(" "));
    row.push(cell(" "), ...textCells(fmtNum(v) + unit, "chart.value"));
    rows.push(row);
    anchors.set(labels[i], { rect: { x: 0, y: head.length + i, w: width2, h: 1 } });
  });
  return { block: vstack([...head, fromRows(width2, rows)], 0, width2), anchors };
}
function lineArea(el, width2, stacked) {
  const anchors = /* @__PURE__ */ new Map();
  const labels = el.props.labels ?? [];
  const series2 = el.props.series ?? [];
  const variant = el.props.variant ?? "natural";
  const n = labels.length;
  const names = series2.map((s) => String(s.props.category ?? ""));
  const data = series2.map((s) => (s.props.values ?? []).map((v) => Number.isFinite(v) ? v : 0));
  if (!n || !data.length) return { block: fromRows(width2, [textCells("(no data)", "text.muted")]), anchors };
  const cum = data.map((d2) => d2.slice());
  if (stacked) for (let s = 1; s < cum.length; s++) for (let i = 0; i < n; i++) cum[s][i] += cum[s - 1][i];
  const all = (stacked ? cum : data).flat();
  let hi = Math.max(...all);
  let lo = stacked ? 0 : Math.min(...all);
  if (!stacked && lo > 0 && lo / (hi || 1) < 0.6) lo = 0;
  if (hi === lo) hi = lo + 1;
  const step = niceNum((hi - lo) / 4, true);
  hi = Math.ceil(hi / step) * step;
  lo = lo < 0 || stacked ? Math.floor(lo / step) * step : lo === 0 ? 0 : Math.floor(lo / step) * step;
  const axisW = Math.max(textWidth(fmtNum(hi)), textWidth(fmtNum(lo)), 2) + 1;
  const plotW = Math.max(10, width2 - axisW - 1);
  const rowsN = Math.min(16, Math.max(6, Math.round((el.props.height ?? 200) / 20)));
  const d = new Dots(plotW, rowsN);
  const X = (i) => n === 1 ? (d.w - 1) / 2 : i / (n - 1) * (d.w - 1);
  const Y = (v) => (d.h - 1) * (1 - (v - lo) / (hi - lo));
  const xs = Array.from({ length: n }, (_, i) => X(i));
  const fnFor = (vals) => {
    const ys = vals.map(Y);
    if (variant === "step") {
      return (x) => {
        let i = 0;
        while (i < n - 1 && x >= (xs[i] + xs[i + 1]) / 2) i++;
        return ys[i];
      };
    }
    if (variant === "natural" && n > 2) {
      const f = monotone(xs, ys);
      return (x) => Math.min(d.h - 1, Math.max(0, f(x)));
    }
    return (x) => {
      if (n === 1) return ys[0];
      let i = 0;
      while (i < n - 2 && x > xs[i + 1]) i++;
      const t = (x - xs[i]) / (xs[i + 1] - xs[i] || 1);
      return ys[i] + (ys[i + 1] - ys[i]) * Math.min(1, Math.max(0, t));
    };
  };
  const fns = (stacked ? cum : data).map(fnFor);
  if (stacked) {
    for (let s = 0; s < fns.length; s++) {
      const lower = s === 0 ? () => Y(lo) : fns[s - 1];
      for (let x = 0; x < d.w; x++) {
        const top2 = fns[s](x);
        const bot = lower(x);
        for (let y = Math.round(top2); y <= Math.round(bot); y++) d.set(x, y, s);
      }
    }
  }
  for (let s = 0; s < fns.length; s++) {
    let py = fns[s](0);
    for (let x = 1; x < d.w; x++) {
      const y = fns[s](x);
      d.line(x - 1, py, x, y, s);
      py = y;
    }
    if (variant === "step" || n <= 12) for (let i = 0; i < n; i++) d.set(xs[i], fns[s](xs[i]), s);
  }
  const body = d.rows2cells((o) => o >= 0 ? SER(o) : "");
  const out = [];
  const tickRows = /* @__PURE__ */ new Map([
    [0, hi],
    [Math.floor((rowsN - 1) / 2), (hi + lo) / 2],
    [rowsN - 1, lo]
  ]);
  body.forEach((row, r) => {
    const t = tickRows.has(r) ? fmtNum(tickRows.get(r)) : "";
    const lab = Array.from({ length: axisW - textWidth(t) - 1 }, () => cell(" ")).concat(textCells(t, "chart.axisLabel"));
    out.push([...lab, cell("┤", "chart.axis"), ...row]);
  });
  const base = [...Array.from({ length: axisW }, () => cell(" ")), cell("└", "chart.axis"), ...Array.from({ length: plotW }, () => cell("─", "chart.axis"))];
  out.push(base);
  const xl = Array.from({ length: axisW + 1 + plotW }, () => cell(" "));
  const placed = [];
  const put = (i, align) => {
    const t = truncateText(labels[i], 10);
    const tw = textWidth(t);
    const cx = axisW + 1 + Math.round(X(i) / 2);
    let x0 = align === "l" ? cx : align === "r" ? cx - tw + 1 : cx - Math.floor(tw / 2);
    x0 = Math.max(axisW + 1, Math.min(axisW + 1 + plotW - tw, x0));
    if (placed.some(([a, b2]) => x0 < b2 + 1 && x0 + tw > a - 1)) return;
    placed.push([x0, x0 + tw]);
    textCells(t, "chart.label").forEach((c, k) => xl[x0 + k] = c);
  };
  put(0, "l");
  put(n - 1, "r");
  const stepI = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(plotW / 12))));
  for (let i = stepI; i < n - 1; i += stepI) put(i, "c");
  out.push(xl);
  const meta = [];
  const axisNames = [el.props.yLabel ? `↑ ${el.props.yLabel}` : "", el.props.xLabel ? `→ ${el.props.xLabel}` : ""].filter(Boolean).join("   ");
  if (axisNames) meta.push(fromRows(width2, [textCells(axisNames, "text.muted")]));
  const legend = legendRow(names, width2);
  const top = meta.length;
  const perPoint = n > 1 ? plotW / (n - 1) : plotW;
  const colW = Math.max(1, Math.min(3, Math.floor(perPoint)));
  labels.forEach((l, i) => {
    const cx = axisW + 1 + Math.floor(X(i) / 2);
    const ys = fns.map((f) => f(xs[i]));
    const yTop = Math.min(...ys);
    const by = top + Math.max(0, Math.min(rowsN - 1, Math.floor(yTop / 4)));
    const x0 = Math.max(axisW + 1, Math.min(axisW + plotW + 1 - colW, cx - Math.floor(colW / 2)));
    if (!anchors.has(String(l))) anchors.set(String(l), { rect: { x: x0, y: top, w: colW, h: rowsN }, badge: [cx, by], badgeForce: true });
  });
  names.forEach((nm, i) => {
    const r = legend.rects[i];
    anchors.set(`series:${nm}`, { rect: { x: r.x, y: top + rowsN + 2, w: r.w, h: 1 } });
  });
  return { block: vstack([...meta, fromRows(width2, out.map((r) => padRow(r, width2))), legend.block], 0, width2), anchors };
}
function pieChart(el, width2) {
  const anchors = /* @__PURE__ */ new Map();
  const labels = el.props.labels ?? [];
  const vals = (el.props.values ?? []).map((v) => Math.max(0, Number.isFinite(v) ? v : 0));
  const total = vals.reduce((a, b2) => a + b2, 0);
  if (!labels.length || total <= 0) return { block: fromRows(width2, [textCells("(no data)", "text.muted")]), anchors };
  const order = labels.map((_, i) => i).sort((a, b2) => vals[b2] - vals[a] || a - b2);
  const frac = order.map((i) => vals[i] / total);
  const cumulative = [];
  frac.reduce((a, f, k) => (cumulative[k] = a + f, a + f), 0);
  const semi = el.props.appearance === "semiCircular";
  const donut = el.props.variant === "donut";
  const legendW = Math.min(36, Math.max(...labels.map((l) => textWidth(l))) + 14);
  const stackLegend = width2 < 22 + legendW + 3;
  const D = Math.max(10, Math.min(semi ? 44 : 24, (stackLegend ? width2 : width2 - legendW - 3) & ~1));
  const R = D / 2;
  const pxH = semi ? Math.ceil(D / 2) : D;
  const rowsN = Math.ceil(pxH / 2);
  const sliceAt = (x, y) => {
    const dx = x + 0.5 - R;
    const dy = y + 0.5 - R;
    const r2 = dx * dx + dy * dy;
    if (r2 > R * R || donut && r2 < (R * 0.55) ** 2) return "x";
    let f = semi ? (Math.atan2(dx, -dy) + Math.PI / 2) / Math.PI : (Math.atan2(dx, -dy) + 2 * Math.PI) % (2 * Math.PI) / (2 * Math.PI);
    if (semi && (f < 0 || f > 1)) return "x";
    f = Math.min(0.999999, Math.max(0, f));
    let k = 0;
    while (k < cumulative.length - 1 && f >= cumulative[k]) k++;
    return k;
  };
  const disc = [];
  const wedge = order.map(() => []);
  for (let r = 0; r < rowsN; r++) {
    const row = [];
    for (let x = 0; x < D; x++) {
      const a = sliceAt(x, r * 2);
      const b2 = r * 2 + 1 < pxH ? sliceAt(x, r * 2 + 1) : "x";
      if (a !== "x") wedge[a].push([x, r]);
      if (b2 !== "x" && b2 !== a) wedge[b2].push([x, r]);
      if (a === "x" && b2 === "x") row.push(cell(" "));
      else if (b2 === "x") row.push(cell("▀", `pie.${a}.x`));
      else if (a === "x") row.push(cell("▄", `pie.x.${b2}`));
      else row.push(cell("▀", `pie.${a}.${b2}`));
    }
    disc.push(row);
  }
  const leg = order.map((i, k) => {
    const pct = `${Math.round(vals[i] / total * 100)}%`;
    const left = [cell("■", `pie.${k}.x`.replace(/^pie\.(\d+)\.x$/, "series.$1")), cell(" "), ...textCells(truncateText(labels[i], legendW - textWidth(pct) - 8), "chart.label")];
    const right = textCells(`${fmtNum(vals[i])}  ${pct}`, "chart.value");
    const gap = Math.max(1, legendW - left.length - right.length);
    return [...left, ...Array.from({ length: gap }, () => cell(" ")), ...right];
  });
  const legendW2 = leg[0]?.length ?? legendW;
  if (stackLegend) {
    order.forEach((li, k) => anchors.set(String(labels[li]), { rect: { x: 0, y: disc.length + 1 + k, w: legendW2, h: 1 }, cells: wedge[k] }));
    return { block: vstack([fromRows(width2, disc), fromRows(width2, leg)], 1, width2), anchors };
  }
  const h = Math.max(disc.length, leg.length);
  const rows = [];
  const top = Math.floor((h - leg.length) / 2);
  const legX = D + 3;
  for (let y = 0; y < h; y++) {
    const dr = disc[y] ?? Array.from({ length: D }, () => cell(" "));
    const lr = leg[y - top] ?? [];
    rows.push([...dr, cell(" "), cell(" "), cell(" "), ...lr]);
  }
  order.forEach((li, k) => anchors.set(String(labels[li]), { rect: { x: legX, y: top + k, w: legendW2, h: 1 }, cells: wedge[k] }));
  return { block: fromRows(width2, rows), anchors };
}
function radarChart(el, width2) {
  const anchors = /* @__PURE__ */ new Map();
  const labels = el.props.labels ?? [];
  const series2 = el.props.series ?? [];
  const n = labels.length;
  const names = series2.map((s) => String(s.props.category ?? ""));
  const data = series2.map((s) => (s.props.values ?? []).map((v) => Number.isFinite(v) ? Math.max(0, v) : 0));
  if (n < 3 || !data.length) return { block: fromRows(width2, [textCells("(a radar chart needs at least 3 axes)", "text.muted")]), anchors };
  const labW = Math.min(14, Math.max(...labels.map((l) => textWidth(l))));
  const plotCols = Math.max(16, Math.min(40, width2 - 2 * (labW + 2)) & ~1);
  const rowsN = Math.floor(plotCols / 2);
  const d = new Dots(plotCols, rowsN);
  const cx = (d.w - 1) / 2;
  const cy = (d.h - 1) / 2;
  const R = Math.min(cx, cy) - 1;
  const max = niceNum(Math.max(1, ...data.flat()), false);
  const ang = (i) => -Math.PI / 2 + i * 2 * Math.PI / n;
  const pt = (i, f) => [cx + R * f * Math.cos(ang(i)), cy + R * f * Math.sin(ang(i))];
  for (const ring of [1 / 3, 2 / 3, 1]) {
    for (let i = 0; i < n; i++) {
      const [x0, y0] = pt(i, ring);
      const [x1, y1] = pt((i + 1) % n, ring);
      const steps = Math.ceil(Math.hypot(x1 - x0, y1 - y0));
      for (let s = 0; s <= steps; s += ring === 1 ? 1 : 2) d.set(x0 + (x1 - x0) * s / (steps || 1), y0 + (y1 - y0) * s / (steps || 1), 99);
    }
  }
  for (let i = 0; i < n; i++) {
    const [x1, y1] = pt(i, 1);
    const steps = Math.ceil(Math.hypot(x1 - cx, y1 - cy));
    for (let s = 0; s <= steps; s += 3) d.set(cx + (x1 - cx) * s / (steps || 1), cy + (y1 - cy) * s / (steps || 1), 99);
  }
  data.forEach((vals, s) => {
    for (let i = 0; i < n; i++) {
      const [x0, y0] = pt(i, Math.min(1, (vals[i] ?? 0) / max));
      const [x1, y1] = pt((i + 1) % n, Math.min(1, (vals[(i + 1) % n] ?? 0) / max));
      d.line(x0, y0, x1, y1, s);
    }
  });
  const grid = d.rows2cells((o) => o === 99 ? "chart.grid" : o >= 0 ? SER(o) : "");
  const totalW = plotCols + 2 * (labW + 2);
  const rows = grid.map((r) => [...Array.from({ length: labW + 2 }, () => cell(" ")), ...r, ...Array.from({ length: labW + 2 }, () => cell(" "))]);
  labels.forEach((l, i) => {
    const t = truncateText(l, labW);
    const tw = textWidth(t);
    const px = cx + (R + 3) * Math.cos(ang(i));
    const py = cy + (R + 3) * Math.sin(ang(i));
    const col = labW + 2 + Math.round(px / 2);
    const row = Math.max(0, Math.min(rowsN - 1, Math.round(py / 4)));
    const c = Math.cos(ang(i));
    const x0 = Math.abs(c) < 0.3 ? col - Math.floor(tw / 2) : c > 0 ? col + 1 : col - tw;
    textCells(t, "chart.label").forEach((ce, k) => {
      const x = x0 + k;
      if (x >= 0 && x < totalW && row >= 0) rows[row][x] = ce;
    });
    if (!anchors.has(String(l))) anchors.set(String(l), { rect: { x: Math.max(0, x0), y: row, w: Math.max(1, Math.min(tw, totalW - Math.max(0, x0))), h: 1 } });
  });
  const meta = fromRows(width2, [textCells(`scale 0–${fmtNum(max)}`, "text.muted")]);
  const legend = legendRow(names, width2);
  names.forEach((nm, i) => {
    const r = legend.rects[i];
    anchors.set(`series:${nm}`, { rect: { x: r.x, y: rows.length + 1, w: r.w, h: 1 } });
  });
  return { block: vstack([fromRows(width2, rows.map((r) => padRow(r, Math.max(width2, totalW)).slice(0, width2))), meta, legend.block], 0, width2), anchors };
}

// src/blocks/pan.ts
var panStep = (view) => Math.max(1, Math.floor(view * 3 / 4));
function clampPan(pan, total, view) {
  const max = Math.max(0, Math.floor(total) - Math.floor(view));
  return Math.max(0, Math.min(Math.round(pan), max));
}
function thumbCells(track, pan, total, view) {
  if (track <= 0) return { start: 0, len: 0 };
  if (total <= view) return { start: 0, len: track };
  const len = Math.max(1, Math.min(track, Math.round(track * view / total)));
  const max = total - view;
  const start = Math.round((track - len) * clampPan(pan, total, view) / max);
  return { start: Math.max(0, Math.min(track - len, start)), len };
}
function stepPan(pan, dir, total, view, edges) {
  const step = panStep(view);
  let to = pan + dir * step;
  if (edges?.length) {
    const hit = dir === 1 ? edges.filter((e2) => e2 > pan && e2 <= pan + step) : edges.filter((e2) => e2 < pan && e2 >= pan - step);
    if (hit.length) to = dir === 1 ? Math.max(...hit) : Math.min(...hit);
  }
  return clampPan(to, total, view);
}
var DEFAULT_FINE_STEP = 8;
function fineStepPan(pan, dir, total, view, cells2) {
  return clampPan(pan + dir * Math.max(1, Math.round(cells2)), total, view);
}
var ARROW = 3;
var MIN_TRACK = 6;
function barLayout(width2, pan, total, view) {
  const paged = width2 - 4 * ARROW >= MIN_TRACK;
  const side = paged ? 2 * ARROW : ARROW;
  const mid = Math.max(0, width2 - 2 * side);
  let label = `${pan + 1}–${Math.min(total, pan + view)}/${total}`;
  let track = mid - (label.length + 2);
  if (track < MIN_TRACK) {
    label = "";
    track = mid;
  }
  const at2 = (x) => ({ x, y: 0, w: ARROW, h: 1 });
  return {
    ...paged ? { pageLeft: at2(0), pageRight: at2(width2 - ARROW) } : {},
    left: at2(paged ? ARROW : 0),
    right: at2(width2 - side),
    track: { x: side, y: 0, w: Math.max(0, track), h: 1 },
    label
  };
}
function barRow(width2, pan, total, view) {
  const l = barLayout(width2, pan, total, view);
  const canLeft = pan > 0;
  const canRight = pan < total - view;
  const t = thumbCells(l.track.w, pan, total, view);
  const arrow = (glyph, on) => [cell(" "), cell(glyph, on ? "btn" : "text.muted"), cell(" ")];
  const row = [...l.pageLeft ? arrow("«", canLeft) : [], ...arrow("‹", canLeft)];
  for (let i = 0; i < l.track.w; i++) row.push(i >= t.start && i < t.start + t.len ? cell("█", "btn") : cell("░", "text.muted"));
  if (l.label) row.push(cell(" "), ...textCells(l.label, "text.muted"), cell(" "));
  const right = [...arrow("›", canRight), ...l.pageRight ? arrow("»", canRight) : []];
  while (row.length < width2 - right.length) row.push(cell(" "));
  return [...row, ...right].slice(0, width2);
}
var PIN_SHARE = 0.5;
var pinBudget = (view) => Math.floor(view * PIN_SHARE);
var frozenFor = (frozen, view) => frozen > 0 && frozen <= pinBudget(view) ? frozen : 0;
function shiftAnchor(a, dx, frozen) {
  const r = a.rect;
  if (!dx) return;
  if (!frozen) {
    a.rect = { ...r, x: r.x - dx };
    if (a.badge) a.badge = [a.badge[0] - dx, a.badge[1]];
    return;
  }
  if (r.x < frozen) {
    if (r.x + r.w > frozen) a.rect = { ...r, w: r.w - dx };
    return;
  }
  let x = r.x - dx;
  let w = r.w;
  if (x < frozen) {
    w -= frozen - x;
    x = frozen;
  }
  a.rect = { ...r, x, w: Math.max(0, w) };
  if (a.badge) a.badge = a.badge[0] - dx >= frozen && w > 0 ? [a.badge[0] - dx, a.badge[1]] : void 0;
}

// src/blocks/panblock.ts
function panBlock(inner, width2, key, ctx, opts = {}) {
  if (inner.w <= width2) {
    delete ctx.state.pan[key];
    return inner;
  }
  const pan = clampPan(ctx.state.pan[key] ?? 0, inner.w, width2);
  ctx.state.pan[key] = pan;
  const F = frozenFor(opts.frozen ?? 0, width2);
  const rows = inner.rows.map((r) => {
    const full = padRow(r, inner.w);
    const seg2 = full.slice(F + pan, pan + width2);
    if (seg2.length && seg2[0].ch === "") seg2[0] = cell(" ");
    if (seg2.length && pan + width2 < inner.w && seg2[seg2.length - 1].ch !== "" && full[pan + width2]?.ch === "") seg2[seg2.length - 1] = cell(" ");
    return F ? full.slice(0, F).concat(seg2) : seg2;
  });
  const targets2 = inner.targets.map((t) => {
    if (F && t.rect.x < F) return t;
    return { ...t, rect: { ...t.rect, x: t.rect.x - pan }, pan: { key, x: t.rect.x, w: t.rect.w, view: width2, total: inner.w, ...F ? { min: F } : {} } };
  });
  const y = rows.length;
  const bar = barLayout(width2, pan, inner.w, width2);
  const step = ctx.services.settings?.scrollStep ?? DEFAULT_FINE_STEP;
  const scroll = (part2) => ({ key, part: part2, total: inner.w, view: width2, edges: opts.edges, step });
  const part = (id, label, r) => ({ id: `bar:${key}:${id}`, kind: "pan", rect: { x: r.x, y, w: r.w, h: 1 }, label, scroll: scroll(id) });
  if (bar.pageLeft) targets2.push(part("pageleft", "page left", bar.pageLeft));
  targets2.push(part("left", "scroll left", bar.left), part("track", "scroll", bar.track), part("right", "scroll right", bar.right));
  if (bar.pageRight) targets2.push(part("pageright", "page right", bar.pageRight));
  targets2.push({ id: `area:${key}`, kind: "panarea", rect: { x: 0, y: 0, w: width2, h: y + 1 }, label: "", scroll: scroll("track") });
  return { w: width2, rows: [...rows, barRow(width2, pan, inner.w, width2)], targets: targets2 };
}

// src/blocks/code.ts
var KW = {
  python: "def class return if elif else for while in not and or import from as with try except finally raise lambda None True False pass break continue yield async await global nonlocal is del assert".split(" "),
  js: "const let var function return if else for while of in new class extends import export from default async await try catch finally throw switch case break continue typeof instanceof null undefined true false this interface type enum implements public private readonly".split(" "),
  bash: "if then else elif fi for do done while until case esac function in echo export cd sudo set local return exit source".split(" "),
  sql: "select from where join left right inner outer on group by order limit offset insert into values update set delete create table alter drop index and or not null as distinct having union all primary key foreign references default count sum avg min max like in is between exists case when then else end with".split(" "),
  yaml: ["true", "false", "null", "yes", "no"],
  json: ["true", "false", "null"],
  go: "func package import var const type struct interface return if else for range switch case default go defer chan map select break continue nil true false".split(" "),
  rust: "fn let mut pub struct enum impl trait use mod return if else match for while loop in as ref self Self true false const static async await move where type unsafe".split(" ")
};
var ALIAS = { py: "python", python3: "python", javascript: "js", jsx: "js", typescript: "js", ts: "js", tsx: "js", node: "js", sh: "bash", shell: "bash", zsh: "bash", yml: "yaml", golang: "go", rs: "rust", postgresql: "sql", postgres: "sql", mysql: "sql", jsonc: "json" };
var COMMENT = { python: "#", bash: "#", yaml: "#", js: "//", go: "//", rust: "//", sql: "--", json: "" };
function normLang(lang) {
  const l = (lang ?? "").toLowerCase().trim();
  const k = ALIAS[l] ?? l;
  return KW[k] ? k : null;
}
function highlightLine(line, lang) {
  if (!lang) return textCells(line, "code");
  const kw = new Set(KW[lang]);
  const ci = lang === "sql";
  const cm = COMMENT[lang];
  const out = [];
  let i = 0;
  const push = (s, role) => out.push(...textCells(s, role));
  while (i < line.length) {
    const c = line[i];
    if (cm && line.startsWith(cm, i)) {
      push(line.slice(i), "code.com");
      break;
    }
    if (c === '"' || c === "'" || c === "`") {
      let j = i + 1;
      while (j < line.length && line[j] !== c) j += line[j] === "\\" ? 2 : 1;
      const s = line.slice(i, Math.min(j + 1, line.length));
      const next = line.slice(j + 1).trimStart()[0];
      push(s, (lang === "json" || lang === "yaml") && next === ":" ? "code.key" : "code.str");
      i = j + 1;
      continue;
    }
    if (/[0-9]/.test(c) && !/[A-Za-z_]/.test(line[i - 1] ?? "")) {
      const m = /^\d[\d_.]*(e[+-]?\d+)?[a-z]*/i.exec(line.slice(i));
      push(m[0], "code.num");
      i += m[0].length;
      continue;
    }
    if (/[A-Za-z_$]/.test(c)) {
      const m = /^[A-Za-z_$][\w$-]*/.exec(line.slice(i));
      const w = m[0];
      let role = "code";
      if (kw.has(ci ? w.toLowerCase() : w)) role = "code.kw";
      else if (lang === "yaml" && line.slice(i + w.length).startsWith(":")) role = "code.key";
      else if (line[i + w.length] === "(") role = "code.fn";
      else if (/^[A-Z][a-z]/.test(w) && lang !== "bash") role = "code.type";
      else if (lang === "bash" && line[i - 1] === "$") role = "code.fn";
      push(w, role);
      i += w.length;
      continue;
    }
    if (lang === "bash" && c === "$") {
      push("$", "code.fn");
      i++;
      continue;
    }
    push(c, "code");
    i++;
  }
  return out;
}
function codeInner(code, lang, width2) {
  const l = normLang(lang);
  const lines = String(code ?? "").replace(/\t/g, "  ").replace(/\n$/, "").split("\n").slice(0, 200);
  const rows = lines.map((ln) => {
    const tw = textWidth(ln);
    return highlightLine(tw > width2 ? truncateText(ln, width2) : ln, l);
  });
  return fromRows(width2, rows);
}
var longestLine = (code) => Math.max(0, ...String(code ?? "").replace(/\t/g, "  ").replace(/\n$/, "").split("\n").slice(0, 200).map((l) => textWidth(l)));
var MAX_CODE_COLS = 240;
function codeBlock(code, lang, title, width2, copyId, copied, pan) {
  const innerW = Math.max(8, width2 - 4);
  const longest = longestLine(code);
  const inner = pan && longest > innerW ? panBlock(codeInner(code, lang, Math.min(longest, MAX_CODE_COLS)), innerW, pan.key, pan.ctx) : codeInner(code, lang, innerW);
  const label = [title, lang && !title ? lang : title && lang ? lang : ""].filter(Boolean).join(" · ");
  const tagText = copyId ? copied ? "✓ copied" : "[copy]" : void 0;
  const b2 = boxed(inner, { role: "code.border", title: label || void 0, titleRole: "code.title", tag: tagText, tagRole: copied ? "code.copied" : "btn" });
  if (copyId && tagText) {
    const len = textWidth(tagText) + 2;
    const t = { id: copyId, kind: "copy", rect: { x: b2.w - 2 - len, y: 0, w: len, h: 1 }, label: "copy code", copy: code };
    b2.targets.push(t);
  }
  return b2;
}

// src/blocks/notes.ts
var NOTE_LIMITS = { note: 1e3, notes: 20, label: 40, cell: 60, excerpt: 60 };
var NOTEABLE = /* @__PURE__ */ new Set(["Text", "Markdown", "Callout", "CodeBlock", "Faq", "Metric", "Image", "Table", "BarChart", "LineChart", "AreaChart", "PieChart", "RadarChart", "GeoMap", "Dag", "Graph", "Erd", "InfraMap", "SequenceDiagram"]);
var WHOLE_ONLY = /* @__PURE__ */ new Set(["Text", "Markdown", "Callout", "CodeBlock", "Faq", "Metric", "Image"]);
function strip(value, keepNewline = false) {
  const s = value == null ? "" : String(value);
  return s.replace(/\r\n?/g, "\n").replace(/[\p{Cc}\p{Cf}\u2028\u2029]/gu, (ch) => keepNewline && ch === "\n" ? ch : "");
}
function collapse(value) {
  const s = value == null ? "" : String(value);
  return s.replace(new RegExp("\\p{Cf}", "gu"), "").replace(/[^\P{Cc}\t\n\r]/gu, "").replace(/\s+/g, " ").trim();
}
function clip(s, max) {
  const chars = Array.from(s);
  return chars.length <= max ? s : chars.slice(0, Math.max(0, max - 3)).join("").trimEnd() + "...";
}
var neutralize = (s) => s.replace(/(^|\s)@(?=\S)/g, "$1(at)");
function quiet(raw, max) {
  return clip(neutralize(collapse(raw).replace(/`/g, "'").replace(/"/g, "'")), max);
}
var q = (s, max = NOTE_LIMITS.label) => `"${quiet(s, max)}"`;
var b = (s, max = NOTE_LIMITS.label) => `\`${quiet(s, max)}\``;
var firstLine = (s) => collapse(String(s ?? "").split("\n").find((l) => l.trim()) ?? "");
function excerpt(el) {
  const p2 = el.props;
  switch (el.type) {
    case "Text":
    case "Callout":
      return quiet(p2.text, NOTE_LIMITS.excerpt);
    case "Markdown":
      return quiet(String(p2.text ?? "").replace(/^#+\s*/gm, "").split("\n").find((l) => l.trim()) ?? "", NOTE_LIMITS.excerpt);
    case "CodeBlock":
      return quiet(p2.title ?? firstLine(p2.code), NOTE_LIMITS.excerpt);
    case "Faq":
      return quiet(p2.items?.[0]?.props?.question ?? "", NOTE_LIMITS.excerpt);
    case "Metric":
      return quiet(p2.label, NOTE_LIMITS.label);
    case "Image":
      return quiet(p2.alt ?? p2.src, NOTE_LIMITS.excerpt);
    default:
      return p2.title ? quiet(p2.title, NOTE_LIMITS.excerpt) : "";
  }
}
function tableWords(el, key) {
  const rows = el.props.rows ?? [];
  const cols = (el.props.columns ?? []).map(String);
  let m;
  if (m = /^row:(\d+)$/.exec(key)) {
    const first = rows[Number(m[1]) - 1]?.[0];
    return { where: `row ${m[1]}${first !== void 0 ? ` (${q(first, NOTE_LIMITS.cell)})` : ""}`, short: `row ${m[1]}` };
  }
  if (m = /^col:(.*)$/.exec(key)) return { where: `column ${b(m[1])}`, short: `column ${quiet(m[1], 20)}` };
  if (m = /^cell:(\d+)\.(.*)$/.exec(key)) {
    const v = rows[Number(m[1]) - 1]?.[cols.indexOf(m[2])];
    return { where: `row ${m[1]}, column ${b(m[2])}${v !== void 0 ? `, cell ${q(v, NOTE_LIMITS.cell)}` : ""}`, short: `row ${m[1]}, ${quiet(m[2], 20)}` };
  }
  return { where: key, short: key };
}
function itemWords(el, key) {
  if (!key) {
    const x = excerpt(el);
    return { where: x ? `"${x}"` : "", short: x ? `"${clip(x, 24)}"` : "" };
  }
  let m;
  switch (el.type) {
    case "Table":
      return tableWords(el, key);
    case "Dag": {
      const n = el.props.nodes?.find((x) => x.props.id === key);
      const label = n && n.props.label !== key ? ` (${q(n.props.label)})` : "";
      return { where: `node ${b(key)}${label}`, short: `node ${quiet(n?.props.label ?? key, 24)}` };
    }
    case "Graph": {
      const edges = el.props.edges ?? [];
      const at2 = graphEdgeKeys(edges.map((x) => x.props)).indexOf(key);
      if (at2 >= 0) {
        const e2 = edges[at2].props;
        const label = e2.label ? `, ${q(e2.label)}` : "";
        return { where: `edge ${b(e2.from)} > ${b(e2.to)}${label}`, short: `edge ${quiet(`${e2.from}>${e2.to}`, 30)}` };
      }
      const n = el.props.nodes?.find((x) => x.props.id === key);
      const name = n && n.props.label && n.props.label !== key ? ` (${q(n.props.label)})` : "";
      return { where: `node ${b(key)}${name}`, short: `node ${quiet(n?.props.label || key, 24)}` };
    }
    case "Erd":
      return key.includes(".") ? { where: `column ${b(key)}`, short: `column ${quiet(key, 30)}` } : { where: `table ${b(key)}`, short: `table ${quiet(key, 24)}` };
    case "InfraMap":
      if (m = /^zone:(.*)$/.exec(key)) return { where: `zone ${q(m[1])}`, short: `zone ${quiet(m[1], 24)}` };
      if (key.includes(">")) {
        const [from, to] = key.split(">");
        return { where: `link ${b(from)} -> ${b(to)}`, short: `link ${quiet(key, 30)}` };
      }
      return { where: `node ${b(key)}`, short: `node ${quiet(key, 24)}` };
    case "SequenceDiagram": {
      const isPart = el.props.participants?.some((x) => x.props.id === key);
      return { where: `${isPart ? "participant" : "message"} ${b(key)}`, short: `${isPart ? "participant" : "message"} ${quiet(key, 24)}` };
    }
    case "GeoMap":
      if (key.includes(">")) {
        const [from, to] = key.split(">");
        return { where: `link ${q(from)} -> ${q(to)}`, short: `link ${quiet(key, 30)}` };
      }
      return { where: `pin ${q(key)}`, short: `pin ${quiet(key, 24)}` };
    case "BarChart":
      return { where: `bar ${q(key)}`, short: `bar ${quiet(key, 24)}` };
    case "PieChart": {
      const labels = el.props.labels ?? [];
      const v = el.props.values?.[labels.indexOf(key)];
      return { where: `slice ${q(key)}${v !== void 0 ? ` (value ${v})` : ""}`, short: `slice ${quiet(key, 24)}` };
    }
    case "LineChart":
    case "AreaChart":
    case "RadarChart":
      if (m = /^series:(.*)$/.exec(key)) return { where: `series ${q(m[1])}`, short: `series ${quiet(m[1], 24)}` };
      return el.type === "RadarChart" ? { where: `axis ${q(key)}`, short: `axis ${quiet(key, 24)}` } : { where: `point ${q(key)}`, short: `point ${quiet(key, 24)}` };
  }
  return { where: key, short: key };
}
function itemInfo(el, key, path, tabs2, parentKey) {
  const w = itemWords(el, key);
  const tab = tabs2.length ? tabs2.map((t) => quiet(t, 30)).join(" > ") : void 0;
  return {
    host: path,
    type: el.type,
    name: el.name,
    key,
    where: w.where,
    short: [el.type, w.short].filter(Boolean).join(" > "),
    line: el.line,
    ...tab ? { tab } : {},
    ...parentKey !== void 0 ? { parent: `item:${path}:${parentKey}` } : {}
  };
}
var itemId = (path, key) => `item:${path}:${key}`;
function parentKeyOf(type, key) {
  if (type === "Table") {
    const m = /^cell:(\d+)\./.exec(key);
    if (m) return `row:${m[1]}`;
  }
  if (type === "Erd" && key.includes(".")) return key.split(".")[0];
  return "";
}
function widgetTitle(root2) {
  let found = "";
  const walk = (el) => {
    if (!el || found) return;
    if (el.type === "Text" && (el.props.variant === "title" || el.props.variant === "heading")) found = String(el.props.text ?? "");
    else if (typeof el.props.title === "string" && el.props.title) found = el.props.title;
    if (found) return;
    for (const v of Object.values(el.props ?? {})) for (const x of Array.isArray(v) ? v : [v]) if (x && typeof x === "object" && "type" in x && "props" in x) walk(x);
  };
  walk(root2);
  return quiet(found, 60);
}
function describeNote(n) {
  const who = n.info.name ? b(n.info.name) : `the ${n.info.type}${n.info.line ? ` at line ${n.info.line}` : ""}`;
  const where = n.info.where ? ` > ${n.info.where}` : "";
  const tab = n.info.tab ? ` [tab "${n.info.tab}"]` : "";
  return `${who} (${n.info.type})${tab}${where}`;
}
var ROLE_PIN = "note.pin";
function isBlank(c) {
  return !!c && c.ch === " " && c.role === "";
}
function placePin(block2, t, n) {
  const digits = String(n);
  const w = digits.length;
  const r = t.rect;
  const put = (x, y) => {
    const row2 = block2.rows[y];
    if (!row2 || x < 0 || x + w > row2.length) return false;
    for (let i = 0; i < w; i++) row2[x + i] = cell(digits[i], ROLE_PIN);
    return true;
  };
  const row = block2.rows[r.y];
  if (!row) return false;
  if (r.h >= 2) {
    for (let x = r.x + 2; x + w < r.x + r.w - 1; x++) {
      let ok = true;
      for (let i = 0; i < w + 1; i++) {
        const c = row[x + i];
        if (!c || !(c.ch === "─" || c.ch === "╌")) ok = false;
      }
      if (ok) return put(x, r.y);
    }
  }
  if (r.x - w >= 0 && Array.from({ length: w }, (_, i) => row[r.x - w + i]).every(isBlank)) return put(r.x - w, r.y);
  let xe = Math.min(block2.w, r.x + r.w) - 1;
  while (xe >= r.x && isBlank(row[xe])) xe--;
  const after = xe + 1 + (row[xe + 1]?.ch === "◆" ? 2 : 0);
  if (after + w <= block2.w && Array.from({ length: w }, (_, i) => row[after + i]).every(isBlank)) return put(after, r.y);
  return false;
}
function decorateNotes(block2, state2, width2) {
  if (!state2.notes.length) return block2;
  state2.notes.forEach((n, i) => {
    const t = block2.targets.find((x) => x.id === n.itemId);
    if (t) placePin(block2, t, i + 1);
  });
  const iw = Math.max(20, width2 - 4);
  const rows = [];
  const targets2 = [];
  state2.notes.forEach((n, i) => {
    const head = [...textCells(`${i + 1}`, ROLE_PIN), cell(" "), ...textCells(truncateText(describeNote(n).replace(/`/g, ""), iw - 4), "notes.where")];
    const body = wrapText(n.text.replace(/\n/g, " ¶ "), iw - 3, "notes.text").slice(0, 2);
    const y0 = rows.length;
    rows.push(head, ...body.map((l) => [cell(" "), cell(" "), cell(" "), ...l]));
    targets2.push({ id: `note:${n.id}`, kind: "note", rect: { x: 0, y: y0, w: iw, h: 1 + body.length }, label: `note ${i + 1}`, noteId: n.id });
  });
  const addLabel = `[ Add ${state2.notes.length} note${state2.notes.length === 1 ? "" : "s"} to your message ]`;
  const clearLabel = "[ Clear ]";
  const btn = [...textCells(addLabel, "btn"), cell(" "), cell(" "), ...textCells(clearLabel, "btn")];
  targets2.push({ id: "noteadd", kind: "noteadd", rect: { x: 0, y: rows.length, w: textWidth(addLabel), h: 1 }, label: addLabel });
  targets2.push({ id: "noteclear", kind: "noteclear", rect: { x: textWidth(addLabel) + 2, y: rows.length, w: textWidth(clearLabel), h: 1 }, label: clearLabel });
  rows.push(btn);
  const tray = boxed(fromRows(iw, rows, targets2), { role: "notes.border", title: `Notes (${state2.notes.length})`, titleRole: "notes.title" });
  const out = vstack([block2, tray], 0, Math.max(block2.w, tray.w));
  return out;
}

// src/blocks/choice.ts
var NO_ANSWER = "(no answer)";
var BLANK = { picks: [], other: false, text: "" };
var cur = (a, c) => a[c.key] ?? BLANK;
var word = (raw, max) => clip(neutralize(collapse(raw)), max);
function makeChoice(props) {
  const options = (Array.isArray(props?.options) ? props.options : []).map((o) => word(o, LIMITS.option));
  const question = word(props?.question, LIMITS.question);
  const multiple = props?.multiple === true;
  const other = props?.other !== false;
  return { question, options, multiple, other, key: JSON.stringify([question, options, multiple, other]) };
}
function collectChoices(root2) {
  const out = [];
  const keys = /* @__PURE__ */ new Set();
  const seen = /* @__PURE__ */ new Set();
  const walk = (x) => {
    if (!x || typeof x !== "object" || seen.has(x)) return;
    seen.add(x);
    if (Array.isArray(x)) return x.forEach(walk);
    const el = x;
    if (el.type === "Choice") {
      const c = makeChoice(el.props);
      if (!keys.has(c.key)) {
        keys.add(c.key);
        out.push(c);
      }
      return;
    }
    if (el.props && typeof el.props === "object") for (const v of Object.values(el.props)) walk(v);
  };
  walk(root2);
  return out;
}
function tidyOther(raw) {
  return strip(raw == null ? "" : String(raw).replace(/\t/g, " "), true).split("\n").map((l) => l.replace(/[ \t]+$/g, "")).join("\n").replace(/\n{3,}/g, "\n\n").trim();
}
function cleanOther(raw) {
  return Array.from(tidyOther(raw)).slice(0, LIMITS.other).join("");
}
function toggleOption(a, c, i) {
  if (!Number.isInteger(i) || i < 0 || i >= c.options.length) return a;
  const now = cur(a, c);
  let next;
  if (c.multiple) next = { ...now, picks: now.picks.includes(i) ? now.picks.filter((x) => x !== i) : [...now.picks, i].sort((x, y) => x - y) };
  else next = now.picks.length === 1 && now.picks[0] === i ? { ...now, picks: [] } : { ...now, picks: [i], other: false };
  return { ...a, [c.key]: next };
}
var otherOf = (c, a) => c.other && a.other ? cleanOther(a.text) : "";
function isAnswered(c, a) {
  const now = cur(a, c);
  return now.picks.some((i) => i >= 0 && i < c.options.length) || otherOf(c, now) !== "";
}
function progress(cs, a) {
  return { answered: cs.filter((c) => isAnswered(c, a)).length, total: cs.length };
}
function answerWords(c, a) {
  const now = cur(a, c);
  const parts = now.picks.filter((i) => i >= 0 && i < c.options.length).map((i) => c.options[i]);
  const text2 = otherOf(c, now);
  if (text2) parts.push("other: " + text2.split("\n").join("\n   "));
  return parts.join("; ");
}
var SLASH_COMMAND = /^\/[^\s/]*(?:\s|$)/;
var runsAsCommand = (text2) => SLASH_COMMAND.test(String(text2).trim());
function buildMessage(cs, a, title) {
  if (cs.length === 1 && !cs[0].multiple) {
    const c = cs[0];
    const now = cur(a, c);
    if (now.picks.length === 1 && c.options[now.picks[0]] !== void 0 && !otherOf(c, now)) {
      const line = `${c.question} — ${c.options[now.picks[0]]}`;
      if (!runsAsCommand(line)) return line;
    }
  }
  const name = title ? quiet(title, 60) : "";
  const head = name ? `Answers to the questions in widget \`${name}\` (${cs.length}):` : `Answers to the questions in this widget (${cs.length}):`;
  const lines = cs.map((c, i) => `${i + 1}. ${c.question}
   ${answerWords(c, a) || NO_ANSWER}`);
  return `${head}

${lines.join("\n")}`;
}

// src/blocks/table.ts
var NUMERIC = /^[-+]?[\d.,]+\s*(%|ms|s|kb|mb|gb|tb|x)?$/i;
function tableBlock(columns, rows, width2, opts = {}) {
  const n = Math.max(1, columns.length);
  const str = (v) => String(v ?? "").replace(/\s+/g, " ").trim();
  const data0 = rows.map((r) => columns.map((_, i) => str(r[i] ?? "")));
  const heads0 = columns.map(str);
  const numeric0 = heads0.map((_, i) => data0.length > 0 && data0.every((r) => r[i] === "" || NUMERIC.test(r[i])));
  const nat = heads0.map((h, i) => Math.max(textWidth(h), ...data0.map((r) => textWidth(r[i])), 1));
  const avail = Math.max(n, width2 - (3 * n + 1));
  const sum = (a) => a.reduce((x2, y) => x2 + y, 0);
  const minCol = opts.minCol ?? 3;
  const floors = nat.map((x2) => Math.min(x2, minCol));
  let w = nat.slice();
  let order = heads0.map((_, i) => i);
  let frozen = 0;
  if (sum(w) > avail) {
    if (sum(floors) <= avail || opts.minCol === void 0) {
      let total2 = sum(w);
      while (total2 > avail) {
        let k = -1;
        for (let i = 0; i < n; i++) if (w[i] > floors[i] && (k < 0 || w[i] > w[k])) k = i;
        if (k < 0) break;
        w[k]--;
        total2--;
      }
    } else {
      w = nat.slice();
      const budget = pinBudget(width2);
      const chosen = [];
      let used = 1;
      for (const i of opts.pin ?? []) {
        if (!Number.isInteger(i) || i < 0 || i >= n || chosen.includes(i)) continue;
        if (used + w[i] + 3 > budget) continue;
        used += w[i] + 3;
        chosen.push(i);
      }
      if (chosen.length && chosen.length < n) {
        chosen.sort((a, b2) => a - b2);
        order = [...chosen, ...order.filter((i) => !chosen.includes(i))];
        frozen = used;
      }
    }
  }
  const by = (a) => order.map((i) => a[i]);
  const heads = by(heads0);
  const data = data0.map(by);
  const numeric = by(numeric0);
  w = by(w);
  const total = w.reduce((a, b2) => a + b2, 0) + 3 * n + 1;
  const line = (l, m, r) => {
    const out2 = [cell(l, "table.border")];
    w.forEach((cw, i) => {
      for (let k = 0; k < cw + 2; k++) out2.push(cell("─", "table.border"));
      out2.push(cell(i === n - 1 ? r : m, "table.border"));
    });
    return out2;
  };
  const rowCells = (vals, role, align) => {
    const out2 = [cell("│", "table.border")];
    vals.forEach((v, i) => {
      const t = truncateText(v, w[i]);
      const tw = textWidth(t);
      const pad = w[i] - tw;
      out2.push(cell(" "));
      if (align[i]) for (let k = 0; k < pad; k++) out2.push(cell(" "));
      out2.push(...textCells(t, role));
      if (!align[i]) for (let k = 0; k < pad; k++) out2.push(cell(" "));
      out2.push(cell(" "), cell("│", "table.border"));
    });
    return out2;
  };
  const out = [line("┌", "┬", "┐")];
  out.push(rowCells(heads, "table.head", heads.map(() => false)));
  out.push(line("├", "┼", "┤"));
  data.forEach((r) => out.push(rowCells(r, "", numeric)));
  out.push(line("└", "┴", "┘"));
  const colX = [];
  let x = 1;
  w.forEach((cw) => {
    colX.push(x + 1);
    x += cw + 3;
  });
  const anchors = {
    cols: w.map((cw, i) => ({ x: colX[i], y: 1, w: cw, h: 1 })),
    rows: data.map((_, ri) => ({ x: 0, y: 3 + ri, w: total, h: 1 })),
    cells: data.map((_, ri) => w.map((cw, i) => ({ x: colX[i], y: 3 + ri, w: cw, h: 1 })))
  };
  return {
    block: fromRows(total, out.map((r) => padRow(r, total))),
    anchors,
    edges: colX.map((x2) => x2 - 2),
    frozen,
    order,
    cut: data.map((r) => r.map((v, i) => textWidth(v) > w[i])),
    headCut: heads.map((h, i) => textWidth(h) > w[i])
  };
}
function tablePan(t, width2) {
  const F = frozenFor(t.frozen, width2);
  return { edges: F ? [0, ...t.edges.map((e2) => e2 - F).filter((e2) => e2 > 0)] : t.edges, frozen: t.frozen };
}
function pinIndexes(pin, columns) {
  if (!Array.isArray(pin)) return void 0;
  const norm = (v) => String(v ?? "").replace(/\s+/g, " ").trim();
  const heads = columns.map(norm);
  return pin.map((name) => heads.indexOf(norm(name))).filter((i) => i >= 0);
}
function cutCells(t, columns, rows) {
  const out = [];
  const head = columns.map((c) => String(c ?? ""));
  t.headCut.forEach((cut, ci) => {
    if (cut) out.push({ key: `col:${head[t.order[ci]]}`, rect: t.anchors.cols[ci], full: head[t.order[ci]].trim(), label: `column ${head[t.order[ci]].replace(/\s+/g, " ").trim()}` });
  });
  t.cut.forEach(
    (row, ri) => row.forEach((cut, ci) => {
      const col = t.order[ci];
      if (cut) out.push({ key: `cell:${ri + 1}.${head[col]}`, rect: t.anchors.cells[ri][ci], full: String(rows[ri]?.[col] ?? "").trim(), label: `${head[col].replace(/\s+/g, " ").trim()}, row ${ri + 1}` });
    })
  );
  return out;
}

// src/blocks/markdown.ts
function inline(src, base = "") {
  const runs = [];
  const re = /(\*\*|__)(.+?)\1|(\*|_)([^*_\s][^*_]*?)\3|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)|~~(.+?)~~/;
  let rest = src;
  while (rest) {
    const m = re.exec(rest);
    if (!m) {
      runs.push({ t: rest, role: base });
      break;
    }
    if (m.index > 0) runs.push({ t: rest.slice(0, m.index), role: base });
    if (m[2] !== void 0) runs.push({ t: m[2], role: "md.bold" });
    else if (m[4] !== void 0) runs.push({ t: m[4], role: "md.italic" });
    else if (m[5] !== void 0) runs.push({ t: m[5], role: "md.code" });
    else if (m[6] !== void 0) runs.push({ t: m[6], role: "md.link" }, { t: ` (${m[7]})`, role: "md.url" });
    else if (m[8] !== void 0) runs.push({ t: m[8], role: "md.strike" });
    rest = rest.slice(m.index + m[0].length);
  }
  return runs;
}
var isSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l) && l.includes("-");
var cells = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
function markdownBlock(src, width2, ctx, path = "") {
  const lines = String(src ?? "").replace(/\r/g, "").split("\n");
  const blocks = [];
  let i = 0;
  let pictures = 0;
  let wide = 0;
  const para = [];
  const flush = () => {
    if (!para.length) return;
    blocks.push(fromRows(width2, wrapRuns(inline(para.join(" ")), width2)));
    para.length = 0;
  };
  while (i < lines.length) {
    const ln = lines[i];
    const fence = /^\s*```\s*([\w+-]*)\s*$/.exec(ln);
    if (fence) {
      flush();
      const body = [];
      i++;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) body.push(lines[i++]);
      i++;
      blocks.push(codeBlock(body.join("\n"), fence[1] || void 0, void 0, width2, null, false, ctx ? { ctx, key: `pan:${path}.w${wide++}` } : void 0));
      continue;
    }
    const pic = ctx ? imageLine(ln) : null;
    if (pic && ctx) {
      flush();
      const el = { type: "Image", props: { src: pic.src, alt: pic.alt || void 0, caption: pic.caption }, line: 0 };
      blocks.push(image(el, width2, `${path}.m${pictures++}`, ctx).block);
      i++;
      continue;
    }
    const h = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(ln);
    if (h) {
      flush();
      const lvl = Math.min(3, h[1].length);
      blocks.push(fromRows(width2, wrapRuns(inline(h[2], `md.h${lvl}`), width2)));
      i++;
      continue;
    }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(ln)) {
      flush();
      blocks.push(fromRows(width2, [Array.from({ length: width2 }, () => cell("─", "md.hr"))]));
      i++;
      continue;
    }
    if (/^\s*>/.test(ln)) {
      flush();
      const q2 = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q2.push(lines[i++].replace(/^\s*>\s?/, ""));
      const inner = markdownBlock(q2.join("\n"), Math.max(4, width2 - 2));
      blocks.push(fromRows(width2, inner.rows.map((r) => [cell("▎", "md.quoteBar"), cell(" "), ...r.map((c) => c.role ? c : cell(c.ch, "md.quote"))])));
      continue;
    }
    if (ln.includes("|") && i + 1 < lines.length && isSep(lines[i + 1])) {
      flush();
      const head = cells(ln);
      i += 2;
      const body = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) body.push(cells(lines[i++]));
      if (ctx) {
        const t = tableBlock(head, body, width2, { minCol: ctx.services.settings?.tableMinCol ?? 12 });
        const id = `${path}.w${wide++}`;
        const shown = panBlock(t.block, width2, `pan:${id}`, ctx, tablePan(t, width2));
        const anchors = new Map(cutCells(t, head, body).map((c) => [c.key, { rect: c.rect, full: c.full, label: c.label }]));
        blocks.push(anchors.size ? withTips({ type: "MarkdownTable", props: {}, line: 0 }, shown, anchors, id, ctx, width2) : shown);
      } else blocks.push(tableBlock(head, body, width2).block);
      continue;
    }
    const li = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(ln);
    if (li) {
      flush();
      const items = [];
      while (i < lines.length) {
        const m = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(lines[i]);
        if (!m) break;
        const indent = Math.min(6, Math.floor(m[1].replace(/\t/g, "  ").length / 2) * 2);
        const bullet = /\d/.test(m[2]) ? m[2] : "•";
        const bw = textWidth(bullet) + 1;
        const body = wrapRuns(inline(m[3]), Math.max(4, width2 - indent - bw));
        const rows = body.map((r, k) => [...Array.from({ length: indent }, () => cell(" ")), ...k === 0 ? [...textCells(bullet, "md.bullet"), cell(" ")] : Array.from({ length: bw }, () => cell(" ")), ...r]);
        items.push(fromRows(width2, rows));
        i++;
      }
      blocks.push(vstack(items, 0, width2));
      continue;
    }
    if (!ln.trim()) {
      flush();
      i++;
      continue;
    }
    para.push(ln.trim());
    i++;
  }
  flush();
  const out = vstack(blocks, 1, width2);
  return { ...out, rows: out.rows.map((r) => padRow(r, width2)) };
}

// src/blocks/core.ts
var ROW_GAP = { none: 0, xs: 0, s: 0, m: 1, l: 1, xl: 2 };
var COL_GAP = { none: 0, xs: 1, s: 1, m: 2, l: 3, xl: 4 };
function natural(el) {
  const p2 = el.props;
  switch (el.type) {
    case "Button":
      return textWidth(String(p2.label ?? "")) + 4;
    case "Metric":
      return Math.max(16, textWidth(String(p2.label ?? "")) + 4, textWidth(String(p2.value ?? "")) + 4, textWidth(String(p2.delta ?? "")) + 4);
    case "Text":
      return Math.min(60, textWidth(String(p2.text ?? "")));
    default:
      return null;
  }
}
function stack(el, width2, ctx, path) {
  const kids2 = el.props.children ?? [];
  const dir = el.props.direction ?? "column";
  const gapTok = el.props.gap ?? "m";
  if (dir === "column") {
    const blocks = kids2.map((k, i) => ctx.render(k, width2, `${path}.${i}`));
    return vstack(blocks, ROW_GAP[gapTok] ?? 1, width2);
  }
  const gap = COL_GAP[gapTok] ?? 2;
  const nat = kids2.map(natural);
  const lines = [];
  const fixedRow = nat.length > 1 && nat.every((n) => n !== null);
  const overflows = fixedRow && nat.reduce((a, n) => a + (n ?? 0), 0) + gap * (nat.length - 1) > width2;
  if (el.props.wrap || overflows) {
    let cur2 = [];
    let used = 0;
    const share = Math.max(14, Math.floor((width2 - 2 * gap) / 3));
    kids2.forEach((_, i) => {
      const w = Math.min(width2, nat[i] ?? share);
      if (cur2.length && used + gap + w > width2) {
        lines.push(cur2);
        cur2 = [];
        used = 0;
      }
      used += (cur2.length ? gap : 0) + w;
      cur2.push(i);
    });
    if (cur2.length) lines.push(cur2);
  } else lines.push(kids2.map((_, i) => i));
  const rendered = lines.map((idxs) => {
    const n = idxs.length;
    const fixed = idxs.reduce((a, i) => a + (nat[i] ?? 0), 0);
    const flex = idxs.filter((i) => nat[i] === null);
    const room = width2 - gap * (n - 1) - fixed;
    const flexW = flex.length ? Math.max(8, Math.floor(room / flex.length)) : 0;
    let widths = idxs.map((i) => nat[i] ?? flexW);
    let total = widths.reduce((a, b2) => a + b2, 0) + gap * (n - 1);
    while (total > width2 && Math.max(...widths) > 6) {
      const k = widths.indexOf(Math.max(...widths));
      widths[k]--;
      total--;
    }
    widths = widths.map((w) => Math.max(1, w));
    const blocks = idxs.map((i, k) => ctx.render(kids2[i], widths[k], `${path}.${i}`));
    return hstack(blocks, gap);
  });
  const out = vstack(rendered, 0, width2);
  return { ...out, rows: out.rows.map((r) => padRow(r, width2)) };
}
function text(el, width2) {
  const v = String(el.props.text ?? "");
  const role = { title: "text.title", heading: "text.heading", muted: "text.muted", code: "text.code" }[el.props.variant] ?? "";
  return fromRows(width2, wrapText(v, width2, role));
}
function card(el, width2, ctx, path) {
  const inner = stack({ type: "Stack", props: { children: el.props.children ?? [], gap: "m" }, line: el.line }, Math.max(4, width2 - 4), ctx, path);
  return boxed(inner, { role: "card", title: el.props.title, titleRole: "card.title" });
}
var CALLOUT_ICON = { info: "◉", success: "✓", warn: "⚠", error: "✗" };
function callout(el, width2) {
  const tone = el.props.tone ?? "info";
  const inner = fromRows(
    Math.max(4, width2 - 6),
    wrapText(String(el.props.text ?? ""), Math.max(4, width2 - 6), "")
  );
  const body = fromRows(inner.w + 2, inner.rows.map((r, i) => [i === 0 ? cell(CALLOUT_ICON[tone], `callout.${tone}`) : cell(" "), cell(" "), ...r]));
  return boxed(body, { role: `callout.${tone}` });
}
function metric(el, width2, path) {
  const p2 = el.props;
  const w = Math.max(10, width2);
  const rows = [textCells(truncateText(String(p2.label), w - 4), "metric.label"), textCells(truncateText(String(p2.value), w - 4), "metric.value")];
  if (p2.delta) rows.push(textCells(truncateText(String(p2.delta), w - 4), `metric.${p2.tone ?? "neutral"}`));
  const block2 = boxed(fromRows(w - 4, rows), { role: "tile" });
  void path;
  return { block: block2, anchors: /* @__PURE__ */ new Map([[String(p2.label), { rect: { x: 0, y: 0, w: block2.w, h: block2.rows.length } }]]) };
}
function button(el, width2, path) {
  const p2 = el.props;
  const label = String(p2.label ?? "");
  const steps = p2.action?.steps ?? [];
  const say = steps.find((s) => s.name === "ToAssistant");
  const url = steps.find((s) => s.name === "OpenUrl");
  const send = say ? String(say.args[0]) : url ? void 0 : label;
  const shown = truncateText(label, Math.max(1, width2 - 4));
  const cells2 = [cell("[", "btn"), cell(" ", "btn"), ...textCells(shown, "btn"), cell(" ", "btn"), cell("]", "btn")];
  const t = { id: `btn:${path}`, kind: "button", rect: { x: 0, y: 0, w: cells2.length, h: 1 }, label, send, openUrl: url ? String(url.args[0]) : void 0 };
  return fromRows(Math.max(cells2.length, 1), [cells2], [t]);
}
var SEND = "[ Send answers ]";
var CLEAR = "[ Clear ]";
function choice(el, width2, ctx, path) {
  const c = makeChoice(el.props);
  const ans = ctx.state.answers[c.key];
  const locked = ctx.state.sent;
  const head = wrapRuns([{ t: c.question, role: "choice.q" }], width2);
  const tag = [textCells(c.multiple ? "Choose all that apply" : "Choose one", "choice.tag")];
  const hint = el.props.hint ? wrapText(String(el.props.hint), width2, "text.muted") : [];
  const rows = [...head, ...tag, ...hint];
  const targets2 = [];
  const row = (on, label, index) => {
    const role = on ? "choice.picked" : locked ? "choice.locked" : "choice";
    const mark = c.multiple ? on ? "[✓]" : "[ ]" : on ? "●" : "○";
    const indent = textWidth(mark) + 1;
    const lines = wrapText(label, Math.max(4, width2 - indent), role);
    const y = rows.length;
    lines.forEach((l, k) => rows.push(k === 0 ? [...textCells(mark, role), cell(" ", role), ...l] : [...Array.from({ length: indent }, () => cell(" ")), ...l]));
    if (!locked) targets2.push({ id: `choice:${path}:${index}`, kind: "choice", rect: { x: 0, y, w: width2, h: lines.length }, label, choice: { of: c, index } });
  };
  c.options.forEach((o, i) => row(!!ans?.picks.includes(i), o, i));
  if (c.other) {
    const typed = ans?.other ? cleanOther(ans.text) : "";
    row(typed !== "", "Other...", "other");
    if (typed) {
      const room = Math.max(4, width2 - 4);
      const lines = wrapText(typed.replace(/\n/g, " ¶ "), room, "choice.other");
      const shown = lines.slice(0, 2);
      if (lines.length > 2) shown[1] = textCells(truncateText(shown[1].map((x) => x.ch).join("") + "…", room), "choice.other");
      for (const l of shown) rows.push([cell(" "), cell(" "), cell(" "), cell(" "), ...l]);
    }
  }
  return fromRows(width2, rows, targets2);
}
function answerBar(choices, state2, title, width2) {
  if (state2.sent) return fromRows(width2, [state2.sending ? textCells("Sending to the agent…", "text.muted") : textCells("Sent to the agent.", "choice.sent")]);
  const { answered, total } = progress(choices, state2.answers);
  const staged = Object.values(state2.answers).some((a) => a.picks.length > 0 || a.other);
  const count = textCells(`${answered} of ${total} answered`, "text.muted");
  const sendW = textWidth(SEND);
  const clearW = textWidth(CLEAR);
  const send = textCells(SEND, answered > 0 ? "btn" : "choice.locked");
  const clear = textCells(CLEAR, staged ? "btn" : "choice.locked");
  const gap = [cell(" "), cell(" ")];
  const rows = [];
  let sendAt;
  let clearAt;
  if (count.length + 2 + sendW + 2 + clearW <= width2) {
    rows.push([...count, ...gap, ...send, ...gap, ...clear]);
    sendAt = { x: count.length + 2, y: 0 };
    clearAt = { x: count.length + 2 + sendW + 2, y: 0 };
  } else if (sendW + 2 + clearW <= width2) {
    rows.push(count, [...send, ...gap, ...clear]);
    sendAt = { x: 0, y: 1 };
    clearAt = { x: sendW + 2, y: 1 };
  } else {
    rows.push(count, send, clear);
    sendAt = { x: 0, y: 1 };
    clearAt = { x: 0, y: 2 };
  }
  const targets2 = [];
  if (answered > 0) targets2.push({ id: "send", kind: "send", rect: { ...sendAt, w: sendW, h: 1 }, label: "Send answers", bar: { choices, title } });
  if (staged) targets2.push({ id: "clear", kind: "clear", rect: { ...clearAt, w: clearW, h: 1 }, label: "Clear" });
  return fromRows(width2, rows, targets2);
}
function tabs(el, width2, ctx, path) {
  const items = el.props.items ?? [];
  if (!items.length) return blank(width2, 0);
  const sel = Math.min(Math.max(0, ctx.state.tab[path] ?? 0), items.length - 1);
  const labels = items.map((it) => truncateText(String(it.props.label ?? ""), Math.max(1, width2 - 4)));
  const lines = [];
  let cur2 = [];
  let used = 0;
  labels.forEach((lab, i) => {
    const w = textWidth(lab) + 4;
    if (cur2.length && used + w > width2) {
      lines.push(cur2);
      cur2 = [];
      used = 0;
    }
    used += w;
    cur2.push(i);
  });
  if (cur2.length) lines.push(cur2);
  const rows = [];
  const targets2 = [];
  lines.forEach((idxs, k) => {
    const l0 = [];
    const l1 = [];
    const l2 = [];
    idxs.forEach((i) => {
      const lab = labels[i];
      const iw = textWidth(lab) + 2;
      const on = i === sel;
      const role = on ? "tab.on" : "tab.off";
      const x0 = l1.length;
      if (on) {
        l0.push(cell("╭", role), ...Array.from({ length: iw }, () => cell("─", role)), cell("╮", role));
        l1.push(cell("│", role), cell(" ", role), ...textCells(lab, "tab.label"), cell(" ", role), cell("│", role));
        l2.push(cell("╯", role), ...Array.from({ length: iw }, () => cell(" ")), cell("╰", role));
      } else {
        l0.push(...Array.from({ length: iw + 2 }, () => cell(" ")));
        l1.push(cell(" "), cell(" "), ...textCells(lab, role), cell(" "), cell(" "));
        l2.push(...Array.from({ length: iw + 2 }, () => cell("─", "tab.rule")));
      }
      targets2.push({ id: `tab:${path}:${i}`, kind: "tab", rect: { x: x0, y: 3 * k + 1, w: iw + 2, h: 1 }, label: String(items[i].props.label ?? "") });
    });
    while (l2.length < width2) l2.push(cell("─", "tab.rule"));
    rows.push(l0, l1, l2);
  });
  const strip2 = fromRows(width2, rows, targets2);
  ctx.tabs.push(String(items[sel].props.label ?? ""));
  let content;
  try {
    content = stack({ type: "Stack", props: { children: items[sel].props.content ?? [], gap: "m" }, line: el.line }, width2, ctx, `${path}.t${sel}`);
  } finally {
    ctx.tabs.pop();
  }
  return vstack([strip2, vstack([blank(width2, 0), content], 0, width2)], 0, width2);
}
function faq(el, width2, ctx, path) {
  const items = el.props.items ?? [];
  const out = [];
  items.forEach((it, i) => {
    const id = `faq:${path}:${i}`;
    if (ctx.state.faq[id] === void 0) ctx.state.faq[id] = !!el.props.firstOpen && i === 0;
    const open = ctx.state.faq[id];
    const qRows = wrapRuns([{ t: String(it.props.question ?? ""), role: "faq.q" }], width2 - 2);
    const head = fromRows(
      width2,
      qRows.map((r, k) => [cell(k === 0 ? open ? "▾" : "▸" : " ", "faq.mark"), cell(" "), ...r]),
      [{ id, kind: "faq", rect: { x: 0, y: 0, w: width2, h: qRows.length }, label: String(it.props.question ?? "") }]
    );
    if (!open) {
      out.push(head);
      return;
    }
    const ans = markdownBlock(String(it.props.answer ?? ""), Math.max(4, width2 - 2), ctx, `${path}.a${i}`);
    const body = fromRows(width2, ans.rows.map((r) => [cell(" "), cell(" "), ...r]), shiftTargets(ans.targets, 2, 0));
    out.push(vstack([head, body], 0, width2));
  });
  return vstack(out, 0, width2);
}
function image(el, width2, path, ctx) {
  const p2 = el.props;
  const src = String(p2.src ?? "");
  const svc = ctx.services.images;
  const name = src.startsWith("data:") ? "inline image" : src.split(/[\\/]/).pop() || src;
  const alt = String(p2.alt ?? name);
  const placed = svc?.place(src, Math.min(Math.max(8, width2 - 2), 64), 22) ?? null;
  let block2;
  if (placed) {
    const area = blank(placed.cols, placed.rows);
    const say = (y, text2) => {
      if (y < 0 || y >= placed.rows || placed.cols < 8) return;
      const cells2 = textCells(truncateText(text2, placed.cols - 2), "text.muted");
      area.rows[y] = padRow([...Array.from({ length: Math.max(0, Math.floor((placed.cols - cells2.length) / 2)) }, () => cell(" ")), ...cells2], placed.cols);
    };
    const mid = Math.floor((placed.rows - 1) / 2);
    say(placed.rows >= 4 ? mid - 1 : mid, svc ? svc.describe(src) : name);
    if (placed.rows >= 4) say(mid + 1, "no picture? terminal can't show it");
    area.targets.push({ id: `image:${path}`, kind: "image", rect: { x: 0, y: 0, w: placed.cols, h: placed.rows }, label: `${alt}`, image: { key: placed.key, cols: placed.cols, rows: placed.rows } });
    const cap = p2.caption ? fromRows(placed.cols, wrapText(String(p2.caption), placed.cols, "text.muted")) : null;
    block2 = boxed(cap ? vstack([area, cap], 0, placed.cols) : area, { role: "image.border", title: alt, titleRole: "image.alt", padX: 0 });
  } else {
    const facts = svc ? svc.describe(src) : name;
    const lines = [textCells(`▒ ${alt}`, "image.alt"), textCells(truncateText(facts, Math.max(4, width2 - 6)), "text.muted")];
    if (p2.caption) lines.push(textCells(truncateText(String(p2.caption), Math.max(4, width2 - 6)), "text.muted"));
    block2 = boxed(fromRows(Math.max(8, Math.min(width2 - 4, Math.max(...lines.map((l) => l.length)) + 1)), lines), { role: "image.border", dashed: true });
    block2.targets.push({ id: `image:${path}`, kind: "image", rect: { x: 0, y: 0, w: block2.w, h: block2.rows.length }, label: alt });
  }
  const frame = { x: 0, y: 0, w: block2.w, h: block2.rows.length };
  const self = block2.targets.find((t) => t.kind === "image");
  return { block: block2, anchors: /* @__PURE__ */ new Map([["image", { rect: frame, targetId: self?.id }]]) };
}
var BADGE = "◆";
var isBlank2 = (c) => !!c && c.ch === " " && c.role === "";
var isDash = (c) => !!c && (c.ch === "─" || c.ch === "╌") && /^(box|zone|card|tile|image|code|seq\.head|tip)/.test(c.role);
function placeBadge(block2, a, tone) {
  const put = (x, y) => {
    const row2 = block2.rows[y];
    if (!row2 || x < 0 || x >= row2.length) return false;
    row2[x] = cell(BADGE, `note.${tone}`);
    return true;
  };
  if (a.badge) {
    const c = block2.rows[a.badge[1]]?.[a.badge[0]];
    if (a.badgeForce || isBlank2(c) || isDash(c)) return put(a.badge[0], a.badge[1]);
  }
  const r = a.rect;
  const row = block2.rows[r.y];
  if (!row) return false;
  const x0 = Math.max(0, r.x);
  let xe = Math.min(block2.w, row.length, r.x + r.w) - 1;
  if (xe < x0) return false;
  while (xe >= x0 && isBlank2(row[xe])) xe--;
  if (xe < x0) return r.w > 0 && put(x0, r.y);
  if (/[╮┐]/.test(row[xe].ch) && isDash(row[xe - 1])) return put(xe - 1, r.y);
  if (xe + 1 < block2.w && isBlank2(row[xe + 1])) return put(xe + 1, r.y);
  if (x0 - 1 >= 0 && isBlank2(row[x0 - 1])) return put(x0 - 1, r.y);
  return false;
}
function tipPanel(label, tip, width2) {
  const iw = Math.max(8, width2 - 4);
  const parts = [];
  if (tip.hint) parts.push(fromRows(iw, wrapText(tip.hint, iw, "tip.hint")));
  if (tip.detail) parts.push(markdownBlock(tip.detail, iw));
  if (tip.code) parts.push(codeInner(tip.code, tip.language, iw));
  if (tip.link) parts.push(fromRows(iw, [textCells(truncateText(`↗ ${tip.linkLabel ?? tip.link}${tip.linkLabel ? ` — ${tip.link}` : ""}`, iw), "md.link")]));
  if (tip.full !== void 0) {
    const body = wrapText(tip.full, iw, "");
    parts.push(parts.length ? vstack([fromRows(iw, [textCells("the whole cell", "tip.hint")]), fromRows(iw, body)], 0, iw) : fromRows(iw, body));
  }
  const inner = vstack(parts.length ? parts : [fromRows(iw, [textCells(label, "tip.hint")])], 1, iw);
  return boxed(inner, { role: `tip.${tip.tone ?? "info"}`, title: label });
}
function registerItems(el, block2, anchors, path, ctx) {
  if (!NOTEABLE.has(el.type) || WHOLE_ONLY.has(el.type)) return;
  for (const [key, a] of anchors) {
    const r = a.rect;
    if (!key || r.w <= 0 || r.h <= 0 || r.x + r.w <= 0 || r.x >= block2.w) continue;
    const info = itemInfo(el, key, path, ctx.tabs, parentKeyOf(el.type, key));
    block2.targets.push({ id: itemId(path, key), kind: "item", rect: { ...r }, label: info.short, item: info, ...a.cells ? { cells: a.cells } : {} });
  }
}
function addWholeItem(el, block2, path, ctx) {
  if (!NOTEABLE.has(el.type) || !block2.rows.length) return;
  const info = itemInfo(el, "", path, ctx.tabs);
  block2.targets.push({ id: itemId(path, ""), kind: "item", rect: { x: 0, y: 0, w: block2.w, h: block2.rows.length }, label: info.short || el.type, item: info });
}
function withTips(el, block2, anchors, path, ctx, avail = block2.w) {
  registerItems(el, block2, anchors, path, ctx);
  const tips2 = el.props.tooltips ?? [];
  let panel = null;
  const panelWidth = () => Math.min(Math.max(avail, 20), Math.max(block2.w, 44));
  const tipped = /* @__PURE__ */ new Set();
  for (const t of tips2) {
    const key = String(t.props.target ?? "");
    const a = anchors.get(key);
    if (!a) {
      ctx.warnings.push(`${el.type}: tooltip target "${key}" does not match anything in the component`);
      continue;
    }
    tipped.add(key);
    const tip = { hint: t.props.hint, detail: t.props.detail, code: t.props.code, language: t.props.language, tone: t.props.tone, link: t.props.link, linkLabel: t.props.linkLabel, ...a.full !== void 0 ? { full: a.full } : {} };
    const existing = a.targetId ? block2.targets.find((x) => x.id === a.targetId) : void 0;
    const id = existing ? existing.id : `tip:${path}:${key}`;
    if (existing) existing.tip = tip;
    else block2.targets.push({ id, kind: "tip", rect: a.rect, label: key, tip, ...a.cells ? { cells: a.cells } : {} });
    placeBadge(block2, a, tip.tone ?? "info");
    if (ctx.state.tip === id && (tip.detail || tip.code || tip.link || tip.full !== void 0)) panel = tipPanel(key, tip, panelWidth());
  }
  for (const [key, a] of anchors) {
    if (a.full === void 0 || tipped.has(key)) continue;
    const id = `tip:${path}:${key}`;
    const tip = { full: a.full };
    block2.targets.push({ id, kind: "tip", rect: a.rect, label: a.label ?? key, tip });
    if (ctx.state.tip === id) panel = tipPanel(a.label ?? key, tip, panelWidth());
  }
  return panel ? vstack([block2, panel], 0, Math.max(block2.w, panel.w)) : block2;
}

// src/diagram/layered.ts
function breakCycles(n, edges) {
  const out = Array.from({ length: n }, () => []);
  const indeg = new Array(n).fill(0);
  edges.forEach((e2, i) => {
    out[e2.a].push(i);
    indeg[e2.b]++;
  });
  const state2 = new Uint8Array(n);
  const rev = new Array(edges.length).fill(false);
  const starts = Array.from({ length: n }, (_, i) => i).sort((x, y) => (indeg[x] === 0 ? 0 : 1) - (indeg[y] === 0 ? 0 : 1) || x - y);
  for (const s of starts) {
    if (state2[s]) continue;
    const stack2 = [{ v: s, i: 0 }];
    state2[s] = 1;
    while (stack2.length) {
      const top = stack2[stack2.length - 1];
      if (top.i < out[top.v].length) {
        const e2 = out[top.v][top.i++];
        const w = edges[e2].b;
        if (state2[w] === 0) {
          state2[w] = 1;
          stack2.push({ v: w, i: 0 });
        } else if (state2[w] === 1) rev[e2] = true;
      } else {
        state2[top.v] = 2;
        stack2.pop();
      }
    }
  }
  return rev;
}
function layerize(n, edgesIn) {
  const rev = breakCycles(n, edgesIn);
  const edges = edgesIn.map((e2, i) => rev[i] ? { a: e2.b, b: e2.a, src: i, rev: true } : { a: e2.a, b: e2.b, src: i, rev: false });
  const outE = Array.from({ length: n }, () => []);
  const indeg = new Array(n).fill(0);
  for (const [i, e2] of edges.entries()) {
    outE[e2.a].push(i);
    indeg[e2.b]++;
  }
  const layer = new Array(n).fill(0);
  const hasPred = indeg.map((d) => d > 0);
  const deg = indeg.slice();
  const queue = [];
  for (let v = 0; v < n; v++) if (deg[v] === 0) queue.push(v);
  for (let qi = 0; qi < queue.length; qi++) {
    const v = queue[qi];
    for (const ei of outE[v]) {
      const w = edges[ei].b;
      layer[w] = Math.max(layer[w], layer[v] + 1);
      if (--deg[w] === 0) queue.push(w);
    }
  }
  for (let v = 0; v < n; v++) {
    if (!hasPred[v] && outE[v].length) layer[v] = Math.min(...outE[v].map((ei) => layer[edges[ei].b])) - 1;
  }
  const used = Array.from(new Set(layer)).sort((x, y) => x - y);
  const remap = new Map(used.map((l, i) => [l, i]));
  for (let v = 0; v < n; v++) layer[v] = remap.get(layer[v]);
  const nLayers = used.length;
  const itemLayer = layer.slice();
  const itemNode = Array.from({ length: n }, (_, i) => i);
  const chains = [];
  const segs = [];
  for (const [ei, e2] of edges.entries()) {
    const chain = [e2.a];
    for (let l = layer[e2.a] + 1; l < layer[e2.b]; l++) {
      itemLayer.push(l);
      itemNode.push(-1);
      chain.push(itemLayer.length - 1);
    }
    chain.push(e2.b);
    chains.push(chain);
    for (let k = 0; k + 1 < chain.length; k++) segs.push({ u: chain[k], v: chain[k + 1], e: ei });
  }
  const N = itemLayer.length;
  const up = Array.from({ length: N }, () => []);
  const down = Array.from({ length: N }, () => []);
  for (const s of segs) {
    down[s.u].push(s.v);
    up[s.v].push(s.u);
  }
  const order = Array.from({ length: nLayers }, () => []);
  const seen = new Uint8Array(N);
  const byLayer = Array.from({ length: N }, (_, i) => i).sort((x, y) => itemLayer[x] - itemLayer[y] || x - y);
  for (const root2 of byLayer) {
    if (seen[root2]) continue;
    const stack2 = [root2];
    while (stack2.length) {
      const v = stack2.pop();
      if (seen[v]) continue;
      seen[v] = 1;
      order[itemLayer[v]].push(v);
      for (let k = down[v].length - 1; k >= 0; k--) stack2.push(down[v][k]);
    }
  }
  const L = { n, edges, nLayers, itemLayer, itemNode, chains, segs, up, down, order };
  minimizeCrossings(L);
  return L;
}
function positions(L) {
  const pos = new Array(L.itemLayer.length).fill(0);
  for (const ord of L.order) ord.forEach((it, i) => pos[it] = i);
  return pos;
}
function crossingsBetween(L, pos, l, segsAt) {
  const m = segsAt.length;
  if (m < 2) return 0;
  const arr = segsAt.map((s) => [pos[s.u], pos[s.v]]).sort((p2, q2) => p2[0] - q2[0] || p2[1] - q2[1]);
  const size2 = L.order[l + 1].length + 2;
  const bit = new Int32Array(size2 + 1);
  let inv = 0;
  let seen = 0;
  for (const [, pv] of arr) {
    let le = 0;
    for (let i = pv + 1; i > 0; i -= i & -i) le += bit[i];
    inv += seen - le;
    for (let i = pv + 1; i <= size2; i += i & -i) bit[i]++;
    seen++;
  }
  return inv;
}
function totalCrossings(L, pos, segsByLayer) {
  let t = 0;
  for (let l = 0; l + 1 < L.nLayers; l++) t += crossingsBetween(L, pos, l, segsByLayer[l]);
  return t;
}
function minimizeCrossings(L) {
  if (L.nLayers < 2) return;
  const segsByLayer = Array.from({ length: L.nLayers - 1 }, () => []);
  for (const s of L.segs) segsByLayer[L.itemLayer[s.u]].push({ u: s.u, v: s.v });
  let pos = positions(L);
  let bestC = totalCrossings(L, pos, segsByLayer);
  let best = L.order.map((o) => o.slice());
  if (bestC === 0) return;
  const reorder = (l, nb) => {
    const ord = L.order[l];
    const key = /* @__PURE__ */ new Map();
    ord.forEach((it, i) => {
      const ns = nb[it];
      key.set(it, ns.length ? ns.reduce((a, j) => a + pos[j], 0) / ns.length : i);
    });
    ord.sort((x, y) => key.get(x) - key.get(y) || pos[x] - pos[y]);
    ord.forEach((it, i) => pos[it] = i);
  };
  const pairCross = (a, b2) => {
    let c = 0;
    for (const ua of L.up[a]) for (const ub of L.up[b2]) if (pos[ua] > pos[ub]) c++;
    for (const da of L.down[a]) for (const db of L.down[b2]) if (pos[da] > pos[db]) c++;
    return c;
  };
  const transpose = () => {
    for (let pass = 0; pass < 8; pass++) {
      let improved = false;
      for (let l = 0; l < L.nLayers; l++) {
        const ord = L.order[l];
        for (let i = 0; i + 1 < ord.length; i++) {
          const a = ord[i];
          const b2 = ord[i + 1];
          if (pairCross(b2, a) < pairCross(a, b2)) {
            ord[i] = b2;
            ord[i + 1] = a;
            pos[a] = i + 1;
            pos[b2] = i;
            improved = true;
          }
        }
      }
      if (!improved) break;
    }
  };
  let stagnant = 0;
  for (let iter = 0; iter < 30 && stagnant < 6 && bestC > 0; iter++) {
    if (iter % 2 === 0) for (let l = 1; l < L.nLayers; l++) reorder(l, L.up);
    else for (let l = L.nLayers - 2; l >= 0; l--) reorder(l, L.down);
    transpose();
    pos = positions(L);
    const c = totalCrossings(L, pos, segsByLayer);
    if (c < bestC) {
      bestC = c;
      best = L.order.map((o) => o.slice());
      stagnant = 0;
    } else stagnant++;
  }
  for (let l = 0; l < L.nLayers; l++) L.order[l] = best[l];
}
function pav(t, w) {
  const sum = [];
  const wsum = [];
  const cnt = [];
  for (let i = 0; i < t.length; i++) {
    sum.push(t[i] * w[i]);
    wsum.push(w[i]);
    cnt.push(1);
    while (sum.length >= 2) {
      const k = sum.length - 1;
      if (sum[k - 1] / wsum[k - 1] <= sum[k] / wsum[k]) break;
      sum[k - 1] += sum[k];
      wsum[k - 1] += wsum[k];
      cnt[k - 1] += cnt[k];
      sum.pop();
      wsum.pop();
      cnt.pop();
    }
  }
  const out = [];
  for (let b2 = 0; b2 < sum.length; b2++) for (let j = 0; j < cnt[b2]; j++) out.push(sum[b2] / wsum[b2]);
  return out;
}
function assignCross(L, cs, gap, weight) {
  const N = L.itemLayer.length;
  const left = new Array(N).fill(0);
  const layerWidth = L.order.map((ord) => ord.reduce((acc, it, i) => acc + cs[it] + (i ? gap(ord[i - 1], it) : 0), 0));
  const maxW = Math.max(0, ...layerWidth);
  for (let l = 0; l < L.nLayers; l++) {
    let x = Math.floor((maxW - layerWidth[l]) / 2);
    L.order[l].forEach((it, i, ord) => {
      if (i) x += gap(ord[i - 1], it);
      left[it] = x;
      x += cs[it];
    });
  }
  const center = (i) => left[i] + (cs[i] - 1) / 2;
  const relayer = (l, useUp, useDown) => {
    const ord = L.order[l];
    const k = ord.length;
    if (!k) return;
    const off = [];
    const t = [];
    const wt = [];
    for (let i = 0; i < k; i++) {
      const it = ord[i];
      off.push(i ? off[i - 1] + cs[ord[i - 1]] + gap(ord[i - 1], it) : 0);
      let sw = 0;
      let sc = 0;
      if (useUp)
        for (const u of L.up[it]) {
          const w = weight(u, it);
          sw += w;
          sc += w * center(u);
        }
      if (useDown)
        for (const d of L.down[it]) {
          const w = weight(it, d);
          sw += w;
          sc += w * center(d);
        }
      const desired = sw > 0 ? sc / sw - (cs[it] - 1) / 2 : left[it];
      t.push(desired - off[i]);
      wt.push(sw > 0 ? sw : 0.01);
    }
    const fit = pav(t, wt);
    for (let i = 0; i < k; i++) left[ord[i]] = fit[i] + off[i];
  };
  for (let r = 0; r < 5; r++) {
    for (let l = 1; l < L.nLayers; l++) relayer(l, true, false);
    for (let l = L.nLayers - 2; l >= 0; l--) relayer(l, false, true);
  }
  for (let r = 0; r < 2; r++) for (let l = 0; l < L.nLayers; l++) relayer(l, true, true);
  for (let l = 0; l < L.nLayers; l++) {
    const ord = L.order[l];
    for (let i = 0; i < ord.length; i++) {
      let v = Math.round(left[ord[i]]);
      if (i) v = Math.max(v, left[ord[i - 1]] + cs[ord[i - 1]] + gap(ord[i - 1], ord[i]));
      left[ord[i]] = v;
    }
  }
  const min = Math.min(...left);
  return left.map((v) => v - min);
}

// src/diagram/loops.ts
function axes(TB) {
  return TB ? { TB, fp: 2, fm: 0, cp: 1, cm: 3 } : { TB, fp: 1, fm: 3, cp: 2, cm: 0 };
}
var f0 = (a, r) => a.TB ? r.y : r.x;
var fLen = (a, r) => a.TB ? r.h : r.w;
var c0 = (a, r) => a.TB ? r.x : r.y;
var cLen = (a, r) => a.TB ? r.w : r.h;
var at = (a, f, c) => a.TB ? { x: c, y: f } : { x: f, y: c };
var portsNeed = (ends, sp) => ends > 0 ? (ends - 1) * sp + 3 : 1;
var selfNeed = (k) => k > 0 ? 2 * k + 3 : 1;
var selfReach = (k) => k > 0 ? 2 + 2 * (k - 1) : 0;
function planBack(ax, sp, rects, back, bodyEnd) {
  if (!back.length) return { plans: [], end: bodyEnd };
  const lo = (e2) => Math.min(f0(ax, rects[e2.a]), f0(ax, rects[e2.b]));
  const hi = (e2) => Math.max(f0(ax, rects[e2.a]) + fLen(ax, rects[e2.a]) - 1, f0(ax, rects[e2.b]) + fLen(ax, rects[e2.b]) - 1);
  const order = back.slice().sort((p2, q2) => hi(p2) - lo(p2) - (hi(q2) - lo(q2)) || p2.index - q2.index);
  const lanes = [];
  const laneOf = /* @__PURE__ */ new Map();
  for (const e2 of order) {
    let k = 0;
    for (; k < lanes.length; k++) if (lanes[k].every(([l, h]) => lo(e2) > h + 1 || hi(e2) < l - 1)) break;
    if (k === lanes.length) lanes.push([]);
    lanes[k].push([lo(e2), hi(e2)]);
    laneOf.set(e2.index, k);
  }
  const widest = lanes.map(() => 0);
  for (const e2 of back) widest[laneOf.get(e2.index)] = Math.max(widest[laneOf.get(e2.index)], e2.label);
  const laneAt = [];
  let c = bodyEnd + 2;
  for (let k = 0; k < lanes.length; k++) {
    laneAt.push(c);
    c += ax.TB ? Math.max(2, widest[k] + 3) : 2;
  }
  const end = ax.TB ? laneAt[laneAt.length - 1] + 2 + widest[widest.length - 1] + 2 : laneAt[laneAt.length - 1] + 3;
  const ends = /* @__PURE__ */ new Map();
  const add = (v, x) => (ends.get(v) ?? ends.set(v, []).get(v)).push(x);
  const mid = (v) => f0(ax, rects[v]) + (fLen(ax, rects[v]) - 1) / 2;
  for (const e2 of back) {
    const lane = laneOf.get(e2.index);
    add(e2.a, { e: e2, at: "a", toward: mid(e2.b) < mid(e2.a) ? -1 : 1, lane });
    add(e2.b, { e: e2, at: "b", toward: mid(e2.a) < mid(e2.b) ? -1 : 1, lane });
  }
  const port = /* @__PURE__ */ new Map();
  for (const [v, list] of ends) {
    list.sort((p2, q2) => (p2.toward !== q2.toward ? p2.toward - q2.toward : p2.toward < 0 ? p2.lane - q2.lane : q2.lane - p2.lane) || p2.e.index - q2.e.index);
    const r = rects[v];
    const span = (list.length - 1) * sp;
    const first = Math.round(f0(ax, r) + (fLen(ax, r) - 1) / 2 - span / 2);
    const lowest = f0(ax, r) + 1;
    const highest = f0(ax, r) + fLen(ax, r) - 2;
    list.forEach((x, i) => port.set(`${x.e.index}${x.at}`, Math.max(lowest, Math.min(highest, first + i * sp))));
  }
  const plans = back.map((e2) => ({ index: e2.index, a: e2.a, b: e2.b, lane: laneOf.get(e2.index), lc: laneAt[laneOf.get(e2.index)], fa: port.get(`${e2.index}a`), fb: port.get(`${e2.index}b`) }));
  return { plans, end };
}
function backPath(ax, rects, p2) {
  const out = [];
  const push = (f, c, dir) => out.push({ ...at(ax, f, c), dir });
  const a = rects[p2.a];
  const b2 = rects[p2.b];
  for (let c = c0(ax, a) + cLen(ax, a); c <= p2.lc; c++) push(p2.fa, c, ax.cp);
  if (p2.fb < p2.fa) for (let f = p2.fa - 1; f >= p2.fb; f--) push(f, p2.lc, ax.fm);
  else for (let f = p2.fa + 1; f <= p2.fb; f++) push(f, p2.lc, ax.fp);
  for (let c = p2.lc - 1; c >= c0(ax, b2) + cLen(ax, b2); c--) push(p2.fb, c, ax.cm);
  return out;
}
function selfPath(ax, r, j, k) {
  const out = [];
  const push = (f, c, dir) => out.push({ ...at(ax, f, c), dir });
  const fa = f0(ax, r) + 1 + j;
  const fb = f0(ax, r) + fLen(ax, r) - 2 - j;
  const reach = 2 + 2 * (k - 1 - j);
  const edge = c0(ax, r);
  for (let c = edge - 1; c >= edge - reach; c--) push(fa, c, ax.cm);
  for (let f = fa + 1; f <= fb; f++) push(f, edge - reach, ax.fp);
  for (let c = edge - reach + 1; c <= edge - 1; c++) push(fb, c, ax.cp);
  return out;
}

// src/diagram/router.ts
var DX = [0, 1, 0, -1];
var DY = [-1, 0, 1, 0];
var OPP = [2, 3, 0, 1];
var ZONE = -2;
var tuning = { guardScale: 8, budget: 2e6 };
var work = { left: Infinity, spent: 0 };
function budgeted(layout3) {
  work.left = tuning.budget;
  work.spent = 0;
  try {
    return layout3();
  } finally {
    work.left = Infinity;
  }
}
var STEP = 10;
var TURN = 12;
var CROSS = 30;
var CROSS_ZONE = 4;
var ADJ = 3;
var OVER = 400;
var Heap = class {
  f = [];
  v = [];
  get size() {
    return this.f.length;
  }
  push(f, v) {
    const F = this.f;
    const V = this.v;
    let i = F.length;
    F.push(f);
    V.push(v);
    while (i > 0) {
      const p2 = i - 1 >> 1;
      if (F[p2] <= f) break;
      F[i] = F[p2];
      V[i] = V[p2];
      i = p2;
    }
    F[i] = f;
    V[i] = v;
  }
  pop() {
    const F = this.f;
    const V = this.v;
    const top = V[0];
    const lf = F.pop();
    const lv = V.pop();
    const n = F.length;
    if (n > 0) {
      let i = 0;
      for (; ; ) {
        let c = 2 * i + 1;
        if (c >= n) break;
        if (c + 1 < n && F[c + 1] < F[c]) c++;
        if (F[c] >= lf) break;
        F[i] = F[c];
        V[i] = V[c];
        i = c;
      }
      F[i] = lf;
      V[i] = lv;
    }
    return top;
  }
};
var Router = class {
  W;
  H;
  solid;
  vOwn;
  hOwn;
  full;
  /** cells next to a box side belong to that box: only its own edges may use them */
  portNode;
  curFrom = -1;
  curTo = -1;
  gen = 0;
  /** the net being routed: its own reserved cells count as free */
  cur = -2;
  stamp;
  best;
  prev;
  constructor(W, H) {
    this.W = W;
    this.H = H;
    this.solid = new Uint8Array(W * H);
    this.vOwn = new Int32Array(W * H).fill(-1);
    this.hOwn = new Int32Array(W * H).fill(-1);
    this.full = new Int32Array(W * H).fill(-1);
    this.portNode = new Int32Array(W * H).fill(-1);
    this.stamp = new Int32Array(W * H * 4);
    this.best = new Int32Array(W * H * 4);
    this.prev = new Int32Array(W * H * 4);
  }
  addSolid(r, id = -1) {
    for (let y = r.y; y < r.y + r.h; y++) for (let x = r.x; x < r.x + r.w; x++) if (x >= 0 && y >= 0 && x < this.W && y < this.H) this.solid[y * this.W + x] = 1;
    if (id < 0) return;
    for (let side = 0; side < 4; side++)
      for (const c of this.sideCells(r, side)) {
        if (c.x < 0 || c.y < 0 || c.x >= this.W || c.y >= this.H) continue;
        const k = c.y * this.W + c.x;
        if (this.portNode[k] === -1) this.portNode[k] = id;
      }
  }
  /** A zone outline: wires may cross it at a right angle but never run along it. */
  addZoneBorder(r) {
    const W = this.W;
    for (let x = r.x; x < r.x + r.w; x++) {
      for (const y of [r.y, r.y + r.h - 1]) {
        if (x < 0 || y < 0 || x >= W || y >= this.H) continue;
        const corner = x === r.x || x === r.x + r.w - 1;
        if (corner) this.full[y * W + x] = ZONE;
        else this.hOwn[y * W + x] = ZONE;
      }
    }
    for (let y = r.y + 1; y < r.y + r.h - 1; y++) {
      for (const x of [r.x, r.x + r.w - 1]) {
        if (x < 0 || y < 0 || x >= W || y >= this.H) continue;
        this.vOwn[y * W + x] = ZONE;
      }
    }
  }
  cellFree(x, y) {
    if (x < 0 || y < 0 || x >= this.W || y >= this.H) return false;
    const c = y * this.W + x;
    const k = this.cur;
    return !this.solid[c] && (this.vOwn[c] === -1 || this.vOwn[c] === k) && (this.hOwn[c] === -1 || this.hOwn[c] === k) && (this.full[c] === -1 || this.full[c] === k);
  }
  adjacency(x, y, fromX, fromY) {
    let n = 0;
    for (let d = 0; d < 4; d++) {
      const ax = x + DX[d];
      const ay = y + DY[d];
      if (ax === fromX && ay === fromY) continue;
      if (ax < 0 || ay < 0 || ax >= this.W || ay >= this.H) continue;
      const c = ay * this.W + ax;
      const k = this.cur;
      const o = this.vOwn[c] > -1 && this.vOwn[c] !== k || this.hOwn[c] > -1 && this.hOwn[c] !== k || this.full[c] > -1 && this.full[c] !== k;
      if (o) n++;
    }
    return n;
  }
  sideCells(r, side) {
    const out = [];
    const span = (a, n) => n > 2 ? [a + 1, a + n - 2] : [a, a + n - 1];
    if (side === 0 || side === 2) {
      const y = side === 0 ? r.y - 1 : r.y + r.h;
      const [lo, hi] = span(r.x, r.w);
      for (let x = lo; x <= hi; x++) out.push({ x, y });
    } else {
      const x = side === 1 ? r.x + r.w : r.x - 1;
      const [lo, hi] = span(r.y, r.h);
      for (let y = lo; y <= hi; y++) out.push({ x, y });
    }
    return out;
  }
  search(sources, isTarget, bx0, by0, bx1, by1, relax, straightStart = false) {
    const W = this.W;
    const H = this.H;
    const gen = ++this.gen;
    const heap = new Heap();
    const hOf = (x, y) => (Math.max(0, bx0 - x, x - bx1) + Math.max(0, by0 - y, y - by1)) * STEP;
    for (const s of sources) {
      if (s.x < 0 || s.y < 0 || s.x >= W || s.y >= H || this.solid[s.y * W + s.x]) continue;
      if (s.strict !== false && !relax && !this.cellFree(s.x, s.y)) continue;
      const st = (s.y * W + s.x) * 4 + s.dir;
      if (this.stamp[st] === gen && this.best[st] <= s.cost) continue;
      this.stamp[st] = gen;
      this.best[st] = s.cost;
      this.prev[st] = -1;
      heap.push(s.cost + hOf(s.x, s.y), st);
    }
    let guard = Math.min(W * H * tuning.guardScale, work.left);
    const start = guard;
    while (heap.size > 0 && guard-- > 0) {
      const st = heap.pop();
      const d = st & 3;
      const c = st >> 2;
      const x = c % W;
      const y = (c - x) / W;
      const g = this.best[st];
      if (isTarget(x, y, d) >= 0) {
        work.left -= start - guard;
        work.spent += start - guard;
        const rev = [];
        let cur3 = st;
        while (cur3 !== -1) {
          const cd = cur3 & 3;
          const cc = cur3 >> 2;
          rev.push({ x: cc % W, y: Math.floor(cc / W), dir: cd });
          cur3 = this.prev[cur3];
        }
        return rev.reverse();
      }
      const cur2 = this.cur;
      const O = (v) => v === cur2 ? -1 : v;
      const owned = O(this.vOwn[c]) !== -1 || O(this.hOwn[c]) !== -1;
      const firstCell = straightStart && this.prev[st] === -1;
      for (let k = 0; k < 3; k++) {
        const nd = k === 0 ? d : k === 1 ? d + 1 & 3 : d + 3 & 3;
        if (nd !== d && (owned || firstCell)) continue;
        const nx = x + DX[nd];
        const ny = y + DY[nd];
        if (nx < 0 || ny < 0 || nx >= W || ny >= H) continue;
        const q2 = ny * W + nx;
        if (this.solid[q2]) continue;
        const pn = this.portNode[q2];
        if (pn !== -1 && pn !== this.curFrom && pn !== this.curTo) continue;
        let cost = STEP;
        if (O(this.full[q2]) !== -1) {
          if (!relax || this.full[q2] === ZONE) continue;
          cost += OVER;
        }
        const vertical = nd === 0 || nd === 2;
        const same = O(vertical ? this.vOwn[q2] : this.hOwn[q2]);
        const other = O(vertical ? this.hOwn[q2] : this.vOwn[q2]);
        if (same !== -1) {
          if (!relax || same === ZONE) continue;
          cost += OVER;
        }
        if (other !== -1) cost += other === ZONE ? CROSS_ZONE : CROSS;
        if (nd !== d) cost += TURN;
        cost += ADJ * this.adjacency(nx, ny, x, y);
        const tx = isTarget(nx, ny, nd);
        if (tx > 0) cost += tx;
        const ns = q2 * 4 + nd;
        const ng = g + cost;
        if (this.stamp[ns] === gen && this.best[ns] <= ng) continue;
        this.stamp[ns] = gen;
        this.best[ns] = ng;
        this.prev[ns] = st;
        heap.push(ng + hOf(nx, ny), ns);
      }
    }
    const used = start - Math.max(guard, 0);
    work.left -= used;
    work.spent += used;
    return null;
  }
  /** Route one edge. Does not commit; call `commit` with the result. */
  route(req, relax = false) {
    this.cur = req.id;
    this.curFrom = req.fromId ?? -1;
    this.curTo = req.toId ?? -1;
    const attempt3 = (useWaypoints) => {
      let sources = [];
      for (let side = 0; side < 4; side++) {
        const pen = req.fromPen[side];
        if (pen < 0) continue;
        for (const c of this.sideCells(req.from, side)) sources.push({ x: c.x, y: c.y, dir: side, cost: pen });
      }
      let steps2 = [];
      let portLeg = true;
      const wps = useWaypoints ? req.waypoints : [];
      for (const wp of wps) {
        const path2 = this.search(sources, (x, y, d) => x === wp.x && y === wp.y && d === wp.dir ? 0 : -1, wp.x, wp.y, wp.x, wp.y, relax, portLeg);
        portLeg = false;
        if (!path2) return null;
        steps2 = steps2.length ? steps2.concat(path2.slice(1)) : path2;
        sources = [{ x: wp.x, y: wp.y, dir: wp.dir, cost: 0, strict: false }];
      }
      const tmap = /* @__PURE__ */ new Map();
      for (let side = 0; side < 4; side++) {
        const pen = req.toPen[side];
        if (pen < 0) continue;
        for (const c of this.sideCells(req.to, side)) {
          if (c.x < 0 || c.y < 0 || c.x >= this.W || c.y >= this.H) continue;
          tmap.set(c.y * this.W + c.x, [OPP[side], pen]);
        }
      }
      const t = req.to;
      const path = this.search(
        sources,
        (x, y, d) => {
          const e2 = tmap.get(y * this.W + x);
          return e2 && e2[0] === d && (relax || this.cellFree(x, y)) ? e2[1] : -1;
        },
        t.x - 1,
        t.y - 1,
        t.x + t.w,
        t.y + t.h,
        relax,
        portLeg
      );
      if (!path) return null;
      return steps2.length ? steps2.concat(path.slice(1)) : path;
    };
    let steps = attempt3(true);
    if (!steps && req.waypoints.length) steps = attempt3(false);
    if (!steps) return { id: req.id, steps: [], ok: false, forced: relax };
    return { id: req.id, steps, ok: true, forced: relax };
  }
  /** Reserve straight cells for a net before routing. Others may cross them at a right angle only. */
  reserve(id, cells2, vertical) {
    for (const c of cells2) {
      if (c.x < 0 || c.y < 0 || c.x >= this.W || c.y >= this.H) continue;
      const k = c.y * this.W + c.x;
      if (vertical) this.vOwn[k] = id;
      else this.hOwn[k] = id;
    }
  }
  commit(r) {
    const W = this.W;
    const n = r.steps.length;
    for (let i = 0; i < n; i++) {
      const s = r.steps[i];
      const c = s.y * W + s.x;
      const inD = s.dir;
      const outD = i + 1 < n ? r.steps[i + 1].dir : -1;
      if (i === 0 || i === n - 1 || outD !== inD) this.full[c] = r.id;
      else if (inD === 0 || inD === 2) this.vOwn[c] = r.id;
      else this.hOwn[c] = r.id;
    }
  }
};

// src/diagram/wires.ts
var BIT = [1, 2, 4, 8];
var GLYPH = {
  0: " ",
  1: "│",
  2: "─",
  3: "╰",
  4: "│",
  5: "│",
  6: "╭",
  7: "├",
  8: "─",
  9: "╯",
  10: "─",
  11: "┴",
  12: "╮",
  13: "┤",
  14: "┬",
  15: "┼"
};
var ARROW2 = ["▲", "▶", "▼", "◀"];
var JUNCTION = ["┴", "├", "┬", "┤"];
var ONE_END = ["┬", "┤", "┴", "├"];
var MANY_END = ["V", "<", "Λ", ">"];
function straightCells(w) {
  const out = [];
  const s = w.steps;
  for (let i = 1; i + 1 < s.length; i++) if (s[i].dir === s[i + 1].dir) out.push({ i, horizontal: s[i].dir === 1 || s[i].dir === 3 });
  return out;
}
function drawWires(c, wires, reserved) {
  const W = c.w;
  const mask = new Uint8Array(c.w * c.h);
  const solidN = new Uint8Array(c.w * c.h);
  const dashN = new Uint8Array(c.w * c.h);
  const roleAt = new Array(c.w * c.h).fill("");
  const wireCell = new Uint8Array(c.w * c.h);
  for (const w of wires) {
    const n = w.steps.length;
    for (let i = 0; i < n; i++) {
      const s = w.steps[i];
      if (!c.inb(s.x, s.y)) continue;
      const k = s.y * W + s.x;
      mask[k] |= BIT[OPP[s.dir]];
      if (i + 1 < n) mask[k] |= BIT[w.steps[i + 1].dir];
      if (w.dashed) dashN[k]++;
      else solidN[k]++;
      roleAt[k] = w.role;
      wireCell[k] = 1;
    }
  }
  for (let y = 0; y < c.h; y++) {
    for (let x = 0; x < c.w; x++) {
      const k = y * W + x;
      if (!wireCell[k]) continue;
      let m = mask[k];
      if (c.getRole(x, y).startsWith("zone")) {
        const zc = c.getCh(x, y);
        m |= zc === "│" ? 5 : zc === "─" ? 10 : 0;
      }
      let g = GLYPH[m];
      if (dashN[k] > 0 && solidN[k] === 0) {
        if (m === 5 || m === 1 || m === 4) g = "┆";
        else if (m === 10 || m === 2 || m === 8) g = "┄";
      }
      c.set(x, y, g, roleAt[k]);
    }
  }
  for (const w of wires) {
    const s = w.steps;
    if (!s.length) continue;
    const first = s[0];
    const last = s[s.length - 1];
    const startDirIn = OPP[first.dir];
    const endDirIn = last.dir;
    applyEnd(c, first, startDirIn, w.startMark, w.role, true);
    applyEnd(c, last, endDirIn, w.endMark, w.role, false);
  }
  const footnotes = [];
  const labelCells = /* @__PURE__ */ new Map();
  const taken = /* @__PURE__ */ new Set();
  for (const w of wires) {
    if (!w.label) continue;
    const text2 = w.label;
    const tw = textWidth(text2);
    const placed = placeLabel(c, w, text2, tw, reserved, taken);
    if (placed) labelCells.set(w.id, placed);
    else {
      const idx = footnotes.length + 1;
      const mark = String(idx);
      const cand = straightCells(w);
      const mid = cand.length ? cand[Math.floor(cand.length / 2)] : null;
      if (mid) {
        const st = w.steps[mid.i];
        c.set(st.x, st.y, mark.length === 1 ? mark : mark[0], "elabel");
        labelCells.set(w.id, [[st.x, st.y]]);
        footnotes.push(`${idx} ${text2}`);
      } else footnotes.push(`${w.desc ? w.desc + ": " : ""}${text2}`);
    }
  }
  return { footnotes, labelCells };
}
function applyEnd(c, st, dirIn, mark, role, isStart) {
  const outward = OPP[dirIn];
  if (mark === "none") {
    const bx = st.x + DX[dirIn];
    const by = st.y + DY[dirIn];
    c.set(bx, by, JUNCTION[outward], c.getRole(bx, by) || role);
    return;
  }
  if (mark === "bare") return;
  if (mark === "arrow") {
    c.set(st.x, st.y, ARROW2[dirIn], "arrow");
    return;
  }
  if (mark === "dot") {
    c.set(st.x, st.y, "●", "mark");
    return;
  }
  c.set(st.x, st.y, mark === "one" ? ONE_END[dirIn] : MANY_END[dirIn], "mark");
  void isStart;
  void role;
}
function placeLabel(c, w, text2, tw, reserved, taken) {
  const s = w.steps;
  const contiguous = [];
  let cur2 = null;
  for (let i = 1; i + 1 < s.length; i++) {
    if (s[i].dir !== s[i + 1].dir) {
      cur2 = null;
      continue;
    }
    if (cur2 && cur2.cells[cur2.cells.length - 1] === i - 1) cur2.cells.push(i);
    else {
      cur2 = { cells: [i], horizontal: s[i].dir === 1 || s[i].dir === 3 };
      contiguous.push(cur2);
    }
  }
  const free = (x, y) => c.isBlank(x, y) && !taken.has(y * c.w + x) && !(reserved && reserved(x, y));
  const hor = contiguous.filter((r) => r.horizontal).sort((a, b2) => b2.cells.length - a.cells.length);
  for (const r of hor) {
    if (r.cells.length < tw + 2) continue;
    const xs = r.cells.map((i) => s[i].x).sort((p2, q2) => p2 - q2);
    const x0 = xs[Math.floor((xs.length - tw) / 2)];
    const y = s[r.cells[0]].y;
    const cells2 = [];
    let ok = true;
    for (let k = 0; k < tw; k++) {
      const x = x0 + k;
      const cell2 = c.getCh(x, y);
      if (!"─┄".includes(cell2)) {
        ok = false;
        break;
      }
      cells2.push([x, y]);
    }
    if (!ok) continue;
    c.text(x0, y, text2, "elabel");
    for (const [x, y2] of cells2) taken.add(y2 * c.w + x);
    return cells2;
  }
  if (w.labelSide) {
    const horizontal = w.labelSide === "above" || w.labelSide === "below";
    const runs = (horizontal ? hor : contiguous.filter((r) => !r.horizontal)).slice().sort((a, b2) => b2.cells.length - a.cells.length);
    for (const r of runs) {
      const xs = r.cells.map((i) => s[i]);
      const centre = Math.floor(xs.length / 2);
      for (let k = 0; k < xs.length; k++) {
        const st = xs[Math.max(0, Math.min(xs.length - 1, centre + (k % 2 ? k + 1 >> 1 : -(k >> 1))))];
        const y = horizontal ? st.y + (w.labelSide === "below" ? 1 : -1) : st.y;
        const x0 = horizontal ? st.x - Math.floor(tw / 2) : w.labelSide === "right" ? st.x + 2 : st.x - 1 - tw;
        let ok = true;
        for (let q2 = 0; q2 < tw; q2++) if (!free(x0 + q2, y)) ok = false;
        if (!ok) continue;
        c.text(x0, y, text2, "label.edge");
        const cells2 = [];
        for (let q2 = 0; q2 < tw; q2++) {
          taken.add(y * c.w + x0 + q2);
          cells2.push([x0 + q2, y]);
        }
        return cells2;
      }
    }
  }
  for (const r of hor) {
    if (r.cells.length < Math.min(tw, 4)) continue;
    const mid = s[r.cells[Math.floor(r.cells.length / 2)]];
    const x0 = mid.x - Math.floor(tw / 2);
    for (const dy of [-1, 1]) {
      const y = mid.y + dy;
      let ok = true;
      for (let k = 0; k < tw; k++) if (!free(x0 + k, y)) ok = false;
      if (!ok) continue;
      c.text(x0, y, text2, "label.edge");
      const cells2 = [];
      for (let k = 0; k < tw; k++) {
        taken.add(y * c.w + x0 + k);
        cells2.push([x0 + k, y]);
      }
      return cells2;
    }
  }
  const ver = contiguous.filter((r) => !r.horizontal).sort((a, b2) => b2.cells.length - a.cells.length);
  for (const r of ver) {
    for (const ci of [Math.floor(r.cells.length / 2), 0, r.cells.length - 1]) {
      const st = s[r.cells[ci]];
      for (const side of [1, -1]) {
        const x0 = side === 1 ? st.x + 2 : st.x - 1 - tw;
        let ok = true;
        for (let k = 0; k < tw; k++) if (!free(x0 + k, st.y)) ok = false;
        if (!ok) continue;
        c.text(x0, st.y, text2, "label.edge");
        const cells2 = [];
        for (let k = 0; k < tw; k++) {
          taken.add(st.y * c.w + x0 + k);
          cells2.push([x0 + k, st.y]);
        }
        return cells2;
      }
    }
  }
  const pick = [Math.floor(s.length / 2), ...s.map((_, i) => i)];
  for (const i of pick) {
    const st = s[i];
    if (st === void 0) continue;
    const vertical = st.dir === 0 || st.dir === 2;
    const spots = vertical ? [
      [st.x + 2, st.y],
      [st.x - 1 - tw, st.y]
    ] : [
      [st.x - Math.floor(tw / 2), st.y - 1],
      [st.x - Math.floor(tw / 2), st.y + 1]
    ];
    for (const [x0, y] of spots) {
      let ok = true;
      for (let k = 0; k < tw; k++) if (!free(x0 + k, y)) ok = false;
      if (!ok) continue;
      c.text(x0, y, text2, "label.edge");
      const cells2 = [];
      for (let k = 0; k < tw; k++) {
        taken.add(y * c.w + x0 + k);
        cells2.push([x0 + k, y]);
      }
      return cells2;
    }
  }
  return null;
}

// src/diagram/layeredDiagram.ts
var MARGIN = 3;
function build(spec, dir, spacing, relax, lanePad = 0) {
  const n = spec.nodes.length;
  const TB = dir === "TB";
  const sp = spec.portSpacing ?? 2;
  const self = [];
  const back = [];
  let fwd = spec.edges.map((_, i) => i);
  if (spec.loops) {
    const rest = fwd.filter((i) => spec.edges[i].a !== spec.edges[i].b);
    self.push(...fwd.filter((i) => spec.edges[i].a === spec.edges[i].b));
    const rev = breakCycles(
      n,
      rest.map((i) => ({ a: spec.edges[i].a, b: spec.edges[i].b }))
    );
    back.push(...rest.filter((_, k) => rev[k]));
    fwd = rest.filter((_, k) => !rev[k]);
  }
  const L = layerize(
    n,
    fwd.map((i) => ({ a: spec.edges[i].a, b: spec.edges[i].b }))
  );
  const ax = axes(TB);
  const backEnds = new Array(n).fill(0);
  for (const i of back) {
    backEnds[spec.edges[i].a]++;
    backEnds[spec.edges[i].b]++;
  }
  const selfCount = new Array(n).fill(0);
  const selfLabel = new Array(n).fill(0);
  for (const i of self) {
    const v = spec.edges[i].a;
    selfCount[v]++;
    selfLabel[v] = Math.max(selfLabel[v], spec.edges[i].label ? textWidth(spec.edges[i].label) : 0);
  }
  const selfOut = (v) => selfCount[v] ? selfReach(selfCount[v]) + (selfLabel[v] ? TB ? selfLabel[v] + 1 : 1 : 0) : 0;
  const labelRoom = new Array(n).fill(0);
  if (spec.loops && TB)
    for (const i of fwd) {
      const e2 = spec.edges[i];
      if (e2.label) for (const v of [e2.a, e2.b]) labelRoom[v] = Math.max(labelRoom[v], textWidth(e2.label) + 2);
    }
  const maxSelfOut = Math.max(0, ...Array.from({ length: n }, (_, v) => selfOut(v)));
  const N = L.itemLayer.length;
  const inDeg = new Array(n).fill(0);
  const outDeg = new Array(n).fill(0);
  for (const e2 of L.edges) {
    outDeg[e2.a]++;
    inDeg[e2.b]++;
  }
  const w = new Array(N).fill(1);
  const h = new Array(N).fill(1);
  for (let v = 0; v < n; v++) {
    const k = Math.max(inDeg[v], outDeg[v]);
    const need = k > 0 ? (k - 1) * sp + 3 : 1;
    const flow = Math.max(portsNeed(backEnds[v], sp), selfNeed(selfCount[v]));
    if (spec.nodes[v].fixed) {
      w[v] = spec.nodes[v].baseW;
      h[v] = spec.nodes[v].baseH;
    } else if (TB) {
      w[v] = Math.max(spec.nodes[v].baseW, need);
      h[v] = Math.max(spec.nodes[v].baseH, flow);
    } else {
      w[v] = Math.max(spec.nodes[v].baseW, flow);
      h[v] = Math.max(spec.nodes[v].baseH, need);
    }
  }
  const cs = (i) => TB ? w[i] : h[i];
  const fs = (i) => TB ? h[i] : w[i];
  const csArr = Array.from({ length: N }, (_, i) => cs(i));
  const nodeGap = (TB ? 4 : 2) + spacing;
  const cross = assignCross(
    L,
    csArr,
    (a, b2) => Math.max(a < n && b2 < n ? nodeGap : 2, b2 < n && selfOut(b2) ? selfOut(b2) + 1 : 0, a < n ? labelRoom[a] : 0),
    (u, v) => u >= n && v >= n ? 6 : u >= n || v >= n ? 3 : 1
  );
  const center = (i) => cross[i] + (csArr[i] - 1) / 2;
  const T = new Array(L.nLayers).fill(1);
  for (let i = 0; i < N; i++) T[L.itemLayer[i]] = Math.max(T[L.itemLayer[i]], fs(i));
  const nonStraight = new Array(Math.max(0, L.nLayers - 1)).fill(0);
  {
    const spans = Array.from({ length: Math.max(0, L.nLayers - 1) }, () => []);
    for (const s of L.segs) {
      const a = center(s.u);
      const b2 = center(s.v);
      if (Math.abs(a - b2) > 1) spans[L.itemLayer[s.u]].push([Math.min(a, b2), Math.max(a, b2)]);
    }
    spans.forEach((sp2, l) => {
      const ev = [];
      for (const [lo, hi] of sp2) {
        ev.push([lo, 1]);
        ev.push([hi + 0.5, -1]);
      }
      ev.sort((p2, q2) => p2[0] - q2[0] || p2[1] - q2[1]);
      let cur2 = 0;
      let best = 0;
      for (const [, d] of ev) {
        cur2 += d;
        best = Math.max(best, cur2);
      }
      nonStraight[l] = best;
    });
  }
  const labelNeed = new Array(Math.max(0, L.nLayers - 1)).fill(0);
  for (const [ei, e2] of L.edges.entries()) {
    const lab = spec.edges[fwd[e2.src]].label;
    if (lab) labelNeed[L.itemLayer[L.chains[ei][0]]] = Math.max(labelNeed[L.itemLayer[L.chains[ei][0]]], textWidth(lab));
  }
  const gapFlow = (l) => {
    const ns = nonStraight[l];
    let g = (TB ? 2 : 5) + ns + spacing * 2;
    if (labelNeed[l]) g = Math.max(g, TB ? 3 : labelNeed[l] + 4);
    return g;
  };
  const F = new Array(L.nLayers).fill(0);
  F[0] = MARGIN;
  for (let l = 0; l + 1 < L.nLayers; l++) F[l + 1] = F[l] + T[l] + gapFlow(l);
  const cm = MARGIN + maxSelfOut;
  const rect = [];
  let W = 0;
  let H = 0;
  for (let i = 0; i < N; i++) {
    const l = L.itemLayer[i];
    const off = Math.floor((T[l] - fs(i)) / 2);
    const r = TB ? { x: cm + cross[i], y: F[l] + off, w: w[i], h: h[i] } : { x: F[l] + off, y: cm + cross[i], w: w[i], h: h[i] };
    rect.push(r);
    W = Math.max(W, r.x + r.w);
    H = Math.max(H, r.y + r.h);
  }
  W += MARGIN;
  H += MARGIN;
  const area = rect.slice();
  for (let v = 0; v < n; v++) {
    const fit = spec.nodes[v].fit;
    if (fit) rect[v] = fit(area[v]);
  }
  const real = rect.slice(0, n);
  let lanes = { plans: [], end: 0 };
  if (back.length) {
    const bodyEnd = Math.max(...area.slice(0, n).map((r) => TB ? r.x + r.w : r.y + r.h)) + lanePad;
    const mark = (i) => spec.edges[i].label ? textWidth(spec.edges[i].label) : 0;
    lanes = planBack(ax, sp, real, back.map((i) => ({ index: i, a: spec.edges[i].a, b: spec.edges[i].b, label: mark(i) })), bodyEnd);
    if (TB) W = Math.max(W, lanes.end + MARGIN);
    else {
      H = Math.max(H, lanes.end + MARGIN);
      W = Math.max(W, Math.max(...back.map(mark)) + 2 * MARGIN);
    }
  }
  const omittedLoops = [];
  const router = new Router(W, H);
  for (let v = 0; v < n; v++) {
    router.addSolid(rect[v], v);
    for (const k of spec.nodes[v].keepOut ?? []) router.addSolid({ x: rect[v].x + k.x, y: rect[v].y + k.y, w: k.w, h: k.h });
    for (const row of spec.nodes[v].noPortRows ?? []) {
      router.addSolid({ x: rect[v].x - 1, y: rect[v].y + row, w: 1, h: 1 });
      router.addSolid({ x: rect[v].x + rect[v].w, y: rect[v].y + row, w: 1, h: 1 });
    }
  }
  for (const [ei, chain] of L.chains.entries()) {
    for (let k = 1; k + 1 < chain.length; k++) {
      const it = chain[k];
      const l = L.itemLayer[it];
      const r = rect[it];
      const cells2 = Array.from({ length: T[l] }, (_, d) => TB ? { x: r.x, y: F[l] + d } : { x: F[l] + d, y: r.y });
      router.reserve(ei, cells2, TB);
    }
  }
  const looped = [];
  let loopFailed = 0;
  const clear = (path, a, b2) => path.length > 0 && path.every((st, i) => {
    if (st.x < 0 || st.y < 0 || st.x >= W || st.y >= H) return false;
    const k = st.y * W + st.x;
    const pn = router.portNode[k];
    if (router.solid[k] || pn !== -1 && pn !== a && pn !== b2 || router.full[k] !== -1) return false;
    const out2 = i + 1 < path.length ? path[i + 1].dir : -1;
    if (i === 0 || i === path.length - 1 || out2 !== st.dir) return router.vOwn[k] === -1 && router.hOwn[k] === -1;
    return st.dir === 0 || st.dir === 2 ? router.vOwn[k] === -1 : router.hOwn[k] === -1;
  });
  const commitLoop = (index, kind, steps) => {
    router.commit({ id: L.edges.length + looped.length, steps, ok: true, forced: false });
    looped.push({ index, kind, steps });
  };
  const fromAny = (side, pen) => [0, 1, 2, 3].map((d) => d === side ? pen : -1);
  const findBack = (pl, relaxed) => {
    const a = real[pl.a];
    const b2 = real[pl.b];
    const fm = f0(ax, b2) < f0(ax, a);
    const fa = fm ? f0(ax, a) - 2 : f0(ax, a) + fLen(ax, a) + 1;
    const fb = fm ? f0(ax, b2) + fLen(ax, b2) + 1 : f0(ax, b2) - 2;
    const wps = [];
    if (fm ? fa - 1 > fb + 1 : fa + 1 < fb - 1) {
      const lane = (f, dir2) => TB ? { x: pl.lc, y: f, dir: dir2 } : { x: f, y: pl.lc, dir: dir2 };
      wps.push(lane(fm ? fa - 1 : fa + 1, fm ? ax.fm : ax.fp), lane(fm ? fb + 1 : fb - 1, fm ? ax.fm : ax.fp));
    }
    const r = router.route({ id: L.edges.length + looped.length, from: a, to: b2, fromId: pl.a, toId: pl.b, fromPen: fromAny(ax.cp, 0), toPen: fromAny(ax.cp, 0), waypoints: wps }, relaxed);
    return r.ok ? r.steps : null;
  };
  {
    const seen = new Array(n).fill(0);
    for (const i of self) {
      const v = spec.edges[i].a;
      const j = seen[v]++;
      const steps = selfPath(ax, real[v], j, selfCount[v]);
      if (clear(steps, v, v)) commitLoop(i, "self", steps);
      else if (relax) omittedLoops.push(i);
      else loopFailed++;
    }
  }
  for (const pl of lanes.plans) {
    const manual = backPath(ax, real, pl);
    const steps = clear(manual, pl.a, pl.b) ? manual : findBack(pl, relax);
    if (steps) commitLoop(pl.index, "back", steps);
    else if (relax) omittedLoops.push(pl.index);
    else loopFailed++;
  }
  if (loopFailed) return { failed: loopFailed };
  const fromPen = TB ? [300, 120, 0, 120] : [120, 0, 120, 300];
  const toPen = TB ? [0, 120, 300, 120] : [120, 300, 120, 0];
  const order = L.edges.map((_, i) => i).sort((p2, q2) => {
    const sp1 = L.chains[p2].length;
    const sp2 = L.chains[q2].length;
    return sp2 - sp1 || p2 - q2;
  });
  const routed = /* @__PURE__ */ new Map();
  let failed = 0;
  const forced = 0;
  const omitted = [];
  for (const i of omittedLoops) omitted.push({ from: spec.nodes[spec.edges[i].a].id, to: spec.nodes[spec.edges[i].b].id, label: spec.edges[i].label });
  for (const ei of order) {
    const e2 = L.edges[ei];
    const chain = L.chains[ei];
    const wps = [];
    for (let k = 1; k + 1 < chain.length; k++) {
      const it = chain[k];
      const l = L.itemLayer[it];
      const r2 = rect[it];
      const pts = TB ? [
        { x: r2.x, y: F[l], dir: 2 },
        { x: r2.x, y: F[l] + T[l] - 1, dir: 2 }
      ] : [
        { x: F[l], y: r2.y, dir: 1 },
        { x: F[l] + T[l] - 1, y: r2.y, dir: 1 }
      ];
      for (const p2 of pts) if (!wps.length || wps[wps.length - 1].x !== p2.x || wps[wps.length - 1].y !== p2.y) wps.push(p2);
    }
    const req = { id: ei, from: rect[e2.a], to: rect[e2.b], fromId: e2.a, toId: e2.b, fromPen, toPen, waypoints: wps };
    const r = router.route(req, false);
    if (!r.ok) {
      if (!relax) return { failed: failed + 1 };
      failed++;
      const o = spec.edges[fwd[e2.src]];
      omitted.push({ from: spec.nodes[o.a].id, to: spec.nodes[o.b].id, label: o.label });
      continue;
    }
    router.commit(r);
    routed.set(ei, r);
  }
  const canvas = new Canvas(W, H);
  for (let v = 0; v < n; v++) spec.nodes[v].paint(canvas, rect[v]);
  const wires = [];
  for (const [ei, r] of routed) {
    const e2 = L.edges[ei];
    const o = spec.edges[fwd[e2.src]];
    wires.push({
      id: ei,
      steps: r.steps,
      dashed: !!o.dashed || !!spec.dashReversed && e2.rev,
      startMark: e2.rev ? o.toMark : o.fromMark,
      endMark: e2.rev ? o.fromMark : o.toMark,
      label: o.label,
      desc: `${spec.nodes[o.a].id} -> ${spec.nodes[o.b].id}`,
      role: "wire"
    });
  }
  for (const [k, lp] of looped.entries()) {
    const o = spec.edges[lp.index];
    wires.push({
      id: L.edges.length + k,
      steps: lp.steps,
      dashed: !!o.dashed,
      startMark: o.fromMark,
      endMark: o.toMark,
      label: o.label,
      desc: `${spec.nodes[o.a].id} -> ${spec.nodes[o.b].id}`,
      role: "wire",
      labelSide: lp.kind === "back" ? TB ? "right" : "below" : TB ? "left" : "above"
    });
  }
  const { footnotes, labelCells } = drawWires(canvas, wires, (x, y) => router.solid[y * W + x] === 1);
  let minX = W;
  let minY = H;
  let maxX = -1;
  let maxY = -1;
  for (let y = 0; y < H; y++)
    for (let x = 0; x < W; x++)
      if (canvas.getCh(x, y) !== " " || canvas.getRole(x, y) !== "") {
        minX = Math.min(minX, x);
        maxX = Math.max(maxX, x);
        minY = Math.min(minY, y);
        maxY = Math.max(maxY, y);
      }
  for (const r of area.slice(0, n)) {
    minX = Math.min(minX, r.x);
    minY = Math.min(minY, r.y);
    maxX = Math.max(maxX, r.x + r.w - 1);
    maxY = Math.max(maxY, r.y + r.h - 1);
  }
  if (maxX < 0) {
    minX = minY = 0;
    maxX = maxY = 0;
  }
  const out = new Canvas(maxX - minX + 1, maxY - minY + 1);
  for (let y = 0; y < out.h; y++) for (let x = 0; x < out.w; x++) out.set(x, y, canvas.getCh(x + minX, y + minY), canvas.getRole(x + minX, y + minY));
  const nodes = spec.nodes.map((s, i) => ({
    id: s.id,
    index: i,
    label: s.label,
    status: s.status,
    rect: { x: rect[i].x - minX, y: rect[i].y - minY, w: rect[i].w, h: rect[i].h },
    ...s.fit ? { area: { x: area[i].x - minX, y: area[i].y - minY, w: area[i].w, h: area[i].h } } : {}
  }));
  const edges = [];
  for (const [ei, r] of [...routed.entries()].sort((a, b2) => a[0] - b2[0])) {
    const e2 = L.edges[ei];
    const o = spec.edges[fwd[e2.src]];
    edges.push({
      index: fwd[e2.src],
      from: spec.nodes[o.a].id,
      to: spec.nodes[o.b].id,
      reversed: e2.rev,
      ok: true,
      forced: r.forced,
      label: o.label,
      ...spec.loops ? { kind: "forward" } : {},
      cells: r.steps.map((s) => [s.x - minX, s.y - minY]),
      labelCells: (labelCells.get(ei) ?? []).map(([x, y]) => [x - minX, y - minY])
    });
  }
  for (const [k, lp] of looped.entries()) {
    const o = spec.edges[lp.index];
    edges.push({
      index: lp.index,
      from: spec.nodes[o.a].id,
      to: spec.nodes[o.b].id,
      reversed: lp.kind === "back",
      ok: true,
      forced: false,
      label: o.label,
      kind: lp.kind,
      cells: lp.steps.map((st) => [st.x - minX, st.y - minY]),
      labelCells: (labelCells.get(L.edges.length + k) ?? []).map(([x, y]) => [x - minX, y - minY])
    });
  }
  if (spec.loops) edges.sort((p2, q2) => p2.index - q2.index);
  for (const o of omitted) footnotes.push(`${o.from} -> ${o.to}${o.label ? ` (${o.label})` : ""} (not drawn)`);
  let tight = 0;
  if (spec.loops && TB)
    for (const [ei, cells2] of labelCells) {
      if (ei >= L.edges.length || !cells2.length) continue;
      const own = new Set(routed.get(ei)?.steps.map((st) => st.y * W + st.x));
      const row = cells2[0][1];
      const xs = cells2.map((c) => c[0]);
      for (const x of [Math.min(...xs) - 1, Math.max(...xs) + 1]) if (!canvas.isBlank(x, row) && !own.has(row * W + x)) tight++;
    }
  return { canvas: out, nodes, edges, failed, forced, footnotes, omitted, lost: footnotes.length + tight, lanes: lanes.plans.length > 0 };
}
function layeredDiagram(kind, spec, dir) {
  const place = (lanePad) => {
    for (const spacing of [0, 1, 2, 4, 7]) {
      const r2 = build(spec, dir, spacing, false, lanePad);
      if ("canvas" in r2) return r2;
    }
    const r = build(spec, dir, 4, true, lanePad);
    return "canvas" in r ? r : null;
  };
  let built = place(0);
  if (!built) throw new Error("layeredDiagram: could not place diagram");
  if (spec.loops && dir === "TB" && built.lanes && built.lost > 0) {
    const widest = Math.max(0, ...spec.edges.map((e2) => e2.label && e2.a !== e2.b ? textWidth(e2.label) : 0));
    const wider = place(widest + 2);
    if (wider && wider.lost < built.lost) built = wider;
  }
  return {
    kind,
    direction: dir,
    width: built.canvas.w,
    height: built.canvas.h,
    rows: built.canvas.rows(),
    nodes: built.nodes,
    edges: built.edges,
    warnings: [],
    footnotes: built.footnotes,
    degraded: built.omitted.length > 0,
    overflow: false,
    statuses: [],
    legend: [],
    omitted: built.omitted
  };
}

// src/diagram/dag.ts
var DAG_STATUSES = ["done", "running", "failed", "pending", "skipped"];
var STATUS_ICON = { done: "✓", running: "◔", failed: "✗", pending: "○", skipped: "⊘" };
function normalizeDag(nodesIn, edgesIn) {
  const warnings = [];
  const nodes = [];
  const ids = /* @__PURE__ */ new Map();
  for (const raw of Array.isArray(nodesIn) ? nodesIn : []) {
    const r = raw ?? {};
    const id = typeof r.id === "string" ? r.id : r.id == null ? "" : String(r.id);
    if (!id) {
      warnings.push("a node without an id was skipped");
      continue;
    }
    if (ids.has(id)) {
      warnings.push(`duplicate node id "${id}" ignored`);
      continue;
    }
    let status = null;
    if (r.status != null && r.status !== "") {
      if (DAG_STATUSES.includes(String(r.status))) status = r.status;
      else warnings.push(`unknown status "${r.status}" on "${id}" ignored`);
    }
    ids.set(id, nodes.length);
    nodes.push({ id, label: oneLine(r.label ?? id) || id, status });
  }
  const edges = [];
  const seen = /* @__PURE__ */ new Set();
  const selfLoops = /* @__PURE__ */ new Set();
  for (const raw of Array.isArray(edgesIn) ? edgesIn : []) {
    if (!Array.isArray(raw) || raw.length < 2) {
      warnings.push("an edge that is not a [from, to] pair was skipped");
      continue;
    }
    const a = ids.get(String(raw[0]));
    const b2 = ids.get(String(raw[1]));
    if (a === void 0 || b2 === void 0) {
      warnings.push(`edge ${String(raw[0])} -> ${String(raw[1])} names an unknown node and was skipped`);
      continue;
    }
    if (a === b2) {
      selfLoops.add(a);
      warnings.push(`self loop on "${nodes[a].id}" shown as a marker`);
      continue;
    }
    const key = `${a}>${b2}`;
    if (seen.has(key)) continue;
    seen.add(key);
    edges.push({ a, b: b2 });
  }
  return { nodes, edges, warnings, selfLoops };
}
function paintBox(c, r, role, dashed) {
  const hz = dashed ? "╌" : "─";
  const vt = dashed ? "╎" : "│";
  c.set(r.x, r.y, "╭", role);
  c.set(r.x + r.w - 1, r.y, "╮", role);
  c.set(r.x, r.y + r.h - 1, "╰", role);
  c.set(r.x + r.w - 1, r.y + r.h - 1, "╯", role);
  for (let x = r.x + 1; x < r.x + r.w - 1; x++) {
    c.set(x, r.y, hz, role);
    c.set(x, r.y + r.h - 1, hz, role);
  }
  for (let y = r.y + 1; y < r.y + r.h - 1; y++) {
    c.set(r.x, y, vt, role);
    c.set(r.x + r.w - 1, y, vt, role);
  }
}
function nodeSpec(n, cap, loop) {
  const label = truncateText(n.label, cap);
  const icon = n.status ? STATUS_ICON[n.status] : "";
  const shown = (loop ? "∞ " : "") + label;
  const cw = (icon ? 2 : 0) + textWidth(shown);
  return {
    id: n.id,
    label: n.label,
    status: n.status,
    baseW: cw + 4,
    baseH: 3,
    paint: (c, r) => {
      const role = n.status ? `box.${n.status}` : "box";
      paintBox(c, r, role, n.status === "skipped");
      const y = r.y + Math.floor(r.h / 2);
      const x = r.x + 1 + Math.floor((r.w - 2 - cw) / 2);
      let cx = x;
      if (icon) {
        c.set(cx, y, icon, `icon.${n.status}`);
        cx += 2;
      }
      c.text(cx, y, shown, "label");
    }
  };
}
function attempt(norm, dir, cap) {
  const nodes = norm.nodes.map((n, i) => nodeSpec(n, cap, norm.selfLoops.has(i)));
  const edges = norm.edges.map((e2) => ({ a: e2.a, b: e2.b, fromMark: "none", toMark: "arrow" }));
  return layeredDiagram("dag", { nodes, edges, dashReversed: true }, dir);
}
var CAPS = [28, 20, 14];
function dag(nodesIn, edgesIn, opts = {}) {
  return budgeted(() => dagLayout(nodesIn, edgesIn, opts));
}
function dagLayout(nodesIn, edgesIn, opts) {
  const norm = normalizeDag(nodesIn, edgesIn);
  const maxWidth = Math.max(20, opts.maxWidth ?? 100);
  const maxLabel = Math.max(6, opts.maxLabel ?? 28);
  if (!norm.nodes.length) {
    return { kind: "dag", direction: "LR", width: 0, height: 0, rows: [], nodes: [], edges: [], warnings: [...norm.warnings, "the graph has no nodes"], footnotes: [], degraded: false, overflow: false, statuses: [], legend: [] };
  }
  const dirs = opts.direction === "LR" || opts.direction === "TB" ? [opts.direction] : ["LR", "TB"];
  const longest = Math.max(...norm.nodes.map((n) => textWidth(n.label)));
  let best = null;
  let chosen = null;
  for (const cap of [maxLabel, ...CAPS.filter((c) => c < maxLabel)]) {
    for (const d of dirs) {
      const r = attempt(norm, d, cap);
      if (!best || r.width < best.width) best = r;
      if (r.width <= maxWidth) {
        chosen = r;
        break;
      }
    }
    if (chosen) break;
    if (longest <= cap) break;
  }
  if (!chosen) {
    const cap = maxLabel;
    const tries = dirs.map((d) => attempt(norm, d, cap));
    best = tries.reduce((a, b2) => b2.width < a.width ? b2 : a);
  }
  const res = chosen ?? best;
  res.overflow = !chosen;
  res.warnings = [...norm.warnings];
  if (res.degraded) res.warnings.push("some edges could not be routed cleanly");
  res.statuses = DAG_STATUSES.filter((s) => norm.nodes.some((n) => n.status === s));
  res.legend = res.statuses.map((s) => ({ glyph: STATUS_ICON[s], role: `icon.${s}`, text: s + (s === "skipped" ? " (dashed)" : "") }));
  return res;
}

// src/diagram/erd.ts
var KINDS = ["1:1", "1:N", "N:1", "N:M"];
function endMarks(kind) {
  switch (kind) {
    case "1:1":
      return { from: "one", to: "one" };
    case "N:1":
      return { from: "many", to: "one" };
    case "N:M":
      return { from: "many", to: "many" };
    default:
      return { from: "one", to: "many" };
  }
}
function normalizeErd(entitiesIn, relationsIn) {
  const warnings = [];
  const entities = [];
  const ids = /* @__PURE__ */ new Map();
  for (const raw of Array.isArray(entitiesIn) ? entitiesIn : []) {
    const r = raw ?? {};
    const name = oneLine(r.name ?? "");
    if (!name) {
      warnings.push("an entity without a name was skipped");
      continue;
    }
    if (ids.has(name)) {
      warnings.push(`duplicate entity "${name}" ignored`);
      continue;
    }
    const fields = [];
    for (const f of Array.isArray(r.fields) ? r.fields : []) {
      const words = oneLine(String(f ?? "")).split(" ").filter(Boolean);
      if (!words.length) continue;
      fields.push({ name: words[0], type: words[1] ?? "", flags: words.slice(2).join(" ") });
    }
    ids.set(name, entities.length);
    entities.push({ name, fields });
  }
  const rels = [];
  const seen = /* @__PURE__ */ new Set();
  const selfRefs = /* @__PURE__ */ new Set();
  for (const raw of Array.isArray(relationsIn) ? relationsIn : []) {
    const r = raw ?? {};
    const a = ids.get(String(r.from));
    const b2 = ids.get(String(r.to));
    if (a === void 0 || b2 === void 0) {
      warnings.push(`relation ${String(r.from)} -> ${String(r.to)} names an unknown entity and was skipped`);
      continue;
    }
    let kind = "1:N";
    if (r.kind != null && r.kind !== "") {
      if (KINDS.includes(String(r.kind))) kind = r.kind;
      else warnings.push(`unknown relation kind "${r.kind}" treated as 1:N`);
    }
    const label = r.label ? oneLine(r.label) : void 0;
    if (a === b2) {
      selfRefs.add(a);
      warnings.push(`self relation on "${entities[a].name}" shown as a marker`);
      continue;
    }
    const key = `${a}>${b2}>${kind}>${label ?? ""}`;
    if (seen.has(key)) continue;
    seen.add(key);
    rels.push({ a, b: b2, kind, label });
  }
  return { entities, rels, selfRefs, warnings };
}
function tableSpec(e2, fieldCap, selfRef) {
  const title = (selfRef ? "∞ " : "") + e2.name;
  const rows = e2.fields.map((f) => ({ name: f.name, type: f.type, flags: f.flags }));
  const nw = Math.max(0, ...rows.map((r) => textWidth(r.name)));
  const tw = Math.max(0, ...rows.map((r) => textWidth(r.type)));
  const fw = Math.max(0, ...rows.map((r) => textWidth(r.flags)));
  const rowW = (r) => nw + (tw ? 2 + tw : 0) + (fw ? 2 + fw : 0) + 0 * textWidth(r.name);
  const bodyW = rows.length ? rowW(rows[0]) : 0;
  const inner = Math.min(Math.max(textWidth(title), bodyW), Math.max(fieldCap, textWidth(title)));
  const w = inner + 4;
  const h = rows.length ? 4 + rows.length : 3;
  return {
    id: e2.name,
    label: e2.name,
    status: null,
    baseW: w,
    baseH: h,
    noPortRows: rows.length ? [2] : [],
    paint: (c, r) => {
      paintBox(c, r, "box.erd", false);
      c.text(r.x + 2, r.y + 1, truncateText(title, r.w - 4), "erd.title");
      if (!rows.length) return;
      c.set(r.x, r.y + 2, "├", "box.erd");
      c.set(r.x + r.w - 1, r.y + 2, "┤", "box.erd");
      for (let x = r.x + 1; x < r.x + r.w - 1; x++) c.set(x, r.y + 2, "─", "box.erd");
      rows.forEach((row, i) => {
        const y = r.y + 3 + i;
        const avail = r.w - 4;
        let x = r.x + 2;
        const put = (s, role, width2) => {
          const t = truncateText(s, Math.max(0, avail - (x - (r.x + 2))));
          c.text(x, y, t, role);
          x += width2 + 2;
        };
        put(row.name, /\bPK\b/.test(row.flags) ? "erd.pk" : "erd.field", nw);
        if (tw) put(row.type, "erd.type", tw);
        if (fw) put(row.flags, /\bPK\b|\bFK\b/.test(row.flags) ? "erd.key" : "erd.flag", fw);
      });
    }
  };
}
var CAPS2 = [60, 40, 30];
function erd(entitiesIn, relationsIn, opts = {}) {
  return budgeted(() => erdLayout(entitiesIn, relationsIn, opts));
}
function erdLayout(entitiesIn, relationsIn, opts) {
  const norm = normalizeErd(entitiesIn, relationsIn);
  const maxWidth = Math.max(20, opts.maxWidth ?? 100);
  if (!norm.entities.length) {
    return { kind: "erd", direction: "LR", width: 0, height: 0, rows: [], nodes: [], edges: [], warnings: [...norm.warnings, "the diagram has no entities"], footnotes: [], degraded: false, overflow: false, statuses: [], legend: [] };
  }
  const edges = norm.rels.map((r) => {
    const m = endMarks(r.kind);
    return { a: r.a, b: r.b, label: r.label, fromMark: m.from, toMark: m.to };
  });
  const dirs = opts.direction === "LR" || opts.direction === "TB" ? [opts.direction] : ["LR", "TB"];
  let best = null;
  let chosen = null;
  for (const cap of CAPS2) {
    const nodes = norm.entities.map((e2, i) => tableSpec(e2, cap, norm.selfRefs.has(i)));
    for (const d of dirs) {
      const r = layeredDiagram("erd", { nodes, edges, portSpacing: 4 }, d);
      if (!best || r.width < best.width) best = r;
      if (r.width <= maxWidth) {
        chosen = r;
        break;
      }
    }
    if (chosen) break;
  }
  if (!chosen) {
    const nodes = norm.entities.map((e2, i) => tableSpec(e2, CAPS2[0], norm.selfRefs.has(i)));
    const tries = dirs.map((d) => layeredDiagram("erd", { nodes, edges, portSpacing: 4 }, d));
    best = tries.reduce((a, b2) => b2.width < a.width ? b2 : a);
  }
  const res = chosen ?? best;
  res.overflow = !chosen;
  res.warnings = [...norm.warnings];
  if (res.degraded) res.warnings.push("some relations could not be routed cleanly");
  return res;
}

// src/diagram/graph.ts
var GRAPH_KINDS = ["state", "start", "end"];
var START_GLYPH = "●";
var END_GLYPH = "◉";
function normalizeGraph(nodesIn, edgesIn) {
  const warnings = [];
  const nodes = [];
  const ids = /* @__PURE__ */ new Map();
  for (const raw of Array.isArray(nodesIn) ? nodesIn : []) {
    const r = raw ?? {};
    const id = typeof r.id === "string" ? r.id : r.id == null ? "" : String(r.id);
    if (!id) {
      warnings.push("a node without an id was skipped");
      continue;
    }
    if (ids.has(id)) {
      warnings.push(`duplicate node id "${id}" ignored`);
      continue;
    }
    const kind = GRAPH_KINDS.includes(String(r.kind)) ? r.kind : "state";
    let status = null;
    if (r.status != null && r.status !== "") {
      if (DAG_STATUSES.includes(String(r.status))) status = String(r.status);
      else warnings.push(`unknown status "${r.status}" on "${id}" ignored`);
    }
    ids.set(id, nodes.length);
    nodes.push({ id, label: oneLine(r.label ?? (kind === "state" ? id : "")), kind, status: kind === "state" ? status : null });
  }
  const edges = [];
  const seen = /* @__PURE__ */ new Set();
  for (const raw of Array.isArray(edgesIn) ? edgesIn : []) {
    const r = raw ?? {};
    if (Array.isArray(raw) || typeof raw !== "object") {
      warnings.push("an edge that is not a GraphEdge was skipped");
      continue;
    }
    const a = ids.get(String(r.from));
    const b2 = ids.get(String(r.to));
    if (a === void 0 || b2 === void 0) {
      warnings.push(`edge ${String(r.from)} -> ${String(r.to)} names an unknown node and was skipped`);
      continue;
    }
    if (nodes[b2].kind === "start" || nodes[a].kind === "end") {
      warnings.push(`edge ${nodes[a].id} -> ${nodes[b2].id} enters a start node or leaves an end node and was skipped`);
      continue;
    }
    const label = r.label ? oneLine(r.label) : void 0;
    const dashed = r.style === "dashed";
    const key = `${a}>${b2}>${label ?? ""}`;
    if (seen.has(key)) continue;
    seen.add(key);
    edges.push({ a, b: b2, label, dashed });
  }
  return { nodes, edges, warnings };
}
function dotSpec(n, cap, TB) {
  const start = n.kind === "start";
  const caption = truncateText(n.label, cap);
  const capW = caption ? textWidth(caption) : 0;
  const glyph = start ? START_GLYPH : END_GLYPH;
  const dot = (area) => {
    if (TB) return { x: area.x + Math.floor((area.w - 1) / 2), y: start ? area.y + area.h - 1 : area.y, w: 1, h: 1 };
    return { x: start ? area.x + area.w - 1 : area.x, y: area.y + Math.floor((area.h - 1) / 2), w: 1, h: 1 };
  };
  if (TB) {
    const w2 = Math.max(1, capW);
    const h = caption ? 2 : 1;
    const dx = Math.floor((w2 - capW) / 2) - Math.floor((w2 - 1) / 2);
    return {
      id: n.id,
      label: n.label,
      status: null,
      baseW: w2,
      baseH: h,
      fixed: true,
      fit: dot,
      keepOut: caption ? [{ x: dx, y: start ? -1 : 1, w: capW, h: 1 }] : [],
      paint: (c, r) => {
        c.set(r.x, r.y, glyph, "mark");
        if (caption) c.text(r.x + dx, r.y + (start ? -1 : 1), caption, "label");
      }
    };
  }
  const w = caption ? capW + 2 : 1;
  return {
    id: n.id,
    label: n.label,
    status: null,
    baseW: w,
    baseH: 1,
    fixed: true,
    fit: dot,
    keepOut: caption ? [start ? { x: -(capW + 1), y: 0, w: capW + 1, h: 1 } : { x: 1, y: 0, w: capW + 1, h: 1 }] : [],
    paint: (c, r) => {
      c.set(r.x, r.y, glyph, "mark");
      if (caption) c.text(start ? r.x - 1 - capW : r.x + 2, r.y, caption, "label");
    }
  };
}
var DOT_PORTS = 3;
function build2(norm, dir, cap, ports) {
  const wires = norm.nodes.map(() => 0);
  for (const e2 of norm.edges) {
    if (norm.nodes[e2.a].kind === "start") wires[e2.a]++;
    if (norm.nodes[e2.b].kind === "end") wires[e2.b]++;
  }
  const nodes = norm.nodes.map((n, i) => {
    if (n.kind === "state") return nodeSpec({ id: n.id, label: n.label, status: n.status }, cap, false);
    if (wires[i] > ports) return nodeSpec({ id: n.id, label: `${n.kind === "start" ? START_GLYPH : END_GLYPH} ${n.label}`.trim(), status: null }, cap + 2, false);
    return dotSpec(n, cap, dir === "TB");
  });
  const boxed2 = (v) => norm.nodes[v].kind !== "state" && wires[v] > ports;
  const edges = norm.edges.map((e2) => ({ a: e2.a, b: e2.b, label: e2.label, dashed: e2.dashed, fromMark: norm.nodes[e2.a].kind === "start" && !boxed2(e2.a) ? "bare" : "none", toMark: "arrow" }));
  return layeredDiagram("graph", { nodes, edges, loops: true }, dir);
}
function attempt2(norm, dir, cap) {
  const res = build2(norm, dir, cap, DOT_PORTS);
  if (!res.omitted?.length) return res;
  const boxes = build2(norm, dir, cap, 1);
  return (boxes.omitted?.length ?? 0) < res.omitted.length ? boxes : res;
}
var CAPS3 = [28, 20, 14];
function graph(nodesIn, edgesIn, opts = {}) {
  return budgeted(() => graphLayout(nodesIn, edgesIn, opts));
}
function graphLayout(nodesIn, edgesIn, opts) {
  const norm = normalizeGraph(nodesIn, edgesIn);
  const maxWidth = Math.max(20, opts.maxWidth ?? 100);
  const maxLabel = Math.max(6, opts.maxLabel ?? 28);
  if (!norm.nodes.length) {
    return { kind: "graph", direction: "LR", width: 0, height: 0, rows: [], nodes: [], edges: [], warnings: [...norm.warnings, "the graph has no nodes"], footnotes: [], degraded: false, overflow: false, statuses: [], legend: [] };
  }
  const dirs = opts.direction === "LR" || opts.direction === "TB" ? [opts.direction] : ["LR", "TB"];
  const longest = Math.max(...norm.nodes.map((n) => textWidth(n.label)));
  let best = null;
  let chosen = null;
  for (const cap of [maxLabel, ...CAPS3.filter((c) => c < maxLabel)]) {
    for (const d of dirs) {
      const r = attempt2(norm, d, cap);
      if (!best || r.width < best.width) best = r;
      if (r.width <= maxWidth) {
        chosen = r;
        break;
      }
    }
    if (chosen) break;
    if (longest <= cap) break;
  }
  if (!chosen) {
    const tries = dirs.map((d) => attempt2(norm, d, maxLabel));
    best = tries.reduce((a, b2) => b2.width < a.width ? b2 : a);
  }
  const res = chosen ?? best;
  res.overflow = !chosen;
  res.warnings = [...norm.warnings];
  if (res.degraded) res.warnings.push("some edges could not be routed cleanly");
  res.statuses = DAG_STATUSES.filter((s) => norm.nodes.some((n) => n.status === s));
  res.legend = res.statuses.map((s) => ({ glyph: STATUS_ICON[s], role: `icon.${s}`, text: s + (s === "skipped" ? " (dashed)" : "") }));
  return res;
}

// src/diagram/infra.ts
var INFRA_KINDS = ["client", "gateway", "service", "gpu", "database", "storage", "queue", "cloud"];
var INFRA_STATUSES = ["up", "degraded", "down", "unknown"];
var INFRA_TONES = ["neutral", "info", "good", "warn", "bad"];
var KIND_ICON = { client: "□", gateway: "↔", service: "◇", gpu: "⌸", database: "◎", storage: "⊟", queue: "≡", cloud: "◌" };
var STATUS_GLYPH = { up: "●", degraded: "●", down: "●", unknown: "○" };
function normalizeInfra(zonesIn, linksIn) {
  const warnings = [];
  const zones = [];
  const nodes = [];
  const ids = /* @__PURE__ */ new Map();
  for (const rawZone of Array.isArray(zonesIn) ? zonesIn : []) {
    const z = rawZone ?? {};
    const name = oneLine(z.name ?? "");
    let tone = "neutral";
    if (z.tone != null && z.tone !== "") {
      if (INFRA_TONES.includes(String(z.tone))) tone = String(z.tone);
      else warnings.push(`unknown zone tone "${z.tone}" ignored`);
    }
    const zi = zones.length;
    const zone = { name: name || `zone ${zi + 1}`, tone, nodes: [] };
    for (const rawNode of Array.isArray(z.nodes) ? z.nodes : []) {
      const n = rawNode ?? {};
      const id = n.id == null ? "" : String(n.id);
      if (!id) {
        warnings.push("a node without an id was skipped");
        continue;
      }
      if (ids.has(id)) {
        warnings.push(`duplicate node id "${id}" ignored`);
        continue;
      }
      let kind = null;
      if (n.kind != null && n.kind !== "") {
        if (INFRA_KINDS.includes(String(n.kind))) kind = String(n.kind);
        else warnings.push(`unknown kind "${n.kind}" on "${id}" ignored`);
      }
      let status = null;
      if (n.status != null && n.status !== "") {
        if (INFRA_STATUSES.includes(String(n.status))) status = String(n.status);
        else warnings.push(`unknown status "${n.status}" on "${id}" ignored`);
      }
      ids.set(id, nodes.length);
      zone.nodes.push(nodes.length);
      nodes.push({ id, label: oneLine(n.label ?? id) || id, kind, status, detail: n.detail ? oneLine(n.detail) : "", zone: zi });
    }
    if (!zone.nodes.length) {
      warnings.push(`zone "${zone.name}" has no nodes and was skipped`);
      continue;
    }
    zones.push(zone);
  }
  zones.forEach((z, zi) => z.nodes.forEach((ni) => nodes[ni].zone = zi));
  const links = [];
  const seen = /* @__PURE__ */ new Set();
  for (const raw of Array.isArray(linksIn) ? linksIn : []) {
    const l = raw ?? {};
    const a = ids.get(String(l.from));
    const b2 = ids.get(String(l.to));
    if (a === void 0 || b2 === void 0) {
      warnings.push(`link ${String(l.from)} -> ${String(l.to)} names an unknown node and was skipped`);
      continue;
    }
    if (a === b2) {
      warnings.push(`link from "${nodes[a].id}" to itself was skipped`);
      continue;
    }
    const label = l.label ? oneLine(l.label) : void 0;
    const dashed = l.style === "dashed";
    const key = `${a}>${b2}>${label ?? ""}>${dashed}`;
    if (seen.has(key)) continue;
    seen.add(key);
    links.push({ a, b: b2, label, dashed });
  }
  return { zones, nodes, links, warnings };
}
var MARGIN2 = 3;
function layout(norm, dir, caps, spacing, relax) {
  const TB = dir === "TB";
  const n = norm.nodes.length;
  const shown = norm.nodes.map((nd) => {
    const label = truncateText(nd.label, caps.label);
    const detail = nd.detail ? truncateText(nd.detail, caps.detail) : "";
    const icon = nd.kind ? KIND_ICON[nd.kind] : "";
    const l1 = (icon ? 2 : 0) + textWidth(label) + (nd.status ? 2 : 0);
    const inner = Math.max(l1, textWidth(detail));
    return { label, detail, icon, w: inner + 4, h: detail ? 4 : 3 };
  });
  const nodeW = new Array(n).fill(0);
  const nodeH = new Array(n).fill(0);
  for (const z of norm.zones) {
    const maxW = Math.max(...z.nodes.map((i) => shown[i].w));
    const maxH = Math.max(...z.nodes.map((i) => shown[i].h));
    for (const i of z.nodes) {
      nodeW[i] = TB ? shown[i].w : maxW;
      nodeH[i] = TB ? maxH : shown[i].h;
    }
  }
  const padF = TB ? 2 : 3;
  const padC = TB ? 3 : 2;
  const gapC = (TB ? 4 : 3) + spacing;
  const gapAfter = (zi, k) => {
    const z = norm.zones[zi];
    if (!TB || k + 1 >= z.nodes.length) return gapC;
    const a = z.nodes[k];
    const b2 = z.nodes[k + 1];
    let need = 0;
    for (const l of norm.links) if (l.label && (l.a === a && l.b === b2 || l.a === b2 && l.b === a)) need = Math.max(need, Math.min(textWidth(l.label), caps.link));
    return Math.max(gapC, need ? need + 4 : 0);
  };
  const zoneF = [];
  const zoneC = [];
  norm.zones.forEach((z, zi) => {
    const fs = Math.max(...z.nodes.map((i) => TB ? nodeH[i] : nodeW[i]));
    const cs = z.nodes.reduce((acc, i, k) => acc + (TB ? nodeW[i] : nodeH[i]) + (k ? gapAfter(zi, k - 1) : 0), 0);
    zoneF.push(fs + 2 * padF);
    zoneC.push(cs + 2 * padC);
  });
  norm.zones.forEach((z, zi) => {
    const need = textWidth(z.name) + 6;
    if (TB) zoneC[zi] = Math.max(zoneC[zi], need);
    else zoneF[zi] = Math.max(zoneF[zi], need);
  });
  const labelNeed = norm.zones.map(() => 0);
  for (const l of norm.links) {
    const za = norm.nodes[l.a].zone;
    const zb = norm.nodes[l.b].zone;
    if (l.label && Math.abs(za - zb) === 1) {
      const k = Math.min(za, zb);
      labelNeed[k] = Math.max(labelNeed[k], Math.min(textWidth(l.label), caps.link));
    }
  }
  const chan = (zi) => TB ? 5 + spacing * 2 : 5 + Math.max(0, labelNeed[zi] - 4) + spacing * 2;
  const F = [];
  let pos = MARGIN2;
  norm.zones.forEach((_, zi) => {
    F.push(pos);
    pos += zoneF[zi] + chan(zi);
  });
  const zoneRect = norm.zones.map((_, zi) => TB ? { x: MARGIN2, y: F[zi], w: zoneC[zi], h: zoneF[zi] } : { x: F[zi], y: MARGIN2, w: zoneF[zi], h: zoneC[zi] });
  const rect = new Array(n);
  norm.zones.forEach((z, zi) => {
    let c = padC;
    z.nodes.forEach((i, k) => {
      const zr = zoneRect[zi];
      rect[i] = TB ? { x: zr.x + c, y: zr.y + padF, w: nodeW[i], h: nodeH[i] } : { x: zr.x + padF, y: zr.y + c, w: nodeW[i], h: nodeH[i] };
      c += (TB ? nodeW[i] : nodeH[i]) + gapAfter(zi, k);
    });
  });
  let W = 0;
  let H = 0;
  for (const r of [...zoneRect, ...rect]) {
    W = Math.max(W, r.x + r.w);
    H = Math.max(H, r.y + r.h);
  }
  W += MARGIN2;
  H += MARGIN2;
  const router = new Router(W, H);
  for (const zr of zoneRect) router.addZoneBorder(zr);
  rect.forEach((r, i) => router.addSolid(r, i));
  const center = (r) => ({ x: r.x + (r.w - 1) / 2, y: r.y + (r.h - 1) / 2 });
  const order = norm.links.map((_, i) => i).sort((p2, q2) => {
    const dp = Math.abs(center(rect[norm.links[p2].a]).x - center(rect[norm.links[p2].b]).x) + Math.abs(center(rect[norm.links[p2].a]).y - center(rect[norm.links[p2].b]).y);
    const dq = Math.abs(center(rect[norm.links[q2].a]).x - center(rect[norm.links[q2].b]).x) + Math.abs(center(rect[norm.links[q2].a]).y - center(rect[norm.links[q2].b]).y);
    return dp - dq || p2 - q2;
  });
  const routed = /* @__PURE__ */ new Map();
  let failed = 0;
  const forced = 0;
  const omitted = [];
  for (const li of order) {
    const l = norm.links[li];
    const za = norm.nodes[l.a].zone;
    const zb = norm.nodes[l.b].zone;
    let outSide;
    let inSide;
    if (za === zb) {
      const ca = center(rect[l.a]);
      const cb = center(rect[l.b]);
      if (TB) {
        outSide = cb.x >= ca.x ? 1 : 3;
        inSide = cb.x >= ca.x ? 3 : 1;
      } else {
        outSide = cb.y >= ca.y ? 2 : 0;
        inSide = cb.y >= ca.y ? 0 : 2;
      }
    } else {
      const forward = zb > za;
      if (TB) {
        outSide = forward ? 2 : 0;
        inSide = forward ? 0 : 2;
      } else {
        outSide = forward ? 1 : 3;
        inSide = forward ? 3 : 1;
      }
    }
    const pens = (side) => [0, 1, 2, 3].map((s) => s === side ? 0 : s === (side + 2) % 4 ? 300 : 120);
    const req = { id: li, from: rect[l.a], to: rect[l.b], fromId: l.a, toId: l.b, fromPen: pens(outSide), toPen: pens(inSide), waypoints: [] };
    const r = router.route(req, false);
    if (!r.ok) {
      if (!relax) return { failed: failed + 1 };
      failed++;
      omitted.push({ from: norm.nodes[l.a].id, to: norm.nodes[l.b].id, label: l.label });
      continue;
    }
    router.commit(r);
    routed.set(li, r);
  }
  const canvas = new Canvas(W, H);
  norm.zones.forEach((z, zi) => {
    const zr = zoneRect[zi];
    const role = `zone.${z.tone}`;
    canvas.set(zr.x, zr.y, "┌", role);
    canvas.set(zr.x + zr.w - 1, zr.y, "┐", role);
    canvas.set(zr.x, zr.y + zr.h - 1, "└", role);
    canvas.set(zr.x + zr.w - 1, zr.y + zr.h - 1, "┘", role);
    for (let x = zr.x + 1; x < zr.x + zr.w - 1; x++) {
      canvas.set(x, zr.y, "─", role);
      canvas.set(x, zr.y + zr.h - 1, "─", role);
    }
    for (let y = zr.y + 1; y < zr.y + zr.h - 1; y++) {
      canvas.set(zr.x, y, "│", role);
      canvas.set(zr.x + zr.w - 1, y, "│", role);
    }
    canvas.text(zr.x + 2, zr.y, ` ${truncateText(z.name, zr.w - 6)} `, `zone.title.${z.tone}`);
  });
  norm.nodes.forEach((nd, i) => {
    const r = rect[i];
    const sh2 = shown[i];
    const bad = nd.status === "degraded" || nd.status === "down" || nd.status === "unknown";
    paintBox(canvas, r, bad ? `box.${nd.status}` : "box", nd.status === "unknown");
    const y = r.y + 1;
    let x = r.x + 2;
    if (sh2.icon) {
      canvas.set(x, y, sh2.icon, `icon.${nd.kind}`);
      x += 2;
    }
    canvas.text(x, y, sh2.label, "label");
    if (nd.status) canvas.set(r.x + r.w - 3, y, STATUS_GLYPH[nd.status], `status.${nd.status}`);
    if (sh2.detail) canvas.text(r.x + 2, y + 1, sh2.detail, "detail");
  });
  const wires = [];
  for (const [li, r] of routed) {
    const l = norm.links[li];
    wires.push({ id: li, steps: r.steps, dashed: l.dashed, startMark: "dot", endMark: "arrow", label: l.label ? truncateText(l.label, caps.link) : void 0, desc: `${norm.nodes[l.a].id} -> ${norm.nodes[l.b].id}`, role: "wire" });
  }
  const { footnotes, labelCells } = drawWires(canvas, wires, (x, y) => router.solid[y * W + x] === 1);
  let minX = W;
  let minY = H;
  let maxX = -1;
  let maxY = -1;
  for (let y = 0; y < H; y++)
    for (let x = 0; x < W; x++)
      if (canvas.getCh(x, y) !== " " || canvas.getRole(x, y) !== "") {
        minX = Math.min(minX, x);
        maxX = Math.max(maxX, x);
        minY = Math.min(minY, y);
        maxY = Math.max(maxY, y);
      }
  const out = new Canvas(maxX - minX + 1, maxY - minY + 1);
  for (let y = 0; y < out.h; y++) for (let x = 0; x < out.w; x++) out.set(x, y, canvas.getCh(x + minX, y + minY), canvas.getRole(x + minX, y + minY));
  const sh = (r) => ({ x: r.x - minX, y: r.y - minY, w: r.w, h: r.h });
  const nodes = norm.nodes.map((nd, i) => ({ id: nd.id, index: i, label: nd.label, status: nd.status, rect: sh(rect[i]) }));
  const edges = [...routed.entries()].sort((a, b2) => a[0] - b2[0]).map(([li, r]) => ({
    index: li,
    from: norm.nodes[norm.links[li].a].id,
    to: norm.nodes[norm.links[li].b].id,
    reversed: false,
    ok: true,
    forced: r.forced,
    label: norm.links[li].label,
    cells: r.steps.map((s) => [s.x - minX, s.y - minY]),
    labelCells: (labelCells.get(li) ?? []).map(([x, y]) => [x - minX, y - minY])
  }));
  for (const o of omitted) footnotes.push(`${o.from} -> ${o.to}${o.label ? ` (${o.label})` : ""} (not drawn)`);
  return { canvas: out, nodes, zones: norm.zones.map((z, zi) => ({ name: z.name, tone: z.tone, rect: sh(zoneRect[zi]) })), edges, failed, forced, footnotes, omitted };
}
function build3(norm, dir, caps) {
  let laid = null;
  for (const spacing of [0, 1, 2, 4, 7]) {
    const r = layout(norm, dir, caps, spacing, false);
    if ("canvas" in r) {
      laid = r;
      break;
    }
  }
  if (!laid) {
    const r = layout(norm, dir, caps, 4, true);
    if ("canvas" in r) laid = r;
  }
  if (!laid) throw new Error("infra: could not place diagram");
  const used = INFRA_STATUSES.filter((s) => norm.nodes.some((nd) => nd.status === s));
  const legend = used.map((s) => ({ glyph: STATUS_GLYPH[s], role: `status.${s}`, text: s }));
  return {
    kind: "infra",
    direction: dir,
    width: laid.canvas.w,
    height: laid.canvas.h,
    rows: laid.canvas.rows(),
    nodes: laid.nodes,
    edges: laid.edges,
    warnings: [],
    footnotes: laid.footnotes,
    degraded: laid.omitted.length > 0,
    overflow: false,
    statuses: used,
    legend,
    zones: laid.zones,
    omitted: laid.omitted
  };
}
var CAPS4 = [
  { label: 22, detail: 26, link: 18 },
  { label: 16, detail: 18, link: 12 },
  { label: 12, detail: 12, link: 9 }
];
function infra(zonesIn, linksIn, opts = {}) {
  return budgeted(() => infraLayout(zonesIn, linksIn, opts));
}
function infraLayout(zonesIn, linksIn, opts) {
  const norm = normalizeInfra(zonesIn, linksIn);
  const maxWidth = Math.max(20, opts.maxWidth ?? 100);
  if (!norm.nodes.length) {
    return { kind: "infra", direction: "LR", width: 0, height: 0, rows: [], nodes: [], edges: [], warnings: [...norm.warnings, "the map has no nodes"], footnotes: [], degraded: false, overflow: false, statuses: [], legend: [], zones: [] };
  }
  const dirs = opts.direction === "LR" || opts.direction === "TB" ? [opts.direction] : ["LR", "TB"];
  let best = null;
  let chosen = null;
  for (const caps of CAPS4) {
    for (const d of dirs) {
      const r = build3(norm, d, caps);
      if (!best || r.width < best.width) best = r;
      if (r.width <= maxWidth) {
        chosen = r;
        break;
      }
    }
    if (chosen) break;
  }
  if (!chosen) {
    const tries = dirs.map((d) => build3(norm, d, CAPS4[0]));
    best = tries.reduce((a, b2) => b2.width < a.width ? b2 : a);
  }
  const res = chosen ?? best;
  res.overflow = !chosen;
  res.warnings = [...norm.warnings];
  if (res.degraded) res.warnings.push("some links could not be routed cleanly");
  return res;
}

// src/blocks/diagrams.ts
var layouts = /* @__PURE__ */ new WeakMap();
function layoutOnce(el, width2, make) {
  let byWidth = layouts.get(el);
  if (!byWidth) layouts.set(el, byWidth = /* @__PURE__ */ new Map());
  let res = byWidth.get(width2);
  if (!res) {
    res = make();
    byWidth.set(width2, res);
    if (byWidth.size > 4) byWidth.delete(byWidth.keys().next().value);
  }
  return res;
}
function resultBlock(res, title, path, extra) {
  const w = Math.max(res.width, 1);
  const rows = res.rows.map((r) => r.slice());
  const targets2 = res.nodes.map((n) => ({
    id: `node:${path}:${n.id}`,
    kind: "node",
    rect: { ...n.area ?? n.rect },
    label: n.label + (n.status ? `  ${n.status}` : "")
  }));
  const body = fromRows(w, rows, targets2);
  const top = title ? [fromRows(w, [textCells(title, "chart.title")])] : [];
  const tail = [];
  if (res.legend.length) {
    const parts = [];
    res.legend.forEach((e2, i) => {
      if (i) parts.push(cell(" "), cell(" "));
      parts.push(...textCells(e2.glyph, e2.role), cell(" "), ...textCells(e2.text, "legend"));
    });
    tail.push([], parts);
  }
  for (const f of res.footnotes) tail.push(textCells(f, "legend"));
  for (const wn of res.warnings) tail.push(textCells(`! ${wn}`, "text.warn"));
  if (extra) tail.push(...extra(res));
  const out = vstack([...top, body, ...tail.length ? [fromRows(w, tail)] : []], 0, w);
  const off = top.length;
  void off;
  return out;
}
function dagBlock(el, width2, path, ctx) {
  const p2 = el.props;
  const res = layoutOnce(el, width2, () => dag((p2.nodes ?? []).map((n) => ({ id: n.props.id, label: n.props.label, status: n.props.status })), p2.edges ?? [], { direction: p2.direction ?? null, maxWidth: width2 }));
  const inner = resultBlock(res, p2.title, path);
  const anchors = /* @__PURE__ */ new Map();
  const dy = p2.title ? 1 : 0;
  for (const n of res.nodes) anchors.set(n.id, { rect: { ...n.area ?? n.rect, y: (n.area ?? n.rect).y + dy }, targetId: `node:${path}:${n.id}` });
  const block2 = panBlock(inner, width2, `pan:${path}`, ctx);
  remapAnchors(anchors, inner, block2, ctx.state.pan[`pan:${path}`] ?? 0);
  return { block: block2, anchors };
}
function erdBlock(el, width2, path, ctx) {
  const p2 = el.props;
  const res = layoutOnce(el, width2, () => erd((p2.entities ?? []).map((e2) => ({ name: e2.props.name, fields: e2.props.fields })), (p2.relations ?? []).map((r) => ({ from: r.props.from, to: r.props.to, kind: r.props.kind, label: r.props.label })), { maxWidth: width2 }));
  const inner = resultBlock(res, p2.title, path);
  const anchors = /* @__PURE__ */ new Map();
  const dy = p2.title ? 1 : 0;
  for (const ent of p2.entities ?? []) {
    const node = res.nodes.find((n) => n.id === ent.props.name);
    if (!node) continue;
    anchors.set(String(ent.props.name), { rect: { ...node.rect, y: node.rect.y + dy }, targetId: `node:${path}:${node.id}` });
    (ent.props.fields ?? []).forEach((f, i) => {
      const col = String(f).trim().split(/\s+/)[0];
      if (col) anchors.set(`${ent.props.name}.${col}`, { rect: { x: node.rect.x + 1, y: node.rect.y + dy + 3 + i, w: Math.max(1, node.rect.w - 2), h: 1 }, badge: [node.rect.x + node.rect.w - 2, node.rect.y + dy + 3 + i] });
    });
  }
  const block2 = panBlock(inner, width2, `pan:${path}`, ctx);
  remapAnchors(anchors, inner, block2, ctx.state.pan[`pan:${path}`] ?? 0);
  return { block: block2, anchors };
}
function infraBlock(el, width2, path, ctx) {
  const p2 = el.props;
  const zones = (p2.zones ?? []).map((z) => ({ name: z.props.name, tone: z.props.tone, nodes: (z.props.nodes ?? []).map((n) => ({ id: n.props.id, label: n.props.label, kind: n.props.kind, status: n.props.status, detail: n.props.detail })) }));
  const links = (p2.links ?? []).map((l) => ({ from: l.props.from, to: l.props.to, label: l.props.label, style: l.props.style }));
  const res = layoutOnce(el, width2, () => infra(zones, links, { direction: p2.direction ?? null, maxWidth: width2 }));
  const inner = resultBlock(res, p2.title, path);
  const anchors = /* @__PURE__ */ new Map();
  const dy = p2.title ? 1 : 0;
  for (const n of res.nodes) anchors.set(n.id, { rect: { ...n.area ?? n.rect, y: (n.area ?? n.rect).y + dy }, targetId: `node:${path}:${n.id}` });
  for (const z of res.zones ?? []) anchors.set(`zone:${z.name}`, { rect: { x: z.rect.x, y: z.rect.y + dy, w: z.rect.w, h: 1 } });
  for (const e2 of res.edges) {
    const c = e2.labelCells[0] ?? e2.cells[Math.floor(e2.cells.length / 2)];
    if (c) anchors.set(`${e2.from}>${e2.to}`, { rect: { x: Math.max(0, c[0] - 1), y: c[1] + dy, w: Math.max(3, e2.labelCells.length + 2), h: 1 } });
  }
  const block2 = panBlock(inner, width2, `pan:${path}`, ctx);
  remapAnchors(anchors, inner, block2, ctx.state.pan[`pan:${path}`] ?? 0);
  return { block: block2, anchors };
}
function graphBlock(el, width2, path, ctx) {
  const p2 = el.props;
  const nodes = (p2.nodes ?? []).map((n) => ({ id: n.props.id, label: n.props.label, kind: n.props.kind, status: n.props.status }));
  const edges = (p2.edges ?? []).map((e2) => ({ from: e2.props.from, to: e2.props.to, label: e2.props.label, style: e2.props.style }));
  const res = layoutOnce(el, width2, () => graph(nodes, edges, { direction: p2.direction ?? null, maxWidth: width2 }));
  const inner = resultBlock(res, p2.title, path);
  const anchors = /* @__PURE__ */ new Map();
  const dy = p2.title ? 1 : 0;
  for (const n of res.nodes) anchors.set(n.id, { rect: { ...n.area ?? n.rect, y: (n.area ?? n.rect).y + dy }, targetId: `node:${path}:${n.id}` });
  const keys = graphEdgeKeys(res.edges);
  res.edges.forEach((e2, i) => {
    const c = e2.labelCells[0] ?? e2.cells[Math.floor(e2.cells.length / 2)];
    if (!c) return;
    const a = { rect: { x: Math.max(0, c[0] - 1), y: c[1] + dy, w: Math.max(3, e2.labelCells.length + 2), h: 1 } };
    if (e2.labelCells.length) {
      const first = e2.labelCells[0];
      const last = e2.labelCells[e2.labelCells.length - 1];
      const dash = (x) => ["─", "┄", "│", "┆"].includes(res.rows[first[1]]?.[x]?.ch ?? "");
      const blank2 = (x) => res.rows[first[1]]?.[x]?.ch === " ";
      if (!blank2(last[0] + 1) && !blank2(first[0] - 1)) {
        const x = dash(last[0] + 1) ? last[0] + 1 : dash(first[0] - 1) ? first[0] - 1 : -1;
        if (x >= 0) {
          a.badge = [x, first[1] + dy];
          a.badgeForce = true;
        }
      }
    }
    anchors.set(keys[i], a);
  });
  const block2 = panBlock(inner, width2, `pan:${path}`, ctx);
  remapAnchors(anchors, inner, block2, ctx.state.pan[`pan:${path}`] ?? 0);
  return { block: block2, anchors };
}
function remapAnchors(anchors, inner, panned, dx) {
  if (panned === inner || !dx) return;
  for (const [, a] of anchors) {
    a.rect = { ...a.rect, x: a.rect.x - dx };
    if (a.badge) a.badge = [a.badge[0] - dx, a.badge[1]];
  }
}

// src/data/land.ts
var LAND = "1204,1700;-3,5;-3,5;-21,-1;-22,0;-12,-3;0,-1;-6,-2;23,0;21,1;8,-4;5,-4;10,4|208,1695;-19,1;-13,-3;-6,-4;-1,0;-6,-3;6,-4;19,2;10,3;7,3;3,5|1348,1680;13,5;4,6;1,4;1,5;-16,3;-16,3;-19,2;-21,2;-24,0;-13,-4;2,-4;21,-3;9,-3;6,-4;5,-4;6,-3;6,-5;5,0;15,-2;15,2|588,1635;13,2;12,-2;-6,3;-9,3;-14,-1;-10,-3;2,-4;12,2|544,1635;16,4;-6,-1;-13,-1;-14,-2;7,-3;10,3|810,1619;11,2;11,-1;6,5;-8,-1;-12,1;-12,-1;-14,1;-10,-2;-5,-4;6,-2;13,2;14,0|1115,1610;2,4;-2,4;-3,4;-12,1;-11,2;-13,0;5,-4;-12,1;-11,2;-8,-3;0,-4;11,-4;7,-1;11,0;3,-5;1,-4;0,-8;5,-5;9,-1;6,4;2,3;4,5;4,4;2,5|0,1747;1,0;8,-6;18,4;2,-1;2,-1;4,-1;3,-1;1,0;2,0;1,0;14,4;13,-4;2,0;29,-2;10,2;5,1;15,4;28,2;23,3;38,3;29,-3;43,2;24,3;26,-3;28,-3;2,-4;-39,-1;-33,-2;-8,-4;-27,-2;2,-5;4,-4;3,-3;-2,-5;-16,-2;-8,-4;-15,-3;24,1;23,-2;15,3;17,-3;17,-3;8,-4;-4,-4;-13,-2;-14,-3;-21,-1;-18,-1;-19,-1;-7,-4;-13,-3;-8,-4;-3,-11;5,1;9,3;17,-1;16,-1;8,4;16,-1;13,-2;13,-3;11,-3;15,-1;0,-4;-4,-4;3,-3;13,-2;6,3;15,-2;12,-2;14,0;13,-1;14,-3;11,-2;12,-2;8,1;7,0;14,-1;14,2;13,0;14,-2;13,1;15,1;14,0;14,0;15,0;14,0;10,-3;12,-2;13,2;12,-1;11,-4;6,3;4,4;6,3;10,-3;12,4;14,1;11,3;15,-1;12,-2;15,1;14,1;14,2;5,-4;-7,-4;-5,-3;-12,-1;-6,-4;-2,-3;-4,-8;8,2;13,0;13,0;12,1;10,3;4,4;14,0;13,-1;13,-2;13,-1;10,2;13,-1;9,-7;8,4;11,2;13,-1;8,4;13,0;12,1;12,3;8,-4;4,-4;10,4;14,-1;10,2;7,4;13,-1;10,-2;11,-3;12,-1;14,-2;13,-1;9,-2;6,-3;3,-5;-2,-4;-3,-4;-3,-3;-3,-4;-3,-4;0,-4;1,-4;4,-3;4,-5;2,-3;-2,-5;-1,-4;4,-4;6,-3;6,-4;7,-3;8,-3;4,-4;6,-3;6,-3;10,0;6,-3;7,-2;8,-1;7,-3;6,-3;8,-1;6,2;-4,4;-10,3;-4,2;-8,-2;-8,1;-7,2;-7,3;-5,3;-1,4;0,4;5,3;-7,2;-9,1;-6,3;-6,3;-6,5;-2,4;4,4;5,3;8,2;8,3;4,4;2,4;3,4;5,3;3,4;1,9;3,4;1,4;3,4;-1,5;-6,4;-6,3;-13,2;-4,3;-7,4;-15,3;-13,2;-12,2;-14,2;-8,4;-16,1;-18,-1;-16,1;-16,0;3,4;15,2;11,3;6,3;-11,3;-17,-1;-14,3;-1,4;0,4;12,3;2,4;12,4;22,1;18,3;14,3;18,3;25,2;24,2;17,3;19,4;10,4;5,4;12,-3;16,-3;18,-3;21,-3;17,-3;25,0;25,1;20,3;6,-4;14,-3;26,-1;19,-2;19,-2;21,-1;22,-2;15,-3;-7,-3;-4,-4;0,-3;-19,0;-21,2;-19,0;-3,-4;1,-8;5,-2;14,-2;17,-2;12,-3;12,-3;9,-4;14,-2;13,-1;7,-1;16,-1;14,-1;13,-2;12,-2;11,-3;14,-3;9,-3;9,-3;3,-4;-11,-2;4,-4;7,-4;10,-1;11,-3;10,-3;8,-4;5,-5;7,-2;12,0;5,4;12,0;0,-4;5,-4;11,1;3,4;12,1;13,-2;12,-1;11,0;5,4;11,-3;10,-2;11,-1;11,-1;11,-3;11,-1;8,-3;6,-3;8,2;10,-1;8,5;5,3;12,-2;4,-4;10,-2;13,0;4,4;8,-4;11,-1;12,0;11,0;11,1;11,1;4,3;7,3;11,-2;11,0;12,0;11,0;10,-2;11,-1;8,-3;10,-1;10,-1;8,-3;5,-6;6,-3;10,2;4,3;9,2;10,0;7,3;7,3;11,-3;3,-4;9,-2;11,-3;9,-1;12,-2;8,-2;8,-3;8,-2;9,1;9,-3;7,-3;9,0;9,-2;1,-4;9,-3;8,-1;10,-2;9,-1;9,1;10,1;8,2;1,5;8,3;6,3;12,1;7,3;8,3;10,0;8,-2;9,-4;9,2;10,1;9,2;10,0;10,0;8,11;0,2;-1,5;-10,2;-8,4;1,4;12,0;-2,4;-5,3;-5,5;8,3;12,1;11,-2;6,-4;3,-4;6,-3;6,-3;2,-3;6,-5;6,-1;11,-1;10,-1;10,-1;5,-4;3,-4;7,-4;10,-2;8,-2;6,-4;6,-1;7,-2;10,1;9,-1;10,-1;11,0;7,-2;5,-7;4,3;4,5;9,1;9,1;10,-1;10,1;9,0;7,-1;8,1;8,2;9,-2;11,0;9,-1;10,1;7,-3;5,-3;7,-3;12,-7;7,1;7,3;7,3;13,6;10,1;9,0;11,-2;10,-1;9,-3;6,-3;12,0;7,-2;8,2;5,3;7,3;11,0;7,2;12,3;12,1;11,-1;8,-3;6,-3;9,-1;9,1;11,1;9,-1;9,0;9,1;9,1;9,-2;11,-2;10,0;11,0;10,-1;9,-1;2,-5;1,-4;6,3;2,4;3,4;4,4;9,2;11,-1;13,0;9,-1;13,0;10,0;13,0;11,1;7,3;-2,4;6,3;11,2;11,3;13,2;14,1;10,2;11,0;7,-3;9,2;7,3;9,3;12,1;12,1;5,4;11,2;8,4;11,1;11,0;11,1;12,0;12,0;11,2;11,2;10,2;7,3;-1,4;-5,3;-5,5;-3,3;-5,5;-13,1;-6,4;-13,2;-5,4;-6,3;-8,4;-4,4;-2,3;-1,5;0,4;6,4;2,3;4,4;19,1;4,5;-18,1;-15,2;-19,1;-9,5;-2,5;-4,4;-5,3;13,4;5,4;9,4;12,3;14,3;15,3;23,3;5,5;29,2;2,1;7,3;28,-2;23,3;17,2|1122,1438;13,7;14,2;-4,5;-10,0;-5,-3;-3,4;-8,3;-11,-1;-8,-3;-10,-1;-13,-6;-10,-5;-14,-12;9,2;14,7;13,4;5,-5;3,-7;10,-4;7,1;3,5;5,7|1215,1411;8,4;-3,4;-14,3;-4,-4;-9,5;-5,-5;12,-5;8,2;7,-4|2503,1397;-16,1;0,-6;2,-4;0,-2;7,3;9,2;1,2;-3,4|3254,1308;10,3;5,-1;8,-2;6,1;1,12;-4,3;-1,8;-3,-3;-7,7;-2,0;-7,-1;-6,-8;-1,-7;-6,-8;0,-5;7,1|3530,1309;2,4;8,-4;2,4;0,5;-3,4;-7,8;-5,4;4,5;-8,0;-8,3;-3,7;-6,10;-8,5;-5,2;-9,0;-6,-3;-11,-1;-2,-3;5,-8;13,-10;6,-2;8,-3;8,-6;6,-5;5,-7;4,-3;1,-5;7,-5;2,4|3546,1262;7,10;1,-7;4,3;2,8;8,3;6,1;6,-4;5,1;-2,9;-3,6;-8,-1;-3,3;1,5;-1,2;-4,5;-5,7;-8,4;-1,-3;-4,-1;5,-8;-3,-6;-11,-4;1,-4;7,-3;1,-8;0,-6;-4,-7;0,-2;-5,-4;-7,-9;-5,-7;4,0;6,5;7,3;3,9|3471,1122;-4,2;-5,-3;-7,-4;-7,-6;-6,-7;-2,-3;5,0;5,4;5,3;3,3;8,6;5,5|3584,1073;3,3;-1,6;-7,1;-5,-1;-1,-5;4,-3;4,1;3,-2|0,1066;-6,2;-7,2;-1,-4;5,-2;3,0;6,-3;2,-1;-1,5;-1,1|3478,1065;-3,1;-3,-4;0,-3;6,6|3471,1049;2,8;-3,-1;-2,1;-1,-3;-1,-8;5,3|2301,1036;1,12;3,4;-1,5;-2,3;-3,-6;-2,3;2,8;-1,4;-3,2;-1,9;-4,11;-5,14;-6,19;-4,14;-4,11;-8,3;-9,4;-6,-3;-8,-3;-2,-5;-1,-9;-4,-8;0,-7;1,-8;5,-1;0,-4;5,-7;1,-7;-3,-4;-2,-7;0,-9;3,-5;1,-7;5,0;6,-2;4,-2;4,0;6,-6;8,-6;3,-5;-1,-4;4,1;5,-7;1,-6;3,-5;3,5;3,4;3,7|3236,1038;3,7;7,-3;3,4;5,4;-1,4;2,9;1,5;3,1;3,9;-1,5;3,7;11,5;7,5;6,4;-1,2;6,7;4,10;4,-2;4,5;2,-2;2,11;7,6;5,4;8,8;2,8;1,5;-1,7;5,8;-1,9;-2,5;-2,9;0,5;-2,7;-5,10;-7,4;-4,8;-3,5;-3,9;-4,5;-2,7;-2,7;1,3;-6,4;-11,0;-9,4;-5,4;-6,4;-8,-4;-6,-2;1,-5;-5,2;-9,7;-9,-3;-5,-1;-6,-1;-10,-3;-6,-6;-2,-8;-2,-5;-5,-4;-10,-1;3,-5;-2,-7;-5,7;-9,2;6,-6;1,-6;4,-5;-1,-7;-8,9;-6,3;-4,8;-8,-4;0,-6;-6,-7;-5,-4;2,-2;-13,-6;-7,0;-10,-5;-18,1;-13,3;-11,4;-10,-1;-10,5;-9,3;-2,5;-3,4;-9,0;-6,1;-9,-2;-7,1;-7,1;-6,5;-3,0;-5,2;-5,4;-7,-1;-7,0;-10,-6;-6,-2;0,-6;5,-1;2,-2;0,-4;1,-7;-1,-6;-5,-10;-2,-6;0,-5;-4,-7;0,-3;-4,-4;-2,-8;-5,-8;-2,-4;5,4;-4,-9;5,3;3,4;0,-5;-5,-8;-1,-3;-2,-3;1,-6;2,-2;1,-5;-1,-6;4,-7;1,7;4,-7;9,-3;4,-4;8,-4;5,-1;2,1;8,-3;6,-1;2,-3;3,0;5,0;11,-3;5,-5;3,-5;5,-5;1,-4;0,-5;7,-9;4,9;5,-2;-4,-5;3,-5;5,2;1,-7;5,-5;3,-4;5,-2;0,-3;4,1;0,-2;5,-1;5,-2;7,5;6,6;6,0;6,1;-2,-6;5,-8;4,-2;-1,-3;4,-6;6,-3;5,1;9,-2;0,-5;-8,-3;6,-2;6,3;6,4;8,2;3,-1;6,3;6,-2;4,0;2,-1;5,5;-3,5;-4,4;-3,0;1,4;-3,5;-4,5;1,3;8,6;8,3;5,3;7,6;3,0;5,3;2,3;9,3;7,-3;2,-6;2,-4;1,-6;3,-8;-1,-4;0,-3;-1,-6;2,-8;1,-2;-1,-3;2,-5;2,-6;0,-3;4,-3;3,5;1,6;2,1;1,4;3,5;1,6;0,4|3421,1005;3,3;-7,0;-4,-6;6,2;2,1|3007,1002;-4,1;-13,-7;9,-2;5,3;4,3;-1,2|3409,999;-4,0;-6,-1;-3,-2;1,-4;7,2;3,2;2,3|3417,996;-2,2;-7,-9;-2,-6;3,0;4,8;4,5|3044,1001;-8,3;-1,-2;1,-3;4,-6;10,-4;1,-2;8,-3;7,0;4,-1;3,1;-3,3;-11,4;-8,3;-7,7|2979,981;4,3;6,-1;2,4;-11,2;-7,1;-6,0;4,-5;5,-1;3,-3|3029,981;-1,6;-15,2;-14,-1;0,-4;8,-2;6,3;7,0;9,-4|3399,983;0,2;-8,-4;-5,-3;-4,-4;2,-1;4,3;8,4;3,3|3375,973;-2,1;-4,-2;-4,-4;0,-2;6,4;4,3|2886,968;19,1;3,-4;18,4;4,7;15,2;12,6;-11,4;-11,-5;-9,1;-11,-1;-9,-2;-12,-4;-7,-1;-4,2;-18,-4;-2,-5;-9,0;7,-10;12,1;8,3;4,1;1,4|3147,962;-5,7;-1,-8;2,-3;2,-4;2,3;0,5|3359,968;-3,1;-4,-4;-5,-6;-2,-8;2,-1;1,3;3,3;4,6;5,3;-1,3|3320,955;-5,1;-2,2;-5,3;-6,2;-5,0;-8,-3;-6,-3;1,-3;9,2;5,-1;2,-5;1,0;1,5;6,0;3,-4;5,-3;-1,-6;6,-1;2,2;0,6;-3,6|3072,935;-3,3;-7,-2;-2,-4;10,-1;2,4|3105,931;3,8;-8,-5;-8,0;-6,0;-7,0;2,-6;13,0;11,3|3331,945;-3,3;-2,-6;-2,-4;-4,-3;-6,-5;-7,-3;2,-2;6,3;3,2;4,2;4,5;4,3;1,5|3141,912;3,16;11,6;8,-11;11,-6;9,0;9,4;7,3;11,2;17,7;19,6;7,5;5,5;2,6;16,6;3,5;-9,1;2,7;9,6;6,11;6,0;0,4;7,2;-3,2;11,4;-1,3;-7,1;-2,-3;-9,-1;-10,-2;-8,-6;-5,-6;-6,-8;-13,-5;-8,3;-6,3;1,8;-8,3;-5,-1;-11,-1;-9,-8;-10,-2;-2,3;-13,0;4,-8;7,-3;-3,-11;-5,-8;-19,-9;-8,0;-15,-10;-3,5;-4,1;-2,-4;0,-4;-8,-5;11,-3;7,0;-1,-3;-15,0;-4,-6;-9,-2;-4,-5;14,-2;5,-3;16,4;1,4|3052,886;-8,10;-7,2;-10,-2;-16,0;-9,2;-2,7;9,9;6,-4;18,-4;0,5;-5,-2;-4,6;-9,4;10,13;-2,3;9,12;0,6;-6,3;-4,-3;5,-8;-10,4;-2,-3;1,-4;-7,-6;1,-10;-7,3;1,12;0,14;-6,2;-4,-3;3,-9;-2,-10;-4,0;-3,-7;4,-7;1,-7;5,-16;2,-4;9,-7;8,3;12,1;12,0;10,-7;1,2|3087,889;-1,8;-5,-1;-1,7;4,5;-3,1;-4,-6;-3,-13;2,-8;3,-4;1,6;6,1;1,4|2858,959;-11,0;-8,-9;-13,-8;-4,-6;-8,-8;-5,-7;-8,-14;-8,-9;-3,-8;-4,-8;-9,-7;-5,-8;-8,-6;-10,-11;-1,-5;6,1;16,2;9,9;7,7;6,4;9,11;11,0;8,7;6,8;7,5;-4,8;6,4;4,0;1,7;4,5;7,1;5,7;-2,12;-1,16|2979,882;11,9;-12,1;-3,7;0,9;-9,7;-1,10;-4,15;-1,-3;-11,4;-4,-6;-7,-1;-5,-3;-12,4;-4,-5;-7,0;-8,-1;-1,-13;-5,-3;-5,-8;-1,-9;1,-9;6,-7;7,3;8,-2;2,-8;4,-2;12,-2;7,-8;5,-6;4,-4;9,-5;7,-7;5,-8;4,0;5,5;1,4;6,3;9,3;-1,4;-7,0;2,5;-7,4;-6,9;7,9;-1,5|3064,816;1,6;0,6;-3,9;-4,-10;-4,5;3,8;-3,4;-12,-6;-3,-7;3,-5;-6,-4;-3,4;-5,-1;-7,6;-2,-3;4,-8;6,-3;6,-4;3,5;8,-3;2,-5;7,0;-1,-8;8,5;1,5;1,4|2612,838;-9,2;-4,-8;-2,-14;4,-16;7,5;5,7;5,11;-2,10;-4,3|1191,799;-9,1;-2,-1;3,-3;0,-4;6,-1;2,0;0,8|3040,797;-4,4;-3,6;-3,3;-6,-7;2,-3;2,-3;1,-6;6,0;-2,6;8,-9;-1,9|2985,807;-13,9;5,-7;7,-6;6,-7;5,-10;2,8;-7,6;-5,7|3019,781;6,3;6,0;0,4;-5,5;-6,3;0,-5;0,-5;-1,-5|3055,778;3,12;-8,-3;0,3;3,6;-5,3;0,-7;-3,-1;-2,-6;6,1;0,-4;-6,-8;9,1;3,3|3015,769;-2,9;-5,-5;-5,-8;9,1;3,3|3013,715;6,3;3,-3;1,3;-1,4;3,7;-2,8;-6,4;-2,8;2,8;6,1;4,-1;13,5;-1,6;3,2;-1,5;-8,-5;-4,-6;-2,4;-7,-6;-9,2;-5,-3;1,-4;3,-2;-3,-3;-1,4;-5,-6;-2,-4;0,-10;4,4;1,-16;3,-9;6,0|1144,718;-2,2;-8,0;-6,1;0,-5;1,-1;8,0;5,1;2,2|1031,721;-3,2;-6,-2;-5,-3;1,-3;4,0;2,0;7,1;5,2;2,3;-7,0|1074,701;9,2;1,-2;8,0;6,3;2,0;2,3;6,0;-1,3;5,0;5,4;-4,4;-5,-2;-4,0;-4,0;-1,2;-4,0;-2,-2;-3,1;-4,7;-3,-2;0,-2;-7,-2;-4,1;-7,-1;-4,2;-6,-3;1,-4;10,2;7,1;4,-3;-5,-4;0,-4;-6,-1;2,-3;6,0|2903,713;-8,5;-8,-3;-1,-9;5,-4;11,-3;6,0;2,4;-4,4;-3,6|245,709;-2,2;-2,-2;0,-2;-2,-4;1,-1;1,-2;0,-2;0,-1;1,1;4,1;2,1;1,1;3,4;-4,3;-3,1|239,694;-3,0;-2,-2;-1,-1;1,-1;3,1;3,1;-1,2|232,688;0,1;-5,0;0,-1;5,0|223,687;-1,0;-3,0;-2,-2;0,-1;3,-1;1,0;2,4|207,680;-2,1;-3,-2;1,0;1,-1;2,0;1,2|1003,672;4,4;10,-1;3,2;9,6;6,5;3,0;6,2;-1,3;8,0;7,4;-1,2;-7,2;-6,0;-7,-1;-15,1;7,-5;-4,-3;-6,0;-4,-3;-2,-6;-6,0;-9,-2;-3,-2;-13,-2;-4,-2;4,-2;-10,-1;-7,5;-4,0;-2,3;-4,1;-5,-1;6,-3;2,-4;4,-2;5,-2;8,-1;2,-1;9,1;8,0;9,3|1025,662;-3,1;-2,-6;-4,-3;2,-6;3,0;4,9;0,5|3012,672;-5,8;-5,-8;-1,-8;6,-9;8,-8;5,3;-2,6;-6,16|1022,634;-11,2;-1,-4;5,-1;7,1;0,2|1030,634;-2,7;-2,-1;1,-5;-5,-4;0,-1;8,4|3146,559;2,3;-6,6;-4,-3;-5,2;-3,6;-6,-3;0,-5;5,-6;6,2;4,-5;7,3|2146,543;-7,5;1,1;0,1;-10,4;-5,-1;-2,-4;4,0;1,0;1,-3;8,0;9,-3|2037,543;5,3;8,0;8,0;-1,2;6,-1;-1,3;-15,1;0,-2;-12,-2;2,-4|1955,518;-3,8;1,3;-2,5;-8,-4;-5,-1;-14,-5;2,-5;11,1;11,-1;7,-1|1892,488;6,7;-1,13;-5,0;-4,3;-4,-3;0,-12;-2,-6;5,1;5,-3|3210,529;-4,8;2,5;-5,7;-13,4;-18,1;-14,11;-7,-3;0,-8;-18,2;-11,5;-12,0;10,8;-7,16;-6,5;-5,-4;2,-9;-6,-3;-4,-7;10,-3;5,-6;10,-6;7,-6;20,-3;11,2;10,-18;7,5;15,-10;5,-4;7,-12;-2,-12;4,-6;11,-2;5,14;0,8;-9,10;0,11|1896,478;-4,8;-4,-2;-3,-7;2,-3;7,-4;2,8|3239,458;7,2;7,-4;2,11;-14,3;-9,10;-16,-7;-5,11;-11,0;-2,-10;5,-7;11,-1;3,-14;3,-8;11,11;8,3|1163,435;8,1;9,0;-5,4;-4,0;-12,-4;-3,-3;4,-3;3,5|1182,409;-5,0;-13,-3;-9,-5;3,-1;13,3;11,4;0,2|565,415;-5,1;-17,-4;-3,-4;-8,-3;-2,-3;-11,-2;-3,-5;0,-3;11,2;6,2;9,1;4,4;5,4;10,4;4,6|1239,393;-7,9;7,-3;6,2;-3,3;9,3;4,-3;10,4;-3,7;7,-2;1,5;4,7;-5,8;-4,1;-7,-2;2,-8;-2,-2;-12,9;-6,0;7,-5;-10,-2;-10,0;-20,0;-1,-3;6,-4;-4,-2;8,-6;10,-16;7,-6;8,-3;5,0;-2,3;-5,6|473,360;10,-1;-4,11;9,8;-4,0;-6,-4;-4,-5;-5,-3;-1,-5;0,-3;5,2|3236,393;11,17;-15,-3;-6,14;9,11;0,7;-8,-6;-6,7;-2,-8;1,-10;-1,-11;2,-7;1,-14;-6,-9;1,-14;9,-5;-4,-4;5,-2;2,7;4,10;-1,9;4,11|1732,377;-18,6;-14,-1;8,-11;-5,-10;14,-8;7,-4;9,-1;10,6;-5,7;2,7;-8,9|1927,344;-6,8;-11,-6;-1,-4;15,-3;3,5|270,329;-10,4;-5,-3;-2,-5;9,-3;6,-2;6,1;5,3;-9,5|1770,314;-11,10;10,-1;11,0;-2,8;-9,9;10,1;10,13;7,1;6,12;3,4;12,2;-1,6;-6,3;4,5;-9,5;-13,0;-17,3;-5,-2;-6,5;-9,-1;-7,3;-6,-2;15,-10;9,-2;-16,-2;-3,-4;11,-3;-6,-5;2,-7;15,1;2,-6;-7,-6;-12,-2;-3,-3;4,-4;-3,-3;-6,5;0,-10;-6,-5;4,-10;8,-8;8,0;12,0|144,301;-6,1;-6,-1;-7,-3;10,-2;8,1;1,4|1007,278;-4,6;-4,-1;-3,-3;1,-1;4,-3;4,0;2,2|981,273;-12,5;-7,0;-2,-3;8,-4;13,0;0,2|83,262;6,2;6,-1;8,3;10,1;-1,1;-7,2;-8,-2;-4,-2;-9,1;-2,-1;1,-4|948,243;2,5;5,-2;6,3;11,3;12,3;0,5;8,-1;7,4;-9,3;-15,-3;-6,-4;-10,5;-14,5;-4,-5;-13,1;8,-5;2,-8;3,-9;7,0|1655,235;-2,7;11,7;-13,7;-29,7;-9,2;-13,-1;-28,-4;10,-4;-22,-5;18,-2;0,-3;-21,-2;6,-7;16,-1;15,7;15,-6;13,3;16,-5;17,0|1041,229;-11,0;-2,-5;4,-5;9,-2;8,3;0,4;-1,2;-7,3|0,210;25,8;26,10;-1,6;7,3;-3,-8;27,2;20,9;-10,5;-16,1;-1,9;-4,2;-9,0;-8,-3;-13,-3;-2,-5;-10,-1;-12,1;-5,-3;2,-4;-12,2;5,5;-6,4;-13,5;-13,-1;9,5;6,8;5,3;1,4;-3,3;-18,-2;-28,7;-9,1;-16,8;-14,6;-4,4;-14,-7;-26,8;-5,-4;-9,5;-14,-2;-3,7;-12,10;1,4;11,2;-1,14;-10,1;-4,8;4,4;-17,6;-4,11;-15,2;-3,11;-14,9;-4,-7;-4,-15;-6,-22;5,-14;9,-6;0,-4;16,-3;17,-12;18,-10;18,-8;8,-15;-12,1;-6,9;-26,11;-8,-13;-26,4;-25,16;8,7;-22,2;-15,1;0,-7;-15,-2;-13,5;-30,-1;-33,3;-32,19;-39,24;16,1;5,6;10,2;6,-5;11,1;14,11;1,9;-8,10;-1,12;-4,16;-15,14;-4,7;-13,12;-14,11;-6,6;-14,6;-6,0;-6,-5;-14,7;-1,4;-4,-1;-4,4;-3,3;0,7;-5,2;-2,2;-4,3;-6,2;-5,2;0,5;-1,1;4,1;6,5;8,12;3,6;0,12;-4,5;-9,2;-8,4;-9,1;-1,-5;2,-8;-5,-10;8,-2;-7,-8;-5,-2;-1,1;-3,1;-1,-2;-2,0;-3,-2;3,-4;2,-2;-1,-1;3,-6;-1,-2;-6,-1;-4,-2;-14,3;-8,4;-10,3;5,-5;-2,-4;8,-6;-6,-5;-8,3;-12,7;-6,6;-10,1;-5,5;6,6;8,2;0,5;8,2;11,-7;9,4;7,0;1,6;-14,2;-5,6;-9,5;-5,7;10,5;4,10;6,9;7,8;0,8;-6,2;2,6;6,3;-2,8;-2,8;-6,1;-7,10;-8,14;-9,12;-14,9;-14,8;-11,1;-6,5;-4,-3;-6,4;-14,5;-10,2;-4,11;-5,0;-3,-7;3,-4;-14,-3;-5,1;-13,9;-8,9;-2,7;7,11;10,13;9,6;6,8;4,19;-1,17;-8,7;-12,6;-8,9;-12,9;-4,-6;3,-7;-8,-6;-8,-1;-4,-6;-5,-10;-9,-4;-9,0;2,-8;-9,0;-1,11;-5,15;-3,8;0,8;7,0;4,9;2,9;5,5;6,2;5,5;3,1;6,6;4,6;0,7;-1,5;1,3;1,6;4,3;3,9;0,3;-7,1;-9,-8;-12,-8;-1,-5;-6,-6;-1,-9;-4,-5;1,-7;-2,-5;-4,-3;-2,-5;-5,-6;-5,-5;-2,6;-2,-5;2,-7;3,-9;-1,-8;3,-7;-4,-6;1,-11;-4,-5;-3,-12;-2,-13;-4,-8;-7,5;-11,7;-6,-1;-6,-2;3,-13;-2,-9;-8,-12;2,-3;-6,-2;-7,-8;-3,-5;-1,-5;-2,-5;-4,-6;-9,0;1,4;-3,6;-5,-2;-1,1;-3,-1;-4,-1;-1,4;-7,0;-12,2;0,8;-5,5;-14,7;-12,12;-7,6;-10,7;0,4;-5,3;-9,3;-5,1;-3,8;2,13;1,8;-4,9;0,17;-6,1;-4,8;3,3;-9,3;-4,6;-4,3;-9,-9;-5,-14;-4,-10;-3,-5;-5,-9;-3,-13;-2,-6;-9,-14;-4,-19;-3,-13;0,-12;-2,-10;-14,6;-7,-1;-13,-12;4,-4;-3,-3;-11,-9;-8,-2;-3,-8;-7,-7;-19,2;-16,0;-14,1;-19,-3;-11,-2;-11,-1;-4,-13;-5,-1;-8,1;-10,5;-12,-3;-10,-8;-10,-3;-6,-9;-8,-13;-5,1;-7,-3;-3,4;-6,-1;2,5;-1,2;3,7;4,9;5,2;2,4;7,4;0,4;-1,4;1,3;3,3;2,3;1,2;-1,-7;3,-5;3,-1;3,3;0,6;-2,6;2,4;2,-1;0,3;8,-2;8,0;6,1;7,-7;7,-6;7,-7;3,-3;1,1;-1,4;-1,2;1,8;4,7;6,3;7,2;6,1;5,6;2,3;4,2;0,2;-4,6;-1,3;-4,3;-4,7;-5,-1;-2,3;-1,5;1,6;-1,2;-5,0;-6,3;-1,5;-2,2;-6,0;-4,3;0,4;-5,3;-6,-1;-6,3;-5,0;-7,3;-2,5;0,3;-10,4;-16,5;-9,7;-5,1;-3,-1;-5,4;-7,2;-8,1;-3,0;-2,3;-3,0;-1,3;-5,0;-3,1;-7,0;-3,-6;1,-6;-2,-3;-2,-7;-3,-4;2,-1;-1,-4;1,-2;0,-4;-1,-5;-4,-3;0,-4;-5,-3;-6,-9;-3,-8;-7,-7;-4,-1;-7,-10;-1,-7;1,-6;-6,-11;-5,-4;-5,-2;-3,-6;0,-2;-3,-5;-3,-2;-3,-8;-7,-8;-5,-7;-5,0;2,-5;0,-4;2,-4;-1,-1;-3,4;-2,8;-2,5;-3,2;-3,-4;-5,-4;-7,-15;-1,1;4,11;6,10;8,16;4,5;3,6;9,11;-2,1;0,7;12,9;2,2;3,10;-2,2;1,10;4,12;4,2;5,4;6,12;3,9;5,5;14,9;5,6;6,6;3,3;5,3;2,3;0,4;-6,3;4,2;4,2;2,4;4,5;5,0;10,-3;10,-1;9,-3;5,-1;4,-2;5,0;4,0;4,-2;6,-1;4,-3;4,0;0,3;-1,5;0,6;-2,3;-2,11;-5,11;-6,13;-9,15;-9,11;-11,13;-10,9;-15,9;-10,8;-11,12;-2,5;-2,3;-7,4;-3,4;-3,1;-2,7;-3,4;-2,6;-4,4;-5,12;1,6;6,3;1,3;-3,6;1,3;-1,5;3,6;5,10;3,2;2,5;-1,10;2,8;0,16;2,5;-3,7;-4,7;-6,6;-10,4;-11,5;-11,11;-4,1;-7,8;-4,2;-1,7;5,8;2,5;0,3;2,0;-1,10;-1,4;2,2;-1,4;-5,4;-8,3;-12,6;-4,3;1,4;2,1;-1,5;-2,8;-1,8;-3,5;-7,5;-2,1;-4,5;-3,5;-5,7;-12,11;-7,6;-7,4;-11,4;-5,1;-1,2;-6,-1;-5,2;-11,-2;-6,1;-4,0;-11,4;-8,1;-6,4;-5,0;-4,-3;-3,-1;-5,-4;0,1;-2,-2;1,-6;-4,-7;3,-2;0,-7;-6,-10;-5,-8;-8,-13;-7,-8;-4,-7;-2,-10;-3,-7;-3,-15;0,-12;-1,-6;-4,-4;-5,-8;-6,-12;-2,-7;-8,-9;-1,-8;-1,-6;2,-9;3,-9;1,-5;3,-9;2,-4;6,-6;3,-5;1,-7;0,-6;-3,-3;-3,-6;-2,-6;0,-2;3,-4;-3,-10;-2,-7;-5,-6;1,-2;-1,-3;-3,-8;-8,-10;-10,-10;-7,-9;-6,-10;0,-3;2,-3;3,-8;2,-7;-2,-2;3,-11;2,-8;-4,-6;-5,-2;-2,-5;-2,-1;0,-3;-10,4;-4,-1;-4,3;-8,-1;-5,-6;-4,-7;-7,-7;-7,0;-9,0;-8,2;-8,2;-16,6;-6,3;-9,3;-9,-3;-4,0;-7,-2;-6,0;-12,2;-7,3;-10,4;-2,-1;-3,0;-10,-4;-9,-8;-9,-5;-6,-7;-3,-1;-7,-4;-5,-5;-2,-4;-1,-7;-5,-6;-4,-4;-2,-1;-3,-2;-1,-5;-1,-2;-3,-1;-6,-5;-4,0;-2,-3;0,-2;-3,-2;-1,-2;-1,-8;1,-4;-4,-8;-5,-3;4,-2;5,-7;2,-5;-1,-6;3,-5;2,-9;-2,-10;-1,-5;1,-5;-2,-5;-6,-4;1,-4;0,-5;4,-3;3,-5;0,-3;3,-7;6,-7;3,-1;3,-6;0,-5;4,-7;6,-3;7,-10;5,-4;9,-1;8,-7;5,-3;8,-8;-2,-13;4,-8;1,-6;6,-6;10,-5;8,-4;7,-10;3,-7;7,0;6,5;10,-1;10,2;4,0;10,-5;11,-2;6,-4;10,-3;17,-2;16,-1;5,2;10,-4;10,0;4,2;7,0;11,-5;7,2;0,5;8,-4;1,2;-5,5;0,5;3,2;-1,9;-6,5;1,5;6,0;2,5;4,2;12,3;4,-1;8,2;13,4;5,9;9,2;14,4;11,5;5,-2;5,-5;-3,-8;3,-4;8,-5;6,-1;14,2;3,4;4,0;3,2;10,1;3,3;13,0;10,3;9,3;5,1;8,-3;4,-3;9,-1;7,2;3,5;2,-4;8,3;8,0;5,-2;3,-3;-1,-1;3,-5;2,-7;1,-3;4,-8;5,-7;-1,-8;2,-4;-3,-5;4,-4;-6,1;-9,-2;-7,6;-15,1;-8,-5;-11,-1;-2,4;-7,2;-10,-6;-11,0;-6,-10;-7,-5;5,-8;-6,-5;11,-9;15,-1;4,-7;19,1;12,-6;12,-3;17,0;17,7;14,4;12,-2;9,1;12,-5;1,-5;-2,-6;-6,-4;-6,-1;-3,-3;-13,-9;-12,-4;-8,-5;7,-2;8,-8;-5,-4;14,-4;0,-3;-9,2;-8,1;-6,3;-10,1;-8,3;0,6;5,3;10,-1;-2,4;-11,2;-13,5;-6,-2;2,-4;-10,-3;1,-2;10,-4;-3,-2;-16,-2;0,-4;-10,1;-3,6;-8,7;0,3;-5,2;-3,-1;-2,12;-6,4;-3,7;3,6;1,4;9,3;-2,2;-12,1;-4,3;-8,5;-4,-4;1,-2;-7,-1;-5,0;-12,2;7,6;-5,1;-6,0;-5,-5;-2,2;3,6;5,5;-4,2;5,5;5,3;0,5;-9,-2;3,5;-6,1;4,9;-7,0;-8,-4;-4,-8;-2,-7;-4,-5;-5,-5;0,-3;-2,-1;0,-2;-6,-4;-1,-4;1,-7;1,-3;-1,-2;-2,-1;-3,-3;-5,-2;-9,-3;-6,-4;-9,-3;-8,-7;2,-1;-5,-4;0,-4;-6,-1;-3,4;-3,-3;0,-4;2,-1;-8,-1;-8,3;1,5;-1,3;3,5;9,5;5,8;11,8;8,0;3,3;-3,2;9,3;7,3;9,5;1,2;-2,4;-6,-5;-8,-1;-4,6;7,4;-1,5;-5,1;-5,8;-4,1;0,-3;2,-6;2,-2;-4,-5;-3,-5;-4,-2;-3,-4;-6,-2;-5,-4;-7,-1;-8,-4;-9,-7;-7,-5;-3,-10;-5,-1;-8,-4;-5,2;-6,4;-4,1;-9,6;-19,-3;-15,3;-1,6;0,6;-9,7;-13,2;-1,3;-6,6;-4,8;4,6;-6,4;-2,7;-7,2;-7,7;-13,0;-10,0;-6,4;-4,4;-5,-1;-3,-4;-3,-5;-10,-2;-4,3;-5,-2;-5,1;2,-8;-1,-6;-5,-1;-2,-3;1,-7;4,-4;0,-4;2,-6;0,-4;-2,-3;0,-4;0,-7;-4,-4;14,-7;12,1;14,0;11,2;8,-1;16,1;5,-6;2,-20;-10,-11;-8,-5;-15,-4;-1,-7;13,-2;17,3;-3,-12;9,5;23,-8;3,-8;9,-2;8,-2;5,-3;9,-15;14,-4;8,0;2,-2;8,0;2,2;7,-5;-2,-4;-1,-6;-4,-5;0,-10;2,-3;2,-3;9,-1;4,-2;8,-3;-1,5;-2,3;1,3;5,1;-2,4;-3,-1;-8,7;3,5;0,4;10,2;0,4;11,-2;5,-3;11,4;5,3;7,-3;16,-4;12,-4;10,2;1,3;10,0;2,-5;14,-3;-2,-8;0,-8;5,-6;9,-4;8,8;8,0;2,-8;1,-6;-3,1;-7,-3;-1,-6;13,-3;13,-1;10,2;11,-1;11,-5;-10,-5;-18,1;-18,3;-16,3;-6,-6;-10,-3;2,-10;-4,-9;4,-6;9,-6;23,-11;7,-2;-1,-4;-14,-5;-17,3;-10,7;2,6;-16,8;-20,9;-7,14;7,7;10,5;-9,11;-11,3;-4,17;-5,9;-12,-1;-6,8;-12,0;-3,-9;-8,-11;-8,-15;-6,-6;-20,12;-13,2;-14,-5;-4,-11;-3,-23;9,-6;27,-9;19,-10;19,-14;24,-19;16,-8;28,-12;22,-5;16,1;15,-8;19,0;18,-2;31,7;-13,3;11,6;10,-3;17,6;27,2;38,12;8,4;0,7;-11,5;-16,3;-45,-8;-7,2;16,7;1,15;13,3;8,2;1,-4;-6,-5;7,-3;24,6;8,-3;-6,-7;23,-10;9,1;10,3;5,-7;-8,-6;5,-6;-7,-6;28,4;5,5;-12,1;0,6;7,3;16,-2;2,-6;21,-5;35,-9;8,1;-10,6;12,1;7,-3;19,-1;15,-4;11,6;12,-6;-11,-6;6,-4;29,4;14,3;36,11;7,-5;-10,-5;-1,-3;-12,-1;4,-4;-6,-8;0,-3;18,-9;7,-9;7,-2;27,2;2,6;-10,8;7,3;3,7;-2,14;11,6;-5,7;-19,14;11,1;4,-3;11,-3;3,-5;9,-5;-6,-5;4,-7;-11,-1;-2,-5;8,-10;-13,-8;18,-7;-2,-7;5,-1;5,6;-4,10;11,1;-5,-7;17,-4;21,0;18,6;-9,-9;-1,-10;18,-3;24,1;21,-1;-8,-6;12,-6;11,0;20,-5;26,-2;3,-2;27,-1;8,2;22,-5;19,0;2,-5;10,-4;24,-4;17,3;-14,3;23,1;2,5;10,-2;29,0;22,5;8,4;-2,5;-11,3;-26,5;-8,3;12,2;15,2;9,-2;5,7;5,-3;16,-2;32,2;2,5;42,1;1,-7;21,1;16,0;16,6;5,6;-6,4;12,8;16,4;10,-10;16,4;17,-3;19,4;7,-3;17,1;-8,-9;14,-4;90,6;9,6;26,8;40,-2;20,1;8,4;-1,8;12,3;14,-2;18,-1;18,2;19,-1;18,9;12,-3;-8,-7;5,-4;31,3;21,-1;29,5;14,4|2291,487;5,7;5,1;3,2;-8,1;-2,8;-2,4;-3,2;0,5;3,7;9,2;7,5;15,2;15,-3;1,-2;-2,-7;2,-11;-8,-3;3,-7;-7,0;2,-9;10,3;8,-4;-7,-6;-3,-5;-8,2;-1,8;-3,-7;-1,-2;3,-4;-2,-4;-12,-3;-4,-9;-6,-3;0,-3;10,1;0,-7;9,-2;8,1;2,-9;-2,-7;-10,1;-8,-2;-12,4;-9,2;-5,6;-9,2;-10,10;9,9;-1,7;11,12;5,5|844,209;-7,3;-13,-3;-8,1;-14,-4;9,-3;7,-4;10,2;6,2;3,2;7,4|0,185;0,7;-11,0;-2,-3;13,-4|0,185;1,-1;9,0;14,3;-1,2;-10,2;-13,1;0,-7|895,205;0,10;13,-8;12,7;-3,7;10,7;10,-7;7,-9;1,-11;14,1;15,1;13,5;1,5;-8,6;7,5;-1,5;-19,7;-14,1;-11,-3;-3,5;-9,9;-3,4;-12,7;-14,1;-8,4;-1,6;-11,2;-13,8;-10,11;-4,8;-1,12;15,1;4,10;5,7;14,-2;19,4;10,4;7,5;12,3;11,4;16,1;11,1;-1,8;3,10;7,11;15,10;8,-3;5,-11;-5,-15;-7,-6;16,-4;11,-7;6,-7;-1,-7;-7,-9;-12,-7;12,-11;-5,-9;-3,-15;7,-3;17,3;10,1;9,-2;9,3;12,6;3,4;18,0;0,9;3,12;9,2;7,6;15,-6;10,-11;6,-4;8,9;13,12;11,12;-4,7;13,5;9,6;16,3;7,3;4,8;7,2;4,3;1,12;-7,3;-7,4;-17,3;-12,9;-17,1;-22,-2;-15,0;-10,1;-8,7;-13,4;-15,14;-11,9;8,-2;16,-13;21,-8;15,-1;9,5;-9,6;3,11;3,8;13,5;17,-2;10,-11;0,7;7,4;-12,6;-23,6;-9,4;-12,8;-7,-1;-1,-9;18,-8;-16,0;-11,2;1,3;-10,5;-11,3;-10,3;-6,7;-1,1;0,6;3,5;4,0;-1,-3;3,2;-1,3;-6,1;-5,0;-8,2;-4,0;-6,1;-8,3;15,-2;3,2;-14,3;-7,0;0,-2;-3,3;3,1;-2,7;-7,8;-1,-3;-2,0;-3,-3;2,5;2,2;0,4;-3,4;-5,8;-1,-1;3,-6;-5,-4;-2,-8;-1,4;2,6;-7,-1;7,3;0,9;3,1;1,3;2,10;-7,8;-10,3;-7,6;-5,0;-5,4;-1,3;-11,7;-6,5;-4,6;-2,7;2,7;3,8;5,7;0,5;4,11;0,7;0,4;-3,6;-3,1;-5,-1;-1,-4;-4,-3;-5,-8;-5,-8;-2,-4;2,-7;-2,-5;-8,-8;-4,-2;-10,5;-2,-1;-5,-5;-6,-2;-11,1;-9,-1;-8,1;-4,1;2,3;0,4;2,2;-2,1;-4,-1;-4,2;-7,0;-7,-6;-9,1;-7,-2;-6,1;-9,2;-9,8;-10,4;-5,5;-3,4;0,7;1,5;2,3;-4,9;-2,7;-1,14;-1,5;2,5;3,5;2,8;7,7;2,6;4,5;11,2;4,5;9,-3;7,-1;8,-2;6,-2;6,-4;3,-6;0,-8;2,-3;7,-3;11,-2;8,0;6,0;3,2;0,5;-6,5;-2,7;2,1;-2,5;-2,7;-3,-2;-2,0;0,1;2,1;0,2;-2,5;1,1;-1,4;1,1;-2,5;-2,2;-1,1;-2,3;3,2;1,-2;3,2;1,0;2,-2;3,0;1,1;1,0;5,0;5,0;3,-1;1,-1;3,0;3,1;2,0;2,-1;5,1;1,1;3,2;3,2;4,1;3,3;-1,1;-1,2;1,4;-2,3;-1,4;-1,5;1,2;0,5;-1,1;-1,4;0,3;-2,2;1,3;1,2;3,5;4,4;5,4;3,4;0,2;4,0;1,0;3,2;5,-1;4,-2;6,-2;3,-3;6,0;-1,1;6,1;4,2;4,3;3,2;6,1;7,-7;4,-1;0,-4;2,-8;6,-5;6,0;1,-2;8,1;8,-5;4,-3;4,-4;4,0;3,3;-2,3;-1,3;-5,1;3,4;0,6;-5,5;4,8;4,0;3,-8;-4,-3;0,-8;12,-4;-1,-4;4,-4;3,7;7,1;7,5;0,3;9,1;11,-1;5,4;8,1;6,-3;0,-2;12,-1;12,0;-8,3;3,5;8,0;8,5;1,8;5,0;4,2;7,4;6,7;0,5;4,0;6,5;4,3;12,2;1,-2;8,0;10,2;4,2;7,2;11,8;1,4;4,0;2,6;6,17;5,2;1,7;-8,8;3,3;18,1;0,10;8,-6;12,3;17,7;5,5;-2,6;12,-3;19,5;15,0;15,8;13,11;7,3;9,0;4,4;3,12;2,6;-4,17;-5,6;-14,14;-7,12;-7,8;-3,1;-3,7;1,19;-3,15;-1,7;-3,4;-2,13;-10,13;-1,10;-9,5;-2,6;-11,0;-15,4;-8,4;-11,3;-11,8;-9,10;-1,7;1,6;-2,10;-2,5;-7,5;-11,18;-9,8;-7,4;-4,10;-7,6;-4,6;-11,6;-8,-2;-5,1;-9,-5;-7,1;-6,-6;-1,5;13,9;-2,7;7,4;-1,5;-9,13;-15,5;-20,2;-11,-1;2,6;-2,8;2,5;-6,3;-11,2;-9,-4;-4,3;1,10;7,3;5,-4;3,6;-9,3;-8,6;-1,10;-3,5;-9,0;-8,6;-3,7;10,7;10,2;-4,9;-12,6;-6,12;-9,4;-4,4;3,11;6,6;-4,-1;-9,0;-4,2;-9,4;-2,9;-4,1;-12,-4;-11,-7;-12,-5;-4,-7;3,-6;-5,-6;-1,-17;4,-10;11,-8;-15,-3;9,-8;3,-17;12,4;5,-21;-7,-3;-3,13;-6,-2;3,-14;3,-19;5,-6;-3,-10;-1,-11;4,-1;6,-16;7,-16;5,-15;-3,-15;3,-8;-1,-12;6,-13;2,-19;3,-21;3,-22;-1,-16;-2,-15;-10,-5;-1,-4;-19,-10;-18,-11;-8,-7;-4,-8;1,-3;-8,-13;-10,-18;-9,-20;-4,-5;-4,-7;-7,-7;-8,-4;4,-4;-5,-10;3,-7;8,-6;5,-7;-2,-5;-4,5;-6,-5;2,-2;-1,-9;3,-2;2,-6;4,-7;-1,-4;6,-2;6,-4;-1,-3;4,-1;-1,-5;3,-3;5,-1;4,-6;4,-5;-4,-3;2,-6;-2,-9;2,-2;-2,-9;-4,-5;-3,-3;-2,-6;2,-2;-2,-1;-2,-3;-5,-3;-5,1;-2,3;-4,3;-2,0;-1,2;5,6;-3,1;-1,1;-5,1;-2,-6;-1,2;-3,-1;-2,-4;-4,-1;-3,-1;-4,0;0,2;-2,-1;-5,-2;-2,-3;1,-1;0,-3;-3,-2;-4,-2;-3,-1;-1,-3;-3,-2;1,3;-2,2;-2,-2;-4,-1;-1,-2;0,-3;1,-4;-2,-1;2,-2;-4,-3;-4,-4;-2,-3;-5,-4;-5,-4;1,-2;2,2;1,-1;-2,-3;-3,-1;-1,3;-6,-1;-3,-1;-5,-2;-5,0;-3,-2;-5,-2;-6,0;-5,-2;-5,-4;-12,-11;-5,-3;-8,-3;-6,1;-8,3;-5,1;-7,-2;-7,-2;-9,-5;-8,-1;-11,-5;-9,-4;-2,-3;-6,-1;-10,-3;-4,-4;-11,-6;-5,-6;-2,-5;3,-1;-1,-3;2,-3;0,-3;-3,-5;-1,-4;-3,-5;-9,-10;-10,-7;-5,-7;-9,-4;-1,-2;1,-6;-5,-3;-6,-5;-2,-7;-6,0;-6,-6;-4,-5;-1,-3;-5,-7;-4,-8;1,-4;-8,-4;-3,1;-6,-3;-1,4;1,5;1,7;4,4;7,7;2,3;1,0;2,4;1,0;2,6;3,3;3,3;6,5;3,10;3,4;3,5;0,5;5,0;4,5;4,4;0,2;-5,4;-1,0;-3,-6;-7,-6;-7,-5;-5,-2;0,-8;-1,-5;-5,-3;-7,-5;-1,2;-2,-3;-7,-2;-6,-6;1,-1;4,1;4,-4;0,-5;-7,-7;-6,-3;-4,-6;-4,-6;-4,-8;-4,-9;-2,-5;-6,-6;-5,-1;-1,-3;-6,-1;-3,-2;-10,-1;-2,-2;-1,-6;-10,-10;-8,-14;0,-2;-5,-3;-7,-9;-2,-8;-5,-5;2,-8;0,-9;-3,-8;4,-9;2,-18;-2,-14;-3,-8;-3,-5;1,-2;15,4;5,9;3,-3;-2,-8;-3,-8;-2,0;-19,-10;-7,-4;-18,-4;-6,-9;2,-6;-13,-5;-2,-8;-12,-7;0,-5;-6,-4;-9,-3;-2,-9;-13,-8;-6,-9;-9,-1;-16,0;-12,-3;-21,-10;-9,-2;-18,-4;-14,1;-19,-5;-12,-4;-11,2;2,7;-6,1;-11,2;-9,3;-11,2;-2,-5;5,-10;11,-3;-3,-3;-13,6;-7,6;-14,7;7,5;-9,8;-11,4;-10,3;-3,4;-15,5;-3,5;-12,4;-7,0;-9,2;-10,4;-9,3;-17,3;-1,-2;11,-4;9,-3;11,-6;12,-1;5,-4;14,-6;2,-2;8,-4;1,-7;6,-6;-12,3;-3,-2;-6,4;-6,-5;-3,3;-4,-5;-10,4;-6,0;-1,-6;2,-3;-6,-4;-13,2;-9,-5;-6,-2;-1,-6;-7,-4;4,-6;8,-5;3,-5;8,-1;7,1;8,-4;8,0;7,-3;-2,-4;-5,-2;7,-4;-6,0;-11,2;-3,3;-7,-3;-15,2;-14,-3;-4,-4;-13,-6;14,-4;22,-5;8,0;-1,5;21,0;-8,-6;-12,-4;-7,-5;-10,-4;-14,-4;6,-5;18,0;12,-5;3,-5;10,-4;10,-1;19,-5;9,1;15,-6;15,3;8,4;4,-2;17,1;-1,2;16,2;10,-1;21,3;19,1;8,1;13,-2;15,3;11,2;19,2;16,5;10,1;9,-4;12,-3;15,1;15,-4;16,-3;7,4;7,-2;3,-5;7,1;16,9;14,-7;1,8;12,-2;4,-3;12,1;16,4;23,4;14,2;10,-1;13,5;-14,5;18,2;27,-1;9,-2;10,6;11,-5;-10,-4;6,-4;12,0;9,-1;8,2;10,6;11,-1;17,5;16,-2;15,0;-2,-6;9,-2;16,4;0,9;6,-8;8,0;5,-10;-11,-6;-12,-4;1,-11;12,-7;13,1;10,5;14,11;-9,5;19,2|658,169;-5,4;23,-3;13,5;12,-5;9,4;8,9;5,-4;-7,-10;9,-1;10,1;11,4;6,10;3,7;17,5;18,5;-1,4;-16,1;6,4;-3,3;-18,-1;-18,-3;-11,1;-19,3;-30,2;-13,1;-6,-5;-13,-3;-9,1;-12,-8;6,-1;16,-1;14,0;13,-2;-19,-2;-22,1;-14,0;-5,-4;23,-4;-16,0;-17,-3;8,-7;7,-4;27,-6;10,2|755,166;-9,6;-15,-7;3,-1;13,0;8,2|1037,169;0,3;-10,-1;-11,0;-11,2;-3,-1;-11,-5;1,-4;4,-1;23,1;18,6|934,168;8,7;9,-8;26,-5;17,11;-2,6;20,-3;10,-4;22,6;14,4;1,5;19,-3;10,7;24,4;9,4;9,9;-18,5;23,6;16,3;15,9;15,0;-3,7;-17,12;-12,-4;-16,-10;-13,1;-1,6;10,6;14,5;4,2;6,10;-3,7;-13,-2;-25,-8;14,8;11,6;1,4;-27,-4;-21,-6;-12,-5;3,-3;-15,-5;-14,-5;0,3;-29,2;-9,-4;7,-7;19,0;20,-2;-3,-3;4,-5;12,-10;-2,-4;-4,-4;-15,-5;-21,-3;7,-2;-11,-7;-9,0;-8,-4;-5,3;-18,2;-36,-3;-22,-3;-16,-1;-8,-4;10,-4;-14,0;-3,-10;8,-9;10,-4;26,-3;-8,6|796,162;12,2;18,-2;3,3;-10,5;16,4;-2,9;-17,4;-9,-1;-7,-3;-25,-8;0,-3;21,1;-11,-7;11,-4|3236,168;-15,0;-21,-1;-1,-1;9,-4;13,-1;14,4;1,3|868,172;-11,8;-11,-1;-6,-8;0,-5;5,-5;10,-2;21,0;19,2;-15,9;-12,2|595,186;-26,5;-5,-4;-23,-6;3,-3;8,-8;9,-7;-10,-6;34,-1;14,2;25,0;10,3;11,4;-13,3;-24,7;-13,7;0,4|3307,149;-11,4;-16,-1;-19,-4;3,-3;18,2;25,2|864,150;-6,4;-14,-1;-12,-2;5,-5;14,-2;9,3;4,3|3251,144;-8,8;-37,0;-16,2;-20,-7;5,-6;13,-2;27,0;36,5|815,133;8,4;0,6;-5,7;-16,1;-11,-2;0,-5;-16,0;-1,-7;11,0;15,-3;14,0;1,-1|718,138;4,4;9,-2;10,0;2,5;-6,5;-34,1;-25,5;-15,0;-2,-3;21,-5;-45,2;-14,-2;14,-10;9,-3;28,4;18,6;17,0;-14,-9;9,-4;10,1;4,5|2375,193;-6,1;-32,-2;-3,-4;-18,-3;-1,-5;10,-2;-1,-6;20,-8;-9,-2;24,-8;-3,-5;23,-5;33,-7;33,-1;17,-4;20,-1;7,4;-7,3;-36,5;-30,4;-31,10;-15,10;-16,9;2,9;19,8|853,129;11,3;20,0;9,3;-3,4;12,3;6,2;14,0;14,1;16,-2;20,-1;17,1;10,4;3,4;-7,2;-14,3;-13,-2;-29,2;-20,0;-17,-1;-26,-3;-4,-6;-1,-5;-10,-4;-21,-1;-11,-4;4,-4;20,1|638,124;-1,7;-8,4;-9,0;-19,4;-16,2;-14,-2;17,-8;21,-6;15,0;14,-1|862,125;-5,0;-19,-1;-2,-2;20,0;7,2;-1,1|698,123;-19,3;-14,-3;8,-4;14,-1;14,2;-3,3|2047,121;-22,5;-18,-3;7,-2;-6,-4;21,-2;4,4;14,2|703,114;-12,2;-16,0;0,-2;10,-3;5,1;13,2|842,119;-15,3;-8,-3;-5,-4;0,-4;13,1;5,0;12,4;-2,3|799,117;4,4;-16,-1;-16,-3;-23,-1;10,-3;-12,-2;-1,-4;20,1;27,4;7,5|2851,117;-57,4;19,-13;8,-1;7,0;26,6;-3,4|1983,103;32,7;-25,4;-5,8;-9,2;-5,8;-12,0;-21,-6;9,-3;-15,-3;-20,-9;-8,-8;28,-3;5,3;14,0;4,-3;15,-1;13,4|2054,96;20,3;-15,6;-29,1;-29,-2;-2,-2;-14,-1;-11,-4;31,-3;14,2;10,-3;25,3|2311,95;-13,1;-9,1;-1,1;-12,2;-11,-2;6,-4;-23,0;20,-2;15,0;2,3;6,-3;9,-1;15,2;-4,2|2799,111;-21,1;-28,-2;-17,-4;-8,-7;-13,-2;26,-7;21,-3;20,6;23,9;-3,9|930,103;12,4;-14,3;-18,7;-18,1;-21,-1;-11,-5;1,-3;8,-3;-19,0;-11,-3;-6,-5;7,-4;7,-3;10,-1;-4,-2;23,-1;13,6;17,2;16,2;8,6|1115,69;27,1;21,1;18,3;0,2;-24,5;-25,2;-9,2;22,0;-23,6;-17,3;-17,8;-20,2;-7,2;-30,1;14,1;-7,2;8,5;-9,3;-16,3;-5,4;-14,3;2,2;17,0;0,2;-27,6;-26,-3;-29,2;-15,-1;-19,-1;-1,-5;18,-2;-5,-7;7,-1;26,5;-13,-7;-17,-2;8,-4;18,-2;3,-3;-14,-4;-4,-6;27,1;8,1;16,-4;-23,-1;-35,1;-18,-4;-8,-4;-12,-3;-2,-3;15,-2;12,0;19,-2;15,-4;12,1;11,3;8,-6;13,-1;18,-1;30,-1;6,1;29,-1;21,0;22,1|1529,65;63,8;-19,4;-38,0;-54,1;5,2;35,-1;31,3;19,-3;8,4;-11,5;26,-3;48,-4;30,2;6,4;-41,7;-5,3;-32,1;23,1;-12,7;-8,6;0,12;12,6;-15,1;-17,3;19,5;2,9;-11,0;13,9;-22,1;12,4;-4,3;-14,2;-14,0;13,7;0,4;-20,-4;-5,3;14,2;13,6;3,8;-17,2;-8,-4;-12,-5;3,6;-12,6;27,0;14,1;-27,8;-27,8;-30,4;-11,0;-10,4;-14,10;-22,7;-6,1;-14,2;-14,2;-9,7;0,7;-5,6;-16,8;4,8;-5,8;-5,10;-14,1;-15,-9;-20,0;-9,-5;-7,-10;-17,-12;-5,-7;-2,-9;-14,-9;4,-7;-7,-4;10,-12;15,-3;4,-4;2,-8;-11,3;-6,2;-9,1;-12,-3;-1,-7;4,-5;10,0;20,2;-17,-6;-9,-3;-10,1;-8,-3;11,-9;-6,-4;-8,-7;-12,-10;-13,-4;0,-4;-27,-6;-21,-1;-27,1;-24,0;-12,-3;-17,-6;26,-3;20,-1;-42,-2;-23,-4;1,-4;38,-5;37,-5;4,-4;-27,-3;9,-4;34,-7;15,-1;-4,-5;23,-2;31,-2;31,0;11,3;26,-5;24,3;14,1;21,3;-24,-5;1,-4;34,-6;35,0;13,-3;35,-1;80,1";

// src/blocks/geo.ts
var rings = null;
function loadRings() {
  if (rings) return rings;
  rings = LAND.split("|").map((r) => {
    const pts = r.split(";").map((p2) => p2.split(",").map(Number));
    const out = new Float64Array(pts.length * 2);
    let x = 0;
    let y = 0;
    pts.forEach(([a, b2], i) => {
      if (i === 0) {
        x = a;
        y = b2;
      } else {
        x += a;
        y += b2;
      }
      out[i * 2] = x;
      out[i * 2 + 1] = y;
    });
    return out;
  });
  return rings;
}
function landMask(lonMin, lonMax, latMin, latMax, W, H) {
  const mask = new Uint8Array(W * H);
  const sx = W / (lonMax - lonMin);
  const sy = H / (latMax - latMin);
  const edges = [];
  for (const ring of loadRings()) {
    const n = ring.length / 2;
    for (const off of [-3600, 0, 3600]) {
      let minX = Infinity;
      let maxX = -Infinity;
      let minY = Infinity;
      let maxY = -Infinity;
      const px = [];
      const py = [];
      for (let i = 0; i < n; i++) {
        const lon = (ring[i * 2] + off) / 10 - 180;
        const lat = 90 - ring[i * 2 + 1] / 10;
        const X = (lon - lonMin) * sx;
        const Y = (latMax - lat) * sy;
        px.push(X);
        py.push(Y);
        minX = Math.min(minX, X);
        maxX = Math.max(maxX, X);
        minY = Math.min(minY, Y);
        maxY = Math.max(maxY, Y);
      }
      if (maxX < 0 || minX > W || maxY < 0 || minY > H) continue;
      for (let i = 0; i < n; i++) {
        const j = (i + 1) % n;
        if (py[i] !== py[j]) edges.push([px[i], py[i], px[j], py[j]]);
      }
    }
  }
  for (let y = 0; y < H; y++) {
    const yc = y + 0.5;
    const xs = [];
    for (const [x0, y0, x1, y1] of edges) {
      if (y0 <= yc && y1 > yc || y1 <= yc && y0 > yc) xs.push(x0 + (yc - y0) / (y1 - y0) * (x1 - x0));
    }
    xs.sort((a, b2) => a - b2);
    for (let k = 0; k + 1 < xs.length; k += 2) {
      const a = Math.max(0, Math.ceil(xs[k] - 0.5));
      const b2 = Math.min(W - 1, Math.floor(xs[k + 1] - 0.5));
      for (let x = a; x <= b2; x++) mask[y * W + x] = 1;
    }
  }
  return mask;
}
var TONE = { good: "good", warn: "warn", bad: "bad", info: "info", neutral: "neutral" };
function geoMap(el, width2) {
  const pts = el.props.points ?? [];
  const links = el.props.links ?? [];
  const anchors = /* @__PURE__ */ new Map();
  const head = el.props.title ? [fromRows(width2, [textCells(truncateText(String(el.props.title), width2), "chart.title")])] : [];
  const cols = Math.max(24, Math.min(width2, 84));
  const W = cols * 2;
  const lats = pts.map((p2) => p2.props.lat);
  const lons = pts.map((p2) => p2.props.lon);
  let lonMin = Math.min(...lons);
  let lonMax = Math.max(...lons);
  let latMin = Math.min(...lats);
  let latMax = Math.max(...lats);
  const padL = Math.max(6, (lonMax - lonMin) * 0.2);
  const padA = Math.max(4, (latMax - latMin) * 0.25);
  lonMin -= padL;
  lonMax += padL;
  latMin -= padA;
  latMax += padA;
  if (lonMax - lonMin < 24) {
    const c = (lonMin + lonMax) / 2;
    lonMin = c - 12;
    lonMax = c + 12;
  }
  let sx = W / (lonMax - lonMin);
  let rowsN = Math.ceil((latMax - latMin) * sx / 4);
  if (rowsN > 22) {
    sx = 22 * 4 / (latMax - latMin);
    const c = (lonMin + lonMax) / 2;
    lonMin = c - W / sx / 2;
    lonMax = c + W / sx / 2;
    rowsN = 22;
  }
  if (rowsN < 9) {
    const need = 9 * 4 / sx;
    const c = (latMin + latMax) / 2;
    latMin = c - need / 2;
    latMax = c + need / 2;
    rowsN = 9;
  }
  if (latMax > 90) {
    latMin -= latMax - 90;
    latMax = 90;
  }
  if (latMin < -90) {
    latMax += -90 - latMin;
    latMin = -90;
  }
  const H = rowsN * 4;
  const mask = landMask(lonMin, lonMax, latMin, latMax, W, H);
  const d = new Dots(cols, rowsN);
  const at2 = (x, y) => x < 0 || y < 0 || x >= W || y >= H ? 0 : mask[y * W + x];
  for (let y = 0; y < H; y++)
    for (let x = 0; x < W; x++) {
      if (!mask[y * W + x]) continue;
      const edge = !at2(x - 1, y) || !at2(x + 1, y) || !at2(x, y - 1) || !at2(x, y + 1);
      if (edge) d.set(x, y, 1);
      else if ((x + y) % 2 === 0) d.set(x, y, 0);
    }
  const proj = (lat, lon) => [(lon - lonMin) / (lonMax - lonMin) * W, (latMax - lat) / (latMax - latMin) * H];
  const byLabel = new Map(pts.map((p2) => [String(p2.props.label), p2]));
  for (const [a, b2] of links) {
    const pa = byLabel.get(a);
    const pb = byLabel.get(b2);
    if (!pa || !pb) continue;
    const [x0, y0] = proj(pa.props.lat, pa.props.lon);
    const [x1, y1] = proj(pb.props.lat, pb.props.lon);
    const steps = Math.ceil(Math.hypot(x1 - x0, y1 - y0));
    for (let s = 0; s <= steps; s++) if (Math.floor(s / 3) % 2 === 0) d.set(x0 + (x1 - x0) * s / (steps || 1), y0 + (y1 - y0) * s / (steps || 1), 2);
  }
  const grid = d.rows2cells((o) => o === 0 ? "map.land" : o === 1 ? "map.coast" : o === 2 ? "map.link" : "");
  const rows = grid.map((r) => r.slice());
  const targets2 = [];
  const taken = /* @__PURE__ */ new Set();
  const free = (x, y, w) => {
    if (y < 0 || y >= rowsN || x < 0 || x + w > cols) return false;
    for (let k = 0; k < w; k++) if (taken.has(`${x + k},${y}`)) return false;
    return true;
  };
  const unlabeled = [];
  pts.forEach((p2, i) => {
    const [dx, dy] = proj(p2.props.lat, p2.props.lon);
    const cx = Math.max(0, Math.min(cols - 1, Math.floor(dx / 2)));
    const cy = Math.max(0, Math.min(rowsN - 1, Math.floor(dy / 4)));
    const role = `map.pin.${TONE[p2.props.tone ?? "info"] ?? "info"}`;
    rows[cy][cx] = cell("●", role);
    taken.add(`${cx},${cy}`);
    const label = truncateText(String(p2.props.label), 18);
    const lw = textWidth(label);
    const tries = [[cx + 2, cy], [cx - 1 - lw, cy], [cx - Math.floor(lw / 2), cy - 1], [cx - Math.floor(lw / 2), cy + 1], [cx + 2, cy - 1], [cx + 2, cy + 1]];
    let placed = null;
    for (const [lx, ly] of tries) if (free(lx, ly, lw)) {
      placed = [lx, ly];
      break;
    }
    let rect = { x: cx, y: cy, w: 1, h: 1 };
    if (placed) {
      const [lx, ly] = placed;
      textCells(label, "map.label").forEach((c, k) => {
        rows[ly][lx + k] = c;
        taken.add(`${lx + k},${ly}`);
      });
      const x0 = Math.min(cx, lx);
      rect = { x: x0, y: Math.min(cy, ly), w: Math.max(cx + 1, lx + lw) - x0, h: Math.abs(ly - cy) + 1 };
    } else unlabeled.push(String(p2.props.label));
    const id = `geo:${i}`;
    targets2.push({ id, kind: "node", rect, label: `${p2.props.label}  ${Number(p2.props.lat).toFixed(2)}, ${Number(p2.props.lon).toFixed(2)}` });
    anchors.set(String(p2.props.label), { rect, targetId: id });
  });
  for (const [a, b2] of links) {
    const pa = byLabel.get(a);
    const pb = byLabel.get(b2);
    if (!pa || !pb) continue;
    const [x0, y0] = proj(pa.props.lat, pa.props.lon);
    const [x1, y1] = proj(pb.props.lat, pb.props.lon);
    anchors.set(`${a}>${b2}`, { rect: { x: Math.max(0, Math.min(cols - 3, Math.floor((x0 + x1) / 4) - 1)), y: Math.max(0, Math.min(rowsN - 1, Math.floor((y0 + y1) / 8))), w: 3, h: 1 } });
  }
  const map = fromRows(width2, rows, targets2);
  const notes = [];
  if (unlabeled.length) notes.push(fromRows(width2, [textCells(truncateText(`also: ${unlabeled.join(", ")}`, width2), "text.muted")]));
  const out = vstack([...head, map, ...notes], 0, width2);
  for (const [, a] of anchors) a.rect = { ...a.rect, y: a.rect.y + head.length };
  return { block: out, anchors };
}

// src/blocks/sequence.ts
var ICON = { actor: "⚇", service: "◇", database: "◎", queue: "≡", external: "◌" };
function sequence(el, width2, path) {
  const parts = el.props.participants ?? [];
  const idx = new Map(parts.map((p2, i) => [String(p2.props.id), i]));
  const numbered = el.props.numbered !== false;
  const anchors = /* @__PURE__ */ new Map();
  const evs = [];
  let n = 0;
  let maxDepth = 0;
  const walk = (steps, depth) => {
    for (const s of steps ?? []) {
      if (s.type === "SeqMessage") evs.push({ t: "msg", from: idx.get(s.props.from) ?? 0, to: idx.get(s.props.to) ?? 0, label: String(s.props.label ?? ""), style: s.props.style ?? "sync", id: s.props.id, n: ++n, depth });
      else if (s.type === "SeqNote") evs.push({ t: "note", over: idx.get(s.props.over) ?? 0, to: s.props.to !== void 0 ? idx.get(s.props.to) : void 0, text: String(s.props.text ?? ""), depth });
      else if (s.type === "SeqGroup") {
        if (depth >= 3) {
          walk(s.props.steps, depth);
          continue;
        }
        maxDepth = Math.max(maxDepth, depth + 1);
        evs.push({ t: "open", kind: s.props.kind, label: String(s.props.label ?? ""), depth });
        walk(s.props.steps, depth + 1);
        if (s.props.elseSteps && s.props.elseSteps.length) {
          evs.push({ t: "else", label: String(s.props.elseLabel ?? ""), depth });
          walk(s.props.elseSteps, depth + 1);
        }
        evs.push({ t: "close", depth });
      }
    }
  };
  walk(el.props.steps ?? [], 0);
  const layout3 = (cap, headCap) => {
    const heads2 = parts.map((p2) => {
      const label = truncateText(String(p2.props.label ?? ""), headCap);
      return { label, icon: ICON[p2.props.kind ?? "service"] ?? "◇", w: textWidth(label) + 6 };
    });
    const gap = heads2.slice(1).map((h, i) => Math.ceil((heads2[i].w + h.w) / 2) + 2);
    const lw = (e2) => textWidth(truncateText(e2.label, cap)) + (numbered ? String(e2.n).length + 2 : 0);
    const spans = evs.filter((e2) => e2.t === "msg" && e2.from !== e2.to).sort((a, b2) => Math.abs(a.from - a.to) - Math.abs(b2.from - b2.to));
    for (const m of spans) {
      const lo = Math.min(m.from, m.to);
      const hi = Math.max(m.from, m.to);
      const need = lw(m) + 6;
      let sum = 0;
      for (let j = lo; j < hi; j++) sum += gap[j];
      if (sum < need) gap[hi - 1] += need - sum;
    }
    let rightExtra = 0;
    let leftExtra = 0;
    for (const e2 of evs) {
      if (e2.t === "msg" && e2.from === e2.to) {
        const need = lw(e2) + 8;
        if (e2.from < parts.length - 1) gap[e2.from] = Math.max(gap[e2.from], need);
        else rightExtra = Math.max(rightExtra, need);
      } else if (e2.t === "note") {
        const nw = Math.min(30, textWidth(e2.text) + 4);
        const half = Math.ceil(nw / 2) + 2;
        if (e2.to === void 0 || e2.to === e2.over) {
          if (e2.over > 0) gap[e2.over - 1] = Math.max(gap[e2.over - 1], half + Math.ceil(heads2[e2.over - 1].w / 2));
          else leftExtra = Math.max(leftExtra, half);
          if (e2.over < parts.length - 1) gap[e2.over] = Math.max(gap[e2.over], half + Math.ceil(heads2[e2.over + 1].w / 2));
          else rightExtra = Math.max(rightExtra, half);
        }
      }
    }
    const margin = 2 * maxDepth + 1;
    const x2 = [];
    x2.push(margin + Math.max(Math.ceil(heads2[0].w / 2), leftExtra));
    for (let i = 1; i < parts.length; i++) x2.push(x2[i - 1] + gap[i - 1]);
    const total2 = x2[x2.length - 1] + Math.max(Math.ceil(heads2[heads2.length - 1].w / 2), rightExtra) + margin + 1;
    return { heads: heads2, x: x2, total: total2, margin };
  };
  let lay = layout3(48, 22);
  for (const [cap, hc] of [[36, 22], [28, 18], [20, 14]]) {
    if (lay.total <= width2) break;
    lay = layout3(cap, hc);
  }
  if (lay.total > width2) lay = layout3(48, 22);
  const { heads, x, total } = lay;
  const msgCap = 48;
  const H0 = 3;
  let y = H0;
  const rowOf = [];
  const noteLines = [];
  const noteBox = [];
  evs.forEach((e2, i) => {
    rowOf[i] = y;
    if (e2.t === "msg") y += e2.from === e2.to ? 2 : 2;
    else if (e2.t === "note") {
      const dx = e2.to !== void 0 ? Math.abs(x[e2.to] - x[e2.over]) : 0;
      const nw = e2.to !== void 0 && e2.to !== e2.over ? dx + 5 : Math.min(30, textWidth(e2.text) + 4);
      const x0 = e2.to !== void 0 && e2.to !== e2.over ? Math.min(x[e2.over], x[e2.to]) - 2 : x[e2.over] - Math.floor(nw / 2);
      noteBox[i] = { x0, x1: x0 + nw - 1 };
      const lines = wrapText(e2.text, Math.max(3, nw - 4)).map((r) => r.map((c) => c.ch).join(""));
      noteLines[i] = lines;
      y += lines.length + 2;
    } else y += 1;
  });
  const lastRow = y;
  const height = lastRow + 1;
  const rows = Array.from({ length: height }, () => Array.from({ length: total }, () => cell(" ")));
  const put = (xx, yy, ch, role) => {
    if (yy >= 0 && yy < height && xx >= 0 && xx < total) rows[yy][xx] = cell(ch, role);
  };
  const text2 = (xx, yy, s, role) => textCells(s, role).forEach((c, k) => put(xx + k, yy, c.ch, c.role));
  x.forEach((xx) => {
    for (let r = H0; r <= lastRow; r++) put(xx, r, "┆", "seq.life");
  });
  const stacks = parts.map(() => []);
  evs.forEach((e2, i) => {
    if (e2.t !== "msg" || e2.from === e2.to) return;
    const arrow = rowOf[i] + 1;
    if (e2.style === "sync") stacks[e2.to].push(arrow);
    else if (e2.style === "return" && stacks[e2.from].length) {
      const s = stacks[e2.from].pop();
      for (let r = s; r <= arrow; r++) put(x[e2.from], r, "┃", "seq.act");
    }
  });
  stacks.forEach((st, p2) => st.forEach((s) => {
    for (let r = s; r <= lastRow - 1; r++) put(x[p2], r, "┃", "seq.act");
  }));
  const targets2 = [];
  parts.forEach((p2, i) => {
    const h = heads[i];
    const x0 = x[i] - Math.floor(h.w / 2);
    put(x0, 0, "╭", "seq.head");
    put(x0 + h.w - 1, 0, "╮", "seq.head");
    put(x0, 2, "╰", "seq.head");
    put(x0 + h.w - 1, 2, "╯", "seq.head");
    for (let k = 1; k < h.w - 1; k++) {
      put(x0 + k, 0, "─", "seq.head");
      put(x0 + k, 2, "─", "seq.head");
    }
    put(x0, 1, "│", "seq.head");
    put(x0 + h.w - 1, 1, "│", "seq.head");
    put(x[i], 2, "┬", "seq.head");
    put(x0 + 2, 1, h.icon, "seq.icon");
    text2(x0 + 4, 1, h.label, "seq.title");
    const rect = { x: x0, y: 0, w: h.w, h: 3 };
    const id = `seq:${path}:${p2.props.id}`;
    targets2.push({ id, kind: "node", rect, label: `${p2.props.label} (${p2.props.kind ?? "service"})` });
    anchors.set(String(p2.props.id), { rect, targetId: id });
  });
  const frames = [];
  const openStack = [];
  evs.forEach((e2, i) => {
    const r = rowOf[i];
    if (e2.t === "msg") {
      const label = (numbered ? `${e2.n}. ` : "") + truncateText(e2.label, msgCap);
      if (e2.from === e2.to) {
        const xx = x[e2.from];
        put(xx, r, "├", "seq.arrow");
        put(xx + 1, r, "─", "seq.arrow");
        put(xx + 2, r, "─", "seq.arrow");
        put(xx + 3, r, "╮", "seq.arrow");
        put(xx + 3, r + 1, "╯", "seq.arrow");
        put(xx + 2, r + 1, "─", "seq.arrow");
        put(xx + 1, r + 1, e2.style === "async" ? "◁" : "◀", "seq.arrow");
        text2(xx + 5, r, label, "seq.label");
        if (e2.id) anchors.set(e2.id, { rect: { x: xx, y: r, w: Math.min(total - xx, textWidth(label) + 6), h: 2 } });
        return;
      }
      const a = x[e2.from];
      const b2 = x[e2.to];
      const lo = Math.min(a, b2);
      const hi = Math.max(a, b2);
      const dashed = e2.style === "return";
      const ay = r + 1;
      for (let xx = lo + 1; xx < hi; xx++) put(xx, ay, dashed ? "┄" : "─", "seq.arrow");
      put(a, ay, a < b2 ? "├" : "┤", "seq.arrow");
      const open = e2.style !== "sync";
      put(a < b2 ? hi - 1 : lo + 1, ay, a < b2 ? open ? "▷" : "▶" : open ? "◁" : "◀", "seq.arrow");
      const span = hi - lo - 1;
      const lt = truncateText(label, Math.max(1, span - 2));
      const lx = lo + 1 + Math.max(0, Math.floor((span - textWidth(lt)) / 2));
      text2(lx, r, lt, "seq.label");
      if (numbered) {
        const nlen = String(e2.n).length + 1;
        for (let k = 0; k < nlen; k++) if (rows[r][lx + k]) rows[r][lx + k] = cell(rows[r][lx + k].ch, "seq.num");
      }
      if (e2.id) anchors.set(e2.id, { rect: { x: lo, y: r, w: hi - lo + 1, h: 2 } });
    } else if (e2.t === "note") {
      const b2 = noteBox[i];
      const lines = noteLines[i];
      const nw = b2.x1 - b2.x0 + 1;
      for (let k = 0; k < lines.length + 2; k++) for (let xx = 0; xx < nw; xx++) put(b2.x0 + xx, r + k, " ", "seq.note");
      put(b2.x0, r, "┌", "seq.noteBorder");
      put(b2.x1, r, "┐", "seq.noteBorder");
      put(b2.x0, r + lines.length + 1, "└", "seq.noteBorder");
      put(b2.x1, r + lines.length + 1, "┘", "seq.noteBorder");
      for (let xx = 1; xx < nw - 1; xx++) {
        put(b2.x0 + xx, r, "─", "seq.noteBorder");
        put(b2.x0 + xx, r + lines.length + 1, "─", "seq.noteBorder");
      }
      lines.forEach((ln, k) => {
        put(b2.x0, r + 1 + k, "│", "seq.noteBorder");
        put(b2.x1, r + 1 + k, "│", "seq.noteBorder");
        text2(b2.x0 + 2, r + 1 + k, ln, "seq.note");
      });
    } else if (e2.t === "open") {
      openStack.push(frames.length);
      frames.push({ open: r, close: r, depth: e2.depth });
      const f = frames[frames.length - 1];
      const left = 2 * e2.depth;
      const right = total - 1 - 2 * e2.depth;
      put(left, r, "┌", "seq.group");
      put(right, r, "┐", "seq.group");
      for (let xx = left + 1; xx < right; xx++) put(xx, r, "─", "seq.group");
      text2(left + 1, r, ` ${e2.kind} `, "seq.groupKind");
      text2(left + 2 + textWidth(e2.kind) + 1, r, truncateText(e2.label, Math.max(1, right - left - textWidth(e2.kind) - 6)), "seq.groupLabel");
      void f;
    } else if (e2.t === "else") {
      const f = frames[openStack[openStack.length - 1]];
      f.elseRow = r;
      const left = 2 * e2.depth;
      const right = total - 1 - 2 * e2.depth;
      put(left, r, "├", "seq.group");
      put(right, r, "┤", "seq.group");
      for (let xx = left + 1; xx < right; xx++) put(xx, r, "╌", "seq.group");
      if (e2.label) text2(left + 2, r, ` ${truncateText(e2.label, right - left - 6)} `, "seq.groupLabel");
    } else if (e2.t === "close") {
      const f = frames[openStack.pop()];
      f.close = r;
      const left = 2 * e2.depth;
      const right = total - 1 - 2 * e2.depth;
      put(left, r, "└", "seq.group");
      put(right, r, "┘", "seq.group");
      for (let xx = left + 1; xx < right; xx++) put(xx, r, "─", "seq.group");
    }
  });
  for (const f of frames) {
    const left = 2 * f.depth;
    const right = total - 1 - 2 * f.depth;
    for (let r = f.open + 1; r < f.close; r++) {
      if (r === f.elseRow) continue;
      put(left, r, "│", "seq.group");
      put(right, r, "│", "seq.group");
    }
  }
  const title = el.props.title ? [textCells(truncateText(String(el.props.title), total), "chart.title")] : [];
  const all = [...title, ...rows];
  const off = title.length;
  for (const t of targets2) t.rect.y += off;
  for (const [, a] of anchors) a.rect.y += off;
  return { block: { w: total, rows: all.map((r) => r.length === total ? r : r.concat(Array.from({ length: total - r.length }, () => cell(" ")))), targets: targets2 }, anchors, overflow: total > width2 };
}

// src/blocks/render.ts
var MAX_ROWS = 1500;
function capRows(block2, warnings) {
  if (block2.rows.length <= MAX_ROWS) return block2;
  warnings.push(`${block2.rows.length - MAX_ROWS} more rows are not drawn: a widget is limited to ${MAX_ROWS} rows. Show less`);
  return { w: block2.w, rows: block2.rows.slice(0, MAX_ROWS), targets: block2.targets.filter((t) => t.rect.y + t.rect.h <= MAX_ROWS) };
}
function renderTree(root2, width2, state2, services = {}) {
  const warnings = [];
  const ctx = { state: state2, warnings, services, tabs: [], render: (el, w2, path) => renderEl(el, w2, path, ctx) };
  const w = Math.max(20, width2);
  let base = capRows(renderEl(root2, w, "0", ctx), warnings);
  const choices = collectChoices(root2);
  if (choices.length) base = vstack([base, answerBar(choices, state2, widgetTitle(root2), w)], 1, Math.max(base.w, w));
  const block2 = decorateNotes(base, state2, w);
  return { block: block2, warnings };
}
function guardWidth(block2, width2, path, ctx) {
  return block2.w > width2 ? panBlock(block2, width2, `pan:${path}~`, ctx) : block2;
}
function renderEl(el, width2, path, ctx) {
  try {
    const block2 = guardWidth(renderInner(el, width2, path, ctx), width2, path, ctx);
    addWholeItem(el, block2, path, ctx);
    return block2;
  } catch (e2) {
    ctx.warnings.push(`${el.type} could not be drawn: ${e2.message}`);
    return textBlock(`[${el.type} could not be drawn]`, width2, "text.warn");
  }
}
function renderInner(el, width2, path, ctx) {
  const p2 = el.props;
  switch (el.type) {
    case "Stack":
      return stack(el, width2, ctx, path);
    case "Text":
      return text(el, width2);
    case "Card":
      return card(el, width2, ctx, path);
    case "Callout":
      return callout(el, width2);
    case "Button":
      return button(el, width2, path);
    case "Choice":
      return choice(el, width2, ctx, path);
    case "Tabs":
      return tabs(el, width2, ctx, path);
    case "Faq":
      return faq(el, width2, ctx, path);
    case "Markdown":
      return markdownBlock(String(p2.text ?? ""), width2, ctx, path);
    case "CodeBlock": {
      const id = `copy:${path}`;
      return codeBlock(String(p2.code ?? ""), p2.language, p2.title, width2, id, ctx.state.copied === id, { ctx, key: `pan:${path}` });
    }
    case "Metric": {
      const m = metric(el, width2, path);
      return withTips(el, m.block, m.anchors, path, ctx, width2);
    }
    case "Image": {
      const m = image(el, width2, path, ctx);
      return withTips(el, m.block, m.anchors, path, ctx, width2);
    }
    case "Table": {
      const cols = (p2.columns ?? []).map(String);
      const t = tableBlock(p2.columns ?? [], p2.rows ?? [], width2, { minCol: ctx.services.settings?.tableMinCol ?? 12, pin: pinIndexes(p2.pin, cols) });
      const anchors = /* @__PURE__ */ new Map();
      const pad = (c, y) => [c.x + c.w, y];
      const lastCol = t.anchors.cols[t.anchors.cols.length - 1];
      t.anchors.rows.forEach((r, i) => anchors.set(`row:${i + 1}`, { rect: r, badge: lastCol ? pad(lastCol, r.y) : void 0 }));
      t.anchors.cols.forEach((r, i) => anchors.set(`col:${cols[t.order[i]]}`, { rect: r, badge: pad(r, r.y) }));
      t.anchors.cells.forEach((rs, ri) => rs.forEach((r, ci) => anchors.set(`cell:${ri + 1}.${cols[t.order[ci]]}`, { rect: r, badge: pad(r, r.y) })));
      for (const c of cutCells(t, cols, p2.rows ?? [])) {
        const a = anchors.get(c.key);
        if (a) Object.assign(a, { full: c.full, label: c.label });
      }
      const key = `pan:${path}`;
      const pb = panBlock(t.block, width2, key, ctx, tablePan(t, width2));
      if (pb !== t.block) for (const [, a] of anchors) shiftAnchor(a, ctx.state.pan[key] ?? 0, frozenFor(t.frozen, width2));
      return withTips(el, pb, anchors, path, ctx, width2);
    }
    case "BarChart": {
      const b2 = barChart(el, width2);
      return withTips(el, b2.block, b2.anchors, path, ctx, width2);
    }
    case "LineChart":
    case "AreaChart": {
      const c = lineArea(el, width2, el.type === "AreaChart");
      return withTips(el, c.block, c.anchors, path, ctx, width2);
    }
    case "PieChart": {
      const c = pieChart(el, width2);
      return withTips(el, c.block, c.anchors, path, ctx, width2);
    }
    case "RadarChart": {
      const c = radarChart(el, width2);
      return withTips(el, c.block, c.anchors, path, ctx, width2);
    }
    case "GeoMap": {
      const g = geoMap(el, width2);
      return withTips(el, g.block, g.anchors, path, ctx, width2);
    }
    case "Dag": {
      const d = dagBlock(el, width2, path, ctx);
      return withTips(el, d.block, d.anchors, path, ctx, width2);
    }
    case "Graph": {
      const d = graphBlock(el, width2, path, ctx);
      return withTips(el, d.block, d.anchors, path, ctx, width2);
    }
    case "Erd": {
      const d = erdBlock(el, width2, path, ctx);
      return withTips(el, d.block, d.anchors, path, ctx, width2);
    }
    case "InfraMap": {
      const d = infraBlock(el, width2, path, ctx);
      return withTips(el, d.block, d.anchors, path, ctx, width2);
    }
    case "SequenceDiagram": {
      const s = sequence(el, width2, path);
      const b2 = panBlock(s.block, width2, `pan:${path}`, ctx);
      if (b2 !== s.block) {
        const dx = ctx.state.pan[`pan:${path}`] ?? 0;
        for (const [, a] of s.anchors) {
          a.rect = { ...a.rect, x: a.rect.x - dx };
          if (a.badge) a.badge = [a.badge[0] - dx, a.badge[1]];
        }
      }
      return withTips(el, b2, s.anchors, path, ctx, width2);
    }
    default:
      ctx.warnings.push(`${el.type} cannot be drawn on its own`);
      return blank(width2, 0);
  }
}

// src/blocks/types.ts
var newState = () => ({ tab: {}, faq: {}, answers: {}, sent: false, sending: false, pan: {}, tip: null, focus: null, hover: null, copied: null, notes: [], noteMode: false, noteSeq: 0 });

// visual-policy.ts
var allowed = new Set("Stack Text Card Callout Table Metric BarChart LineChart AreaChart PieChart RadarChart Series Dag DagNode Graph GraphNode GraphEdge Tabs TabItem Faq FaqItem Tooltip".split(" "));
var unsafe = /[\p{Cc}\p{Cs}\p{Cf}]/u;
var printable = (s) => !unsafe.test(s);
var markup = /`|!\s*\[|\[[^\n]*\]\s*[:(\[]|(?:\b(?:https?|ftp|file):|\bwww\.|\bdata:[^\s]+[,;])|<\/?[a-z!][^>]*>/iu;
var markdownSyntax = /^(?: {4}|\s*(?:#{1,6}\s|>|[-*+]\s|\d+\.\s|~{3}|\|))|\*[^*\n]+\*|_[^_\n]+_|~~/m;
var numerals = /(?<![\p{L}\p{N}.,])[-+−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?|(?<![\p{L}\p{N}.,])[-+−]?\.\d+/gu;
function localTarget(t) {
  return t.kind === "tab" || t.kind === "faq" || (t.kind === "tip" || t.kind === "node") && !!(t.tip?.detail || t.tip?.full) && !t.tip?.code && !t.tip?.link;
}
function layout2(root2, width2, state2) {
  const { block: block2, warnings } = renderTree(root2, width2, state2, { settings: { tableMinCol: 10, scrollStep: 6 } });
  if (warnings.length || !block2.rows.length || block2.rows.length > 180 || block2.w > width2 || block2.targets.length > 640)
    throw Error("The widget is too large or could not be drawn. Use a smaller layout.");
  return block2;
}
function validate(source, body) {
  if (typeof source !== "string" || !source.trim() || source.length > 16e3 || !printable(source.replaceAll("\n", "").replaceAll("\r", "").replaceAll("	", "")))
    throw Error("Use printable OpenUI source of at most 16,000 characters.");
  const prog = parseProgram(source);
  if (prog.errors.length) throw Error(prog.errors.slice(0, 2).join(" ").slice(0, 300));
  if (prog.order[0] !== "root" || prog.statements.size > 32) throw Error("Put root first and use at most 32 definitions.");
  let expressions = 0, chars = 0, components = 0;
  function walk(x, depth) {
    if (++expressions > 1200 || depth > 26) throw Error("Use a smaller, less nested widget.");
    switch (x.k) {
      case "call":
        if (!allowed.has(x.name)) throw Error("Only the local components in the reference are supported.");
        if (++components > 70) throw Error("Use fewer components.");
        x.args.forEach((a) => walk(a, depth + 1));
        break;
      case "arr":
        if (x.items.length > 16) throw Error("Use at most 16 entries in a list.");
        x.items.forEach((a) => walk(a, depth + 1));
        break;
      case "ref": {
        const target = prog.statements.get(x.name);
        if (!target) throw Error("Every reference must be defined.");
        walk(target.expr, depth + 1);
        break;
      }
      case "str":
        chars += x.v.length;
        if (chars > 6500 || x.v.length > 480 || x.v.split("\n").length > 8) throw Error("Use short labels and explanations.");
        if (!printable(x.v.replaceAll("\n", "")) || markup.test(x.v)) throw Error("Use plain text, without links, pictures, code or controls.");
        break;
      case "num":
        if (!Number.isFinite(x.v) || Math.abs(x.v) > 1e12) throw Error("Use finite, bounded numbers.");
        break;
      case "action":
      case "obj":
        throw Error("Actions and objects are not supported.");
    }
  }
  for (const { expr } of prog.statements.values()) {
    if (expr === prog.statements.get("root").expr) continue;
    const limit = [expressions, chars, components];
    walk(expr, 0);
    [expressions, chars, components] = limit;
  }
  walk(prog.statements.get("root").expr, 0);
  const c = compile(source);
  if (!c.ok || !c.root) throw Error(c.errors.slice(0, 2).join(" ").slice(0, 300) || "Invalid widget.");
  const known = new Set(Array.from(body.matchAll(numerals), (m) => Number(m[0].replaceAll(",", "").replace("−", "-"))));
  let tabGroups = 0;
  function check(el) {
    const p2 = el.props;
    if (el.type === "FaqItem" || el.type === "Tooltip") {
      const detail = (el.type === "FaqItem" ? p2.answer : p2.detail) ?? "";
      if (markdownImages(detail).length || markdownSyntax.test(detail)) throw Error("Use plain sentences in reveals and tooltips.");
    }
    if (el.type === "Tooltip" && ["code", "language", "link", "linkLabel"].some((k) => p2[k] !== void 0))
      throw Error("Tooltips can only contain plain text.");
    if (el.type === "Text" && p2.variant === "code") throw Error("Use plain Text variants.");
    if (el.type === "Tabs" && (++tabGroups > 2 || p2.items.length > 4) || el.type === "Faq" && p2.items.length > 5 || el.type === "Table" && (p2.rows.length > 10 || p2.columns.length > 5) || ["Graph", "Dag"].includes(el.type) && (p2.nodes.length > 7 || p2.edges.length > 10) || p2.height !== void 0 && (p2.height < 3 || p2.height > 14)) throw Error("Keep the layout small.");
    if (el.type === "Faq" && p2.firstOpen) throw Error("Start the reveal closed (false).");
    if (el.type === "Tabs" && (p2.items.some((t) => !t.props.content.length || !t.props.label.trim()) || new Set(p2.items.map((t) => t.props.label)).size !== p2.items.length)) throw Error("Use distinct, named tabs with content.");
    if (el.type === "FaqItem" && (!p2.question.trim() || !p2.answer.trim())) throw Error("Give the reveal a label and an answer.");
    if (p2.values && (p2.values.length < 2 || p2.values.some((v) => !known.has(v))))
      throw Error("Chart only comparable values explicitly written in the answer, or use a diagram or comparison.");
    const nested = (value) => {
      if (Array.isArray(value)) value.forEach(nested);
      else if (value && typeof value === "object") check(value);
    };
    Object.values(p2).forEach(nested);
  }
  check(c.root);
  for (const width2 of [20, 78]) {
    const pending = [newState()];
    const seen = /* @__PURE__ */ new Set();
    while (pending.length) {
      const state2 = pending.pop();
      const key = JSON.stringify(Object.entries(state2.tab).filter(([, i]) => i !== 0).sort());
      if (seen.has(key)) continue;
      seen.add(key);
      const block2 = layout2(c.root, width2, state2);
      const tabs2 = /* @__PURE__ */ new Map();
      for (const t of block2.targets) {
        if (t.kind === "faq") state2.faq[t.id] = true;
        if (t.kind !== "tab") continue;
        const last = t.id.lastIndexOf(":");
        const group = t.id.slice(4, last);
        const index = Number(t.id.slice(last + 1));
        tabs2.set(group, 1 + (tabs2.get(group) ?? 0));
        if ((state2.tab[group] ?? 0) !== index) pending.push({ ...newState(), tab: { ...state2.tab, [group]: index } });
      }
      if (seen.size === 1 && ![...tabs2.values()].some((n) => n > 1) && !block2.targets.some((t) => localTarget(t) && t.kind !== "tab"))
        throw Error("Add a closed reveal, two comparison tabs, or a labelled detail the child can open.");
      if (Object.keys(state2.faq).length) layout2(c.root, width2, state2);
    }
  }
  return c.root;
}

// src/blocks/interact.ts
function isLive(t, notes) {
  if (t.kind === "panarea") return false;
  if (t.kind === "pan") return true;
  if (!notes) return t.kind !== "item";
  return t.kind === "item" || t.kind === "tab" || t.kind === "note" || t.kind === "noteadd" || t.kind === "noteclear" || t.kind === "notes";
}
function movePan(sc, cur2, dir, page) {
  return page ? stepPan(cur2, dir, sc.total, sc.view, sc.edges) : fineStepPan(cur2, dir, sc.total, sc.view, sc.step ?? DEFAULT_FINE_STEP);
}
function panKey(block2, state2, focusId, key, page = false) {
  const t = focusId ? block2.targets.find((x) => x.id === focusId) : void 0;
  const sc = t?.kind === "pan" ? t.scroll : void 0;
  if (!sc) return false;
  const cur2 = state2.pan[sc.key] ?? 0;
  const next = movePan(sc, cur2, key === "left" ? -1 : 1, page);
  if (next === cur2) return false;
  state2.pan[sc.key] = next;
  return true;
}
function readingOrder(block2, notes = false) {
  return block2.targets.filter((t) => isLive(t, notes)).sort((a, b2) => a.rect.y - b2.rect.y || a.rect.x - b2.rect.x || a.id.localeCompare(b2.id));
}
var lastColon = (id) => id.lastIndexOf(":");
function activate(t, state2, env2) {
  switch (t.kind) {
    case "tab": {
      const k = lastColon(t.id);
      const path = t.id.slice(4, k);
      const i = Number(t.id.slice(k + 1));
      if (state2.tab[path] === i) return false;
      state2.tab[path] = i;
      state2.tip = null;
      return true;
    }
    case "faq":
      state2.faq[t.id] = !state2.faq[t.id];
      return true;
    case "choice": {
      const x = t.choice;
      if (!x || state2.sent || x.index === "other") return false;
      state2.answers = toggleOption(state2.answers, x.of, x.index);
      return true;
    }
    case "send": {
      const x = t.bar;
      if (!x || state2.sent || !progress(x.choices, state2.answers).answered) return false;
      env2.send(buildMessage(x.choices, state2.answers, x.title), { confirm: true });
      state2.sent = true;
      return true;
    }
    case "clear":
      if (state2.sent) return false;
      state2.answers = {};
      return true;
    case "button":
      if (t.send) env2.send(t.send);
      if (t.openUrl) {
        env2.copy(t.openUrl);
        env2.note(`link copied: ${t.openUrl}`);
      }
      return false;
    case "copy":
      if (t.copy !== void 0) env2.copy(t.copy);
      state2.copied = t.id;
      return true;
    case "pan": {
      const sc = t.scroll;
      if (!sc || sc.part === "track") return false;
      const cur2 = state2.pan[sc.key] ?? 0;
      const next = movePan(sc, cur2, sc.part === "left" || sc.part === "pageleft" ? -1 : 1, sc.part === "pageleft" || sc.part === "pageright");
      if (next === cur2) return false;
      state2.pan[sc.key] = next;
      return true;
    }
    case "node":
    case "image":
    case "tip": {
      const tip = t.tip;
      if (!tip || !(tip.detail || tip.code || tip.link || tip.full !== void 0)) return false;
      state2.tip = state2.tip === t.id ? null : t.id;
      return true;
    }
  }
  return false;
}
function reveal(t, state2) {
  const p2 = t.pan;
  if (!p2) return false;
  const cur2 = state2.pan[p2.key] ?? 0;
  let next = cur2;
  const left = p2.min ?? 0;
  if (p2.x < cur2 + left) next = Math.max(0, p2.x - left - 2);
  else if (p2.x + p2.w > cur2 + p2.view) next = Math.min(p2.total - p2.view, p2.x + p2.w - p2.view + 2);
  if (next === cur2) return false;
  state2.pan[p2.key] = next;
  return true;
}

// src/diagram/palette.ts
var reverse = (s) => `\x1B[7m${s}\x1B[27m`;
var underline = (s) => `\x1B[4m${s}\x1B[24m`;
var compose = (...fs) => {
  const list = fs.filter(Boolean);
  return list.length ? (s) => list.reduce((acc, f) => f(acc), s) : void 0;
};
function createPalette(t) {
  const status = { done: t.good, up: t.good, running: t.accent, failed: t.bad, down: t.bad, degraded: t.warn, pending: t.muted, skipped: t.muted, unknown: t.muted };
  const tone = { neutral: t.muted, info: t.info, good: t.good, warn: t.warn, bad: t.bad, success: t.good, error: t.bad };
  const ser = (i) => t.series[(i % 8 + 8) % 8];
  return (role) => {
    if (!role) return void 0;
    const parts = role.split(".");
    let focus = false;
    let hover = false;
    let lit = false;
    const state2 = (word2) => word2 === "focus" || word2 === "hover" || word2 === "lit";
    const note = (word2) => {
      if (word2 === "focus") focus = true;
      else if (word2 === "hover") hover = true;
      else lit = true;
    };
    while (parts.length > 1 && state2(parts[parts.length - 1])) note(parts.pop());
    if (parts.length === 1 && state2(parts[0])) {
      note(parts[0]);
      parts.length = 0;
    }
    const [base, a, b2] = parts;
    let f;
    switch (base) {
      // diagrams (existing)
      case "box":
      case "icon":
      case "status":
        f = a ? status[a] : void 0;
        break;
      case "zone":
        f = a === "title" ? compose(b2 ? tone[b2] : void 0, t.bold) : a ? tone[a] : t.muted;
        break;
      case "wire":
        f = t.muted;
        break;
      case "arrow":
      case "mark":
        f = t.accent;
        break;
      case "label":
        f = a === "edge" ? t.dim : void 0;
        break;
      case "elabel":
      case "detail":
      case "legend":
        f = t.dim;
        break;
      case "erd":
        f = a === "title" ? t.bold : a === "pk" || a === "key" ? t.warn : a === "type" || a === "flag" ? t.dim : void 0;
        break;
      // text and layout
      case "text":
        f = a === "title" ? compose(t.accent, t.bold) : a === "heading" ? t.bold : a === "muted" ? t.dim : a === "code" ? t.code : a === "warn" ? t.warn : void 0;
        break;
      case "title":
        f = t.bold;
        break;
      case "card":
        f = a === "title" ? t.bold : t.muted;
        break;
      case "tile":
        f = t.muted;
        break;
      case "metric":
        f = a === "label" ? t.dim : a === "value" ? t.bold : a ? tone[a] : void 0;
        break;
      case "callout":
        f = a ? tone[a] : void 0;
        break;
      case "btn":
        f = compose(t.accent, t.bold);
        break;
      case "choice":
        f = a === "q" ? t.bold : a === "picked" ? compose(t.accent, t.bold) : a === "tag" || a === "other" ? t.dim : a === "locked" ? t.dim : a === "sent" ? t.good : void 0;
        break;
      case "tab":
        f = a === "on" ? t.accent : a === "label" ? compose(t.accent, t.bold) : a === "off" ? t.dim : a === "rule" ? t.muted : void 0;
        break;
      case "faq":
        f = a === "q" ? t.bold : t.accent;
        break;
      case "image":
        f = a === "alt" ? t.bold : a === "border" ? t.muted : t.dim;
        break;
      case "tip":
        f = a === "bubble" ? compose(b2 ? tone[b2] : void 0, t.bubble) : a === "hint" ? void 0 : a ? tone[a] : t.info;
        break;
      case "note":
        f = a === "pin" ? compose(t.accent, t.bold, reverse) : compose(a ? tone[a] : t.info, t.bold);
        break;
      case "notes":
        f = a === "on" ? compose(t.accent, t.bold, reverse) : a === "title" ? compose(t.accent, t.bold) : a === "border" ? t.muted : a === "where" ? t.dim : void 0;
        break;
      case "foot":
        f = a === "mark" ? t.accent : t.dim;
        break;
      // markdown
      case "md":
        f = a === "h1" ? compose(t.accent, t.bold) : a === "h2" ? t.bold : a === "h3" ? compose(t.dim, t.bold) : a === "bold" ? t.bold : a === "italic" ? t.italic : a === "code" ? t.code : a === "quote" ? compose(t.dim, t.italic) : a === "quoteBar" || a === "hr" ? t.muted : a === "link" ? compose(t.link, t.underline) : a === "url" ? t.dim : a === "strike" ? t.strike : a === "bullet" ? t.accent : void 0;
        break;
      case "code":
        f = a === "kw" ? t.keyword : a === "str" ? t.string : a === "num" ? t.number : a === "com" ? t.comment : a === "fn" ? t.fn : a === "type" ? t.type : a === "key" ? t.accent : a === "border" ? t.muted : a === "title" ? t.dim : a === "copied" ? t.good : void 0;
        break;
      case "table":
        f = a === "head" ? t.bold : t.muted;
        break;
      // charts
      case "chart":
        f = a === "title" ? t.bold : a === "axis" || a === "grid" ? t.muted : a === "axisLabel" || a === "label" ? t.dim : void 0;
        break;
      case "series":
        f = ser(Number(a ?? 0));
        break;
      case "pie": {
        const top = a === "x" || a === void 0 ? null : Number(a);
        const bot = b2 === "x" || b2 === void 0 ? null : Number(b2);
        f = top === null && bot === null ? void 0 : t.pie(top, bot);
        break;
      }
      // map
      case "map":
        f = a === "land" ? t.dim : a === "coast" ? t.muted : a === "link" ? t.warn : a === "label" ? t.bold : a === "pin" ? tone[b2 ?? "info"] : void 0;
        break;
      // sequence
      case "seq":
        f = a === "life" ? t.dim : a === "act" ? t.accent : a === "head" || a === "group" ? t.muted : a === "icon" ? t.accent : a === "title" ? t.bold : a === "num" ? t.dim : a === "noteBorder" ? t.warn : a === "groupKind" ? compose(t.accent, t.bold) : a === "groupLabel" ? t.dim : void 0;
        break;
    }
    const lineArt = base === "box" || base === "tile" || base === "card" || base === "zone" || a === "border";
    if (lit) return t.lit;
    if (lineArt && (focus || hover)) return (s) => t.bold(t.accent(s));
    if (focus) return (s) => reverse(f ? f(s) : s);
    if (hover) return (s) => underline(f ? f(s) : s);
    return f;
  };
}
var sgr = (open, close) => (s) => `\x1B[${open}m${s}\x1B[${close}m`;
var C256 = [36, 32, 33, 31, 35, 34, 96, 93];
var ansiPalette = createPalette({
  good: sgr("32", "39"),
  bad: sgr("31", "39"),
  warn: sgr("33", "39"),
  accent: sgr("36", "39"),
  info: sgr("34", "39"),
  muted: sgr("90", "39"),
  dim: sgr("2", "22"),
  bold: sgr("1", "22"),
  italic: sgr("3", "23"),
  underline: sgr("4", "24"),
  strike: sgr("9", "29"),
  code: sgr("33", "39"),
  keyword: sgr("35", "39"),
  string: sgr("32", "39"),
  number: sgr("33", "39"),
  comment: sgr("90", "39"),
  fn: sgr("34", "39"),
  type: sgr("36", "39"),
  link: sgr("34", "39"),
  series: C256.map((c) => sgr(String(c), "39")),
  lit: sgr("1;97", "22;39"),
  bubble: (s) => `\x1B[30;47m${s}\x1B[0m`,
  pie: (a, b2) => (s) => {
    const fg = a !== null ? C256[a % 8] : C256[(b2 ?? 0) % 8];
    const bg = a !== null && b2 !== null ? C256[b2 % 8] + 10 : null;
    return `\x1B[${fg}${bg ? `;${bg}` : ""}m${s}\x1B[0m`;
  }
});

// visual-viewer.ts
var MAX = 256 * 1024;
var style = (token) => (s) => token + s;
var series = [..."01234567"].map(style);
var palette = createPalette({
  good: style("g"),
  bad: style("r"),
  warn: style("w"),
  accent: style("a"),
  info: style("a"),
  muted: style("m"),
  dim: style("m"),
  bold: style("B"),
  italic: style("I"),
  underline: style("U"),
  strike: style("S"),
  code: style(""),
  keyword: style(""),
  string: style(""),
  number: style(""),
  comment: style(""),
  fn: style(""),
  type: style(""),
  link: style(""),
  series,
  lit: style("B"),
  bubble: style("B"),
  pie: (a, b2) => style(`${a ?? ""}${b2 === null ? "" : "JKLMNOPQ"[b2 % 8]}`)
});
var state = newState();
var root;
var block;
var width;
var serial = 0;
var targets = /* @__PURE__ */ new Map();
var forbidden = () => {
  throw Error("Not a local action");
};
var env = { send: forbidden, copy: forbidden, note: forbidden };
var size = (w) => {
  if (typeof w !== "number" || !Number.isInteger(w) || w < 20 || w > 120) throw Error("Invalid width");
  return w;
};
function render(id) {
  block = layout2(root, width, state);
  targets = /* @__PURE__ */ new Map();
  const hits = [];
  for (const t of readingOrder(block)) {
    const pan = t.kind === "pan" && t.scroll?.part !== "track";
    if (!pan && !localTarget(t)) continue;
    const { x, y, w, h } = t.rect;
    const left = Math.max(0, x), right = Math.min(block.w, x + w);
    if (left >= right || y < 0 || h < 1 || y + h > block.rows.length) continue;
    const label = t.label.trim();
    if (!label || label.length > 512 || !printable(label) || !printable(t.id) || t.id.length > 600) continue;
    const k = t.id.lastIndexOf(":");
    const active = t.kind === "tab" ? (state.tab[t.id.slice(4, k)] ?? 0) === Number(t.id.slice(k + 1)) : t.kind === "faq" ? !!state.faq[t.id] : state.tip === t.id;
    targets.set(t.id, t);
    hits.push({ id: t.id, kind: pan ? "pan" : t.kind === "node" ? "tip" : t.kind, label, active, x: left, y, w: right - left, h });
  }
  if (hits.length > 80) throw Error("Too many controls");
  const rows = block.rows.map((row) => {
    const runs = [];
    for (const c of row) {
      if (!c.ch) continue;
      if (!printable(c.ch)) throw Error("Non-printable cell");
      const token = palette(c.role)?.("") ?? "";
      if (!/^[agmwrBIUS0-7J-Q]{0,6}$/.test(token)) throw Error("Unknown style");
      if (runs.at(-1)?.[0] === token) runs.at(-1)[1] += c.ch;
      else runs.push([token, c.ch]);
    }
    return runs;
  });
  const line = JSON.stringify({ v: 1, id, rows, hits, width }) + "\n";
  if (Buffer.byteLength(line) >= MAX) throw Error("Frame too large");
  process.stdout.write(line);
}
function handle(raw) {
  const m = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(raw));
  if (m.v !== 1 || m.id !== serial + 1) throw Error("Invalid frame order");
  if (!serial && m.kind === "load" && m.lang === LANG_VERSION && typeof m.body === "string" && m.body.length <= 32e3) {
    width = size(m.width);
    root = validate(m.source, m.body);
  } else if (serial && m.kind === "resize") {
    width = size(m.width);
  } else if (serial && m.kind === "activate" && m.from === serial) {
    const t = targets.get(m.target);
    if (!t) throw Error("Unknown target");
    if (t.kind === "pan" && (m.key === "left" || m.key === "right")) panKey(block, state, t.id, m.key);
    else if (m.key === null) {
      activate(t, state, env);
      reveal(t, state);
    } else throw Error("Unknown activation");
  } else throw Error("Invalid command");
  render(++serial);
}
var buffer = Buffer.alloc(0);
process.stdin.on("data", (chunk) => {
  try {
    buffer = Buffer.concat([buffer, chunk]);
    for (let end; (end = buffer.indexOf(10)) >= 0; ) {
      if (end >= MAX) throw Error("Request too large");
      handle(buffer.subarray(0, end));
      buffer = buffer.subarray(end + 1);
    }
    if (buffer.length >= MAX) throw Error("Request too large");
  } catch {
    process.exit(1);
  }
});
process.stdin.on("end", () => process.exit(buffer.length ? 1 : 0));
process.stdout.on("error", () => process.exit(1));
