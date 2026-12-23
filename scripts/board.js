// Made by board.py from board.js in the cmux-screen plugin. Change it there: this file is written again all the time.
// Live status and jumps come from cmux. BOARD holds what cmux does not know: last answer, outputs, chats in the Claude app.
const BOARD = /*DATA*/null;

const GROUPS = [
  { id: "asks", label: "NEEDS YOU", color: "#FF9F0A" },
  { id: "new", label: "NEW ANSWER", color: "#34C759" },
  { id: "works", label: "WORKING", color: "#0A84FF" },
  { id: "idle", label: "QUIET", color: "#7f7f7f99" },
];
const FEW = 4; // outputs of a session before "more"
const [open, setOpen] = signal({}); // sessions that show all their outputs

const now = () => data.clock()?.epoch ?? 0;
function age(at) {
  const m = Math.max(0, Math.floor((now() - at) / 60));
  return !at ? "" : m < 1 ? "now" : m < 60 ? m + "m" : m < 1440 ? Math.floor(m / 60) + "h" : Math.floor(m / 1440) + "d";
}

const stopped = () => now() - BOARD.at > 900; // the helper writes at least every 5 minutes

// session id -> what cmux knows about it at this moment
const live = computed(() => {
  const out = {};
  for (const w of data.workspaces() ?? [])
    for (const a of w.agents ?? []) {
      const tab = (w.tabs ?? []).find((t) => t.surfaceId === a.surfaceId);
      if (a.status !== "ended") out[a.id] = { ws: w.id, tab: a.surfaceId, status: a.status, since: a.sinceEpoch, at: a.lastActivityAt,
        unread: !!tab?.hasUnread };
    }
  return out;
});

function stateOf(r) {
  const l = live()[r.id];
  if (!l || !r.tab) return r.state;
  if (l.status === "needs_input") return "asks";
  if (stopped()) return l.status === "working" ? "works" : l.unread ? "new" : "idle";
  return r.state === "idle" && l.unread ? "new" : r.state; // Claude's own status: cmux can keep an old "working"
}

// Each column is one flat list, so that a row keeps its identity when it moves to another group.
const chats = (groups) => computed(() => {
  const out = [];
  const rows = BOARD.rows.map((r) => ({ r, state: stateOf(r) }));
  for (const g of GROUPS.filter((x) => groups.includes(x.id))) {
    const mine = rows.filter((x) => x.state === g.id);
    if (!mine.length) continue;
    out.push({ key: "h:" + g.id, kind: "head", label: g.label, color: g.color, count: mine.length });
    for (const x of mine) out.push({ key: "r:" + x.r.id, kind: "row", r: x.r, state: x.state, color: g.color });
  }
  return out;
});

const others = computed(() => {
  const out = [];
  if (BOARD.terminals.length) out.push({ key: "h:t", kind: "head", label: "OTHER TERMINALS", color: "", count: BOARD.terminals.length });
  for (const t of BOARD.terminals) out.push({ key: "t:" + t.id, kind: "small", name: t.name, note: "", at: 0, go: () => go(t.ws, t.id) });
  if (BOARD.earlier.length) out.push({ key: "h:e", kind: "head", label: "CLOSED, CLICK TO REOPEN", color: "", count: BOARD.earlier.length });
  for (const x of BOARD.earlier) out.push({ key: "e:" + x.id, kind: "small", name: x.n, note: x.note, at: x.at, go: () => reopen(x) });
  return out;
});

function go(ws, tab) {
  if (ws) cmux("workspace.select", { workspace_id: ws });
  if (tab) cmux("surface.focus", { surface_id: tab, workspace_id: ws });
}

function jump(r) {
  const l = live()[r.id];
  if (r.tab) go(l?.ws ?? r.ws, l?.tab ?? r.tab);
  else if (r.app) openURL("claude://code/continue?session=" + r.app);
}

function reopen(x) {
  cmux("workspace.create", { title: x.n, cwd: x.cwd, initial_command: x.cmd, focus: true });
}

// The file or page opens beside its own chat. If it is open there already, that tab comes to the front.
function show(r, o) {
  const ws = live()[r.id]?.ws ?? r.ws ?? data.selectedId();
  const there = (data.workspaces() ?? []).find((w) => (w.tabs ?? []).some((t) => t.surfaceId === o.tab));
  if (o.tab && there) return go(there.id, o.tab);
  if (r.tab) cmux("workspace.select", { workspace_id: ws });
  const at = r.side ? { workspace_id: ws, pane_id: r.side } : r.tab ? { workspace_id: ws, surface_id: r.tab } : { workspace_id: ws };
  if (o.t.startsWith("https://")) return r.tab ? cmux("browser.open_split", { url: o.t, workspace_id: ws, surface_id: r.tab, focus: true }) : openURL(o.t);
  if (/\.html?$/.test(o.t)) return cmux("browser.open_split", { url: "file://" + encodeURI(o.t), workspace_id: ws, ...(r.tab ? { surface_id: r.tab } : {}), focus: true });
  cmux("file.open", { path: o.t, ...at, focus: true });
}

const few = (r) => (open()[r.id] ? r.outputs : r.outputs.slice(0, FEW));

// Lines that are there only when they say something.
function lines(e) {
  const { r, state } = e;
  const out = [];
  out.push({ k: "app", text: r.place + (r.home ? " · " + r.home : "") });
  if (r.ask) out.push({ k: "ask", text: "“" + r.ask + "”" });
  if (r.said) out.push({ k: "said", text: r.said });
  if (state !== "works" && r.ends && !r.said.includes(r.ends)) out.push({ k: "ends", text: r.ends });
  if (state === "works" && r.doing) out.push({ k: "doing", text: "› " + r.doing });
  for (const h of r.helpers) out.push({ k: "helper:" + h, text: "└ " + h });
  return out;
}

const STYLE = {
  ask: (t) => t.font(12).color("tertiary").lineLimit(1).truncation("tail"),
  app: (t) => t.font(11).color("tertiary").lineLimit(1),
  said: (t) => t.font(12).color("secondary").lineLimit(4).truncation("tail"),
  ends: (t) => t.font(12).color("#FF9F0A").lineLimit(2).truncation("tail"),
  doing: (t) => t.font(12).color("#0A84FF").lineLimit(1).truncation("tail"),
  helper: (t) => t.font(12).color("tertiary").lineLimit(1).truncation("tail"),
};

function head(e) {
  return HStack({ spacing: 6 }, [
    Text(() => e().label).font(10).weight("semibold").color(() => (e().label === "NEEDS YOU" ? "#FF9F0A" : "tertiary")),
    Spacer(),
    Text(() => String(e().count)).font(10).monospaced().color("tertiary"),
  ]).paddingHorizontal(10).paddingTop(8);
}

function small(e) {
  return HStack({ spacing: 6 }, [
    Text(() => e().name).font(12).color("secondary").lineLimit(1).truncation("tail").layoutPriority(2),
    Text(() => e().note).font(11).color("tertiary").lineLimit(1).truncation("tail"),
    Spacer({ minLength: 0 }),
    Text(() => age(e().at)).font(10).monospaced().color("tertiary").fixedSize(),
  ]).paddingHorizontal(10).paddingVertical(3).cornerRadius(6).hoverBackground("#7f7f7f24")
    .frame({ maxWidth: "infinity" }).cursor("pointer").onTap(() => e().go());
}

function output(e, o) {
  return HStack({ spacing: 6 }, [
    Text("↗").font(10).color("accent").fixedSize(),
    Text(() => o().n).font(12).color("accent").lineLimit(1).truncation("middle"),
    Spacer({ minLength: 0 }),
  ]).paddingLeading(23).paddingTrailing(10).paddingVertical(2).cornerRadius(6).hoverBackground("#7f7f7f24")
    .frame({ maxWidth: "infinity" }).cursor("pointer").onTap(() => show(e().r, o()));
}

function row(e) {
  const l = () => live()[e().r.id];
  return VStack({ spacing: 0 }, [
    VStack({ spacing: 2 }, [
      HStack({ spacing: 6 }, [
        Circle({ size: 7 }).fill(() => e().color),
        Text(() => e().r.name).font(13).weight("semibold").lineLimit(1).truncation("tail"),
        Spacer({ minLength: 0 }),
        Text(() => age((e().state === "works" ? l()?.since : l()?.at) ?? e().r.since)).font(10).monospaced().color("tertiary").fixedSize(),
      ]),
      VStack({ spacing: 2 }, [
        ForEach({ items: () => lines(e()), key: (x) => x.k }, (x) => STYLE[x().k.split(":")[0]](Text(() => x().text))),
      ]).paddingLeading(13),
    ]).paddingHorizontal(10).paddingVertical(5).cornerRadius(8).hoverBackground("#7f7f7f24")
      .frame({ maxWidth: "infinity" }).cursor("pointer").onTap(() => jump(e().r)),
    ForEach({ items: () => few(e().r), key: (o) => o.t }, (o) => output(e, o)),
    ForEach({ items: () => (e().r.outputs.length > FEW && !open()[e().r.id] ? [e().r.outputs.length - FEW] : []), key: () => "more" }, (n) =>
      Text(() => n() + " more").font(10).color("tertiary").paddingLeading(23).paddingVertical(2).cursor("pointer")
        .onTap(() => setOpen({ ...open(), [e().r.id]: true }))),
  ]).cornerRadius(8).background(() => (e().state === "asks" ? "#FF9F0A1a" : null)).frame({ maxWidth: "infinity" });
}

const column = (items) =>
  VStack({ spacing: 5 }, [ForEach({ items, key: (e) => e.key }, (e) => ({ head, small, row })[e().kind](e)), Spacer()]).frame({ maxWidth: "infinity", alignment: "topLeading" });

sidebar(() =>
  VStack({ spacing: 8 }, [
    HStack({ spacing: 10 }, [
      Text("Sessions").font(18).weight("semibold"),
      Text(() => {
        if (stopped()) return "not updated for " + age(BOARD.at) + ", ask Claude to start the board";
        const n = (s) => BOARD.rows.filter((r) => stateOf(r) === s).length;
        return [[n("asks"), "need you"], [n("new"), "new"], [n("works"), "working"], [n("idle"), "quiet"]].filter((x) => x[0]).map((x) => x.join(" ")).join(" · ");
      }).font(12).color("tertiary"),
      Spacer(),
    ]).paddingHorizontal(10),
    HStack({ spacing: 20, alignment: "top" }, [column(chats(["asks", "new", "works"])), column(chats(["idle"])), column(others)]),
    Spacer(),
  ]).paddingHorizontal(16).paddingVertical(16),
  { surface: "glass" }
)
