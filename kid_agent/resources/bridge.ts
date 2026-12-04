// Trusted adapter for Pi >= 1.7. Create sessions also accept native interactive input.
import { createConnection } from "node:net";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

type Frame = Record<string, any>;
const MAX = 256 * 1024;

export default function bridge(pi: ExtensionAPI) {
  const role = process.env.KID_AGENT_ROLE!;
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
  for (const [name, spec] of Object.entries(tools) as [string, [string, any]][]) {
    pi.registerTool({ name, label: name.replaceAll("_", " "), description: spec[0], parameters: spec[1],
      async execute(_id, args, signal) {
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
        return { content: [{ type: "text", text: JSON.stringify(result.value) }], details: {} };
      },
    });
  }
  pi.on("session_start", (event, ctx) => {
    const active = () => pi.getActiveTools().sort();
    const all = () => pi.getAllTools().map(t => t.name).sort();
    const actual = () => ctx.model && `${ctx.model.provider}/${ctx.model.id}`;
    const desktop = (role === 'create-planner' || role === 'create-worker') && process.env.KID_AGENT_DESKTOP === '1';
    const required = [...Object.keys(tools), ...(desktop ? ['computer_use_linux_tools'] : [])];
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
    (event.source === 'interactive' && (role === 'create-planner' || role === 'create-worker'))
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
