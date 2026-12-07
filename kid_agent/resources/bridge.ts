// Trusted adapter for Pi >= 1.7. Create sessions also accept native interactive input.
import { createConnection } from "node:net";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type Frame = Record<string, any>;
const MAX = 256 * 1024;

export default function bridge(pi: ExtensionAPI) {
  const role = process.env.KID_AGENT_ROLE!;
  const importing = process.env.KID_AGENT_VARIANT === 'import';
  const run = process.env.KID_AGENT_RUN!;
  const token = process.env.KID_AGENT_TOKEN!;
  const tools = JSON.parse(process.env.KID_AGENT_TOOLS || "{}");
  const model = process.env.KID_AGENT_MODEL!;
  let socket: ReturnType<typeof createConnection>;
  let current: Frame | undefined;
  let last: {text: string, status: string} | undefined;
  let pending = new Map<string, (value: Frame) => void>();
  let toolId = 0;
  const send = (kind: string, fields: Frame = {}, ids: Frame = {}) => {
    if (!socket || socket.destroyed) throw Error("Controller disconnected");
    const raw = JSON.stringify({ v: 1, role, run, token, turn: ids.turn ?? 0, request: ids.request ?? "", kind, ...fields });
    if (Buffer.byteLength(raw) >= MAX || socket.writableLength > MAX) throw Error("Bridge output limit");
    socket.write(raw + "\n");
  };
  const ask = async (name: string, args: Frame, signal?: AbortSignal) => {
    const turn = current;
    if (!turn || signal?.aborted) throw Error("No active request");
    const call = String(++toolId);
    const result = await new Promise<Frame>((resolve, reject) => {
      const timeout = role === "create-worker" ? undefined : setTimeout(() => cancel("Tool deadline reached"), 45000);
      const done = () => { clearTimeout(timeout); pending.delete(call); signal?.removeEventListener("abort", abort); };
      const cancel = (reason: string) => { done(); reject(Error(reason)); };
      const abort = () => cancel("Stopped");
      pending.set(call, msg => { done(); resolve(msg); });
      signal?.addEventListener("abort", abort, { once: true });
      try { send("tool", { name, args, call }, turn); } catch { cancel("Tool request failed"); }
    });
    if (!result.ok) throw Error(String(result.error || "Tool refused"));
    return result.value;
  };
  for (const [name, spec] of Object.entries(tools) as [string, [string, any]][]) {
    pi.registerTool({ name, label: name.replaceAll("_", " "), description: spec[0], parameters: spec[1],
      ...(importing ? { executionMode: 'sequential' as const } : {}),
      async execute(_id, args, signal) {
        return { content: [{ type: "text", text: JSON.stringify(await ask(name, args, signal)) }], details: {} };
      },
    });
  }
  if (importing) {
    const allowed = ['get_app_state', 'click', 'press_key'];
    const prefix = 'computer_use_linux_';
    const fallback = 'Could not verify the disposable player. If inconclusive, submit with test_status manual; the child can try the controls in Play.';
    const checked = new Map<string, Frame>();
    let observed: Frame | undefined;
    let inputSent = false;
    const keys = (args: Frame, names: string[]) => Object.keys(args).every(k => names.includes(k));
    const same = (first: Frame | undefined, second: Frame) => first?.pid === second.pid && first.fingerprint === second.fingerprint;
    pi.on('tool_call', async (event, ctx) => {
      const {toolName, input: args, toolCallId} = event;
      if (!toolName.startsWith(prefix)) return;
      const tool = toolName.slice(prefix.length);
      const refuse = {block: true, reason: 'Imports can observe and play only the current disposable player.'};
      if (!current) return refuse;
      if (tool === 'tools') {
        if (keys(args, ['tools']) && Array.isArray(args.tools) && args.tools.length > 0 &&
            args.tools.every(t => allowed.includes(t))) return;
        return refuse;
      }
      if (!allowed.includes(tool)) return refuse;
      let target: Frame;
      try { target = await ask('_import_target', {}, ctx.signal); }
      catch { return {block: true, reason: fallback}; }
      if (args.pid !== target.pid) return refuse;
      if (tool === 'get_app_state') {
        // A compositor crop can still contain unrelated notifications or overlays.
        // In an import, do not request desktop pixels at all.
        if (!keys(args, ['pid', 'include_screenshot']) ||
            (args.include_screenshot !== undefined && args.include_screenshot !== false)) return refuse;
        args.include_screenshot = false;
        args.tree_detail = 'compact';
        args.max_tree_bytes = 15000;
      } else {
        if (!same(observed, target)) return refuse;
        if (tool === 'press_key') {
          if (!keys(args, ['pid', 'key']) || typeof args.key !== 'string' ||
              !/^(?:[a-z0-9]|enter|return|space|arrow(?:left|right|up|down)|left|right|up|down)$/i.test(args.key)) return refuse;
        } else {
          // No coordinate, browser, terminal, alternate target or post-action capture.
          if (!keys(args, ['pid', 'element_index', 'snapshot_id']) || args.snapshot_id !== observed!.snapshot ||
              !Number.isSafeInteger(args.element_index) || !observed!.actions.has(args.element_index)) return refuse;
        }
        args.window_id = observed!.window;
      }
      checked.set(toolCallId, target);
    });
    pi.on('tool_result', async (event, ctx) => {
      const tool = event.toolName.slice(prefix.length);
      if (!event.toolName.startsWith(prefix) || tool === 'tools') return;
      const target = checked.get(event.toolCallId);
      checked.delete(event.toolCallId);
      const refusal = {content: [{type: 'text' as const, text: fallback}], isError: true};
      if (!target || event.isError) return refusal;
      try {
        if (!same(target, await ask('_import_target', {}, ctx.signal))) return refusal;
        const data = JSON.parse(event.content.find(c => c.type === 'text')?.text || '{}');
        if (tool !== 'get_app_state') {
          if (data.ok !== true || data.background?.retry_to_continue) return refusal;
          inputSent = true;
          return {content: [{type: 'text' as const, text: 'Gameplay input sent. Observe the result.'}]};
        }
        const tree = data.accessibility_tree, win = data.window_context;
        if (data.tree_scoped !== true || !Array.isArray(tree) || win?.pid !== target.pid || win.title !== target.title ||
            !Number.isSafeInteger(win.window_id) || !tree.some(n =>
              ['frame', 'window'].includes(n.role?.toLowerCase()) && n.name === target.title)) return refusal;
        const web = new Set<number>();
        const game = tree.filter(n => {
          if (!['documentweb', 'document web'].includes(n.role?.toLowerCase()) && !web.has(n.parent_index)) return false;
          web.add(n.index);
          return true;
        });
        if (!game.length) return refusal;
        const buttons = new Set<number>(game.filter(n => ['push button', 'button', 'toggle button', 'check box', 'radio button']
          .includes(n.role?.toLowerCase()) && ['press', 'click', 'toggle'].includes(n.actions?.[0])).map(n => n.index));
        const visible = game.map(n => ({index: n.index, role: n.role, name: n.name, text: n.text?.content, value: n.value,
          ...(buttons.has(n.index) ? {can_click: true} : {})}));
        const labels = JSON.stringify(visible.map(({index, ...label}) => label));
        if (same(observed, target) && inputSent && labels !== observed!.labels) {
          await ask('_import_evidence', {pid: target.pid, fingerprint: target.fingerprint}, ctx.signal);
        }
        observed = {...target, window: win.window_id, snapshot: data.snapshot_id, labels, actions: buttons};
        inputSent = false;
        return {content: [{type: 'text' as const, text: JSON.stringify({tree: visible, snapshot_id: data.snapshot_id})}]};
      } catch { return refusal; }
    });
  }
  pi.on("session_start", (event, ctx) => {
    const active = () => pi.getActiveTools().sort();
    const all = () => pi.getAllTools().map(t => t.name).sort();
    const actual = () => ctx.model && `${ctx.model.provider}/${ctx.model.id}`;
    const desktop = (role === 'create-planner' || role === 'create-worker') && process.env.KID_AGENT_DESKTOP === '1';
    const docs: string[] = JSON.parse(process.env.KID_AGENT_DOCS_TOOLS || '[]');
    const required = [...Object.keys(tools), ...docs, ...(desktop ? ['computer_use_linux_tools'] : [])];
    const verified = () => {
      const names = active();
      return actual() === model && required.every(n => names.includes(n)) &&
        names.every(n => required.includes(n) || (desktop && n.startsWith('computer_use_linux_')));
    };
    socket = createConnection({ path: process.env.KID_AGENT_SOCKET! });
    socket.setEncoding("utf8");
    socket.on("error", () => socket.destroy());
    socket.on("close", () => { if (current) ctx.abort(); for (const resolve of pending.values()) resolve({ok:false}); });
    socket.on("connect", () => send("ready", { model: actual(), tools: active(), all: all(), startup: event.reason }));
    let buffer = "", accepted = 0;
    const receive = (msg: Frame) => {
      if (msg.v !== 1 || msg.role !== role || msg.run !== run || msg.token !== token) throw Error("Unexpected peer");
      if (msg.kind === "submit") {
        const preview = tools.submit_preview?.[1];
        const guided = role === "create-planner" || (role === "create-worker" && preview?.type === "object"
          && preview.additionalProperties === false && preview.required?.length === 0
          && Object.keys(preview.properties).length === 1 && preview.properties.commit_note?.type === "string"
          && preview.properties.commit_note?.maxLength === 72);
        const plan = guided && msg.plan === true;
        if (!verified() || current || !ctx.isIdle() || msg.turn !== accepted + 1 || !/^[a-f0-9]{32}$/.test(msg.request)
            || (msg.plan !== undefined && !plan) || typeof msg.text !== "string"
            || msg.text.length < 1 || msg.text.length > (plan ? 32768 : 12000)) {
          send("rejected", {}, msg); return;
        }
        accepted = msg.turn;
        current = msg;
        last = undefined;
        send("busy", {}, msg);
        try { pi.sendUserMessage(msg.text, { expandPromptTemplates: false }); }
        catch { current = undefined; send("failed", {}, msg); }
      } else if (current && msg.turn === current.turn && msg.request === current.request) {
        if (msg.kind === "stop") ctx.abort();
        else if (msg.kind === "tool_result") pending.get(msg.call)?.(msg);
        else throw Error("Unexpected command");
      }
    };
    socket.on("data", chunk => {
      try {
        buffer += chunk;
        let end: number;
        while ((end = buffer.indexOf("\n")) >= 0) {
          if (Buffer.byteLength(buffer.slice(0, end)) >= MAX) throw Error("Too large");
          receive(JSON.parse(buffer.slice(0, end)));
          buffer = buffer.slice(end + 1);
        }
        if (Buffer.byteLength(buffer) >= MAX) throw Error("Too large");
      } catch { socket.destroy(); }
    });
  });
  pi.on("input", event => event.source === 'extension' ||
    (!importing && event.source === 'interactive' && (role === 'create-planner' || role === 'create-worker'))
    ? { action: 'continue' } : { action: 'handled' });
  pi.on("message_end", ({ message: m }) => {
    if (current && m.role === "assistant") {
      const text = m.content.filter(c => c.type === "text").map(c => c.text).join("\n");
      last = { text: text.length <= 32000 ? text : "", status: m.stopReason };
    }
  });
  pi.on("agent_settled", (event) => {
    const ids = current;
    if (!ids) return;
    current = undefined;
    if (event.aborted) send("aborted", {}, ids);
    else if (last?.status === "stop" && last.text.trim()) send("completed", { text: last.text }, ids);
    else send("failed", {}, ids);
  });
  pi.on("session_shutdown", () => socket?.destroy());
}
