// ---------- research groups ----------
// Co-author communities from authors.json (authors.py). Two modes share one
// force layout: groups (pie of thread mix, ring = their other survey papers)
// and people (authors on the map with two or more survey papers). Edges are
// works co-authored across groups and citations between their works.
const GROUPS = DATA.groups || [], PEOPLE = DATA.people || {};
const WORK_GROUPS = {};
GROUPS.forEach(function(g){ g.works.forEach(function(k){ (WORK_GROUPS[k] = WORK_GROUPS[k] || []).push(g.id); }); });
// Every person's group on each work, so a work co-authored across labs links them.
const WORK_ALL_GROUPS = {};
DATA.papers.forEach(function(p){
  const gs = {};
  (p.people || []).forEach(function(a){ const g = (PEOPLE[a] || {}).group; if (g != null) gs[g] = 1; });
  WORK_ALL_GROUPS[p.key] = Object.keys(gs).map(Number);
});
const gstate = {mode: store.get(NSKEY + "gmode") || "groups", coauth: true, cites: false, min: 1, sel: null, pos: {}};

function gvisible(g){ return g.works.some(function(k){ return P[k] && visible(P[k]); }); }
function gmatch(g){
  if (!state.q) return false;
  const hay = (g.label + " " + g.members.map(function(a){ return (PEOPLE[a] || {}).name || ""; }).join(" ") + " " +
               g.works.map(function(k){ return P[k] ? P[k].title : ""; }).join(" ")).toLowerCase();
  return hay.indexOf(state.q) >= 0;
}
function personMarks(a){
  const p = PEOPLE[a] || {};
  return (p.merge ? ' <span class="warn-mark" title="' + esc(p.merge) + '">⚠</span>' : "") +
         (p.split ? ' <span class="warn-mark" title="' + esc(p.split) + '">⇄</span>' : "");
}
// "Zhi-Bin Wang" → "Z. Wang": a surname alone is ambiguous (three Wangs lead groups here).
function surname(n){
  const t = String(n || "").trim().split(/\s+/);
  return t.length > 1 ? t[0][0] + ". " + t[t.length - 1] : t[0];
}
// People mode shows the authors who recur: >= 2 mapped works, or >= 5 survey papers.
function recurring(p){ return p.core && p.works && p.works.length && (p.works.length >= 2 || p.papers >= 5); }

// Pairwise edge weights: co-authored works (a work with members of both groups)
// and citations between the groups' works, both undirected for drawing.
function groupEdges(){
  const co = {}, ci = {};
  const add = function(m, a, b, k){ if (a === b) return; const key = a < b ? a + "-" + b : b + "-" + a; (m[key] = m[key] || []).push(k); };
  DATA.papers.forEach(function(p){
    const gs = WORK_ALL_GROUPS[p.key];
    for (let i = 0; i < gs.length; i++) for (let j = i + 1; j < gs.length; j++) add(co, gs[i], gs[j], p.key);
  });
  DATA.edges.forEach(function(e){
    (WORK_GROUPS[e[0]] || []).forEach(function(a){ (WORK_GROUPS[e[1]] || []).forEach(function(b){ add(ci, a, b, e[0] + "→" + e[1]); }); });
  });
  return {co: co, ci: ci};
}
const GEDGES = groupEdges();
function citeTies(gid){
  const out = {}, inn = {};
  DATA.edges.forEach(function(e){
    const a = WORK_GROUPS[e[0]] || [], b = WORK_GROUPS[e[1]] || [];
    if (a.indexOf(gid) >= 0) b.forEach(function(x){ if (x !== gid) out[x] = (out[x] || 0) + 1; });
    if (b.indexOf(gid) >= 0) a.forEach(function(x){ if (x !== gid) inn[x] = (inn[x] || 0) + 1; });
  });
  return {out: out, inn: inn};
}

// Deterministic force layout: phyllotaxis start, short-range charge, springs on
// co-authorship, and a pull toward an anchor per thread (so groups cluster by
// topic), then scaled to fit the box instead of clamped against its edges.
function forceLayout(nodes, links, W, H){
  const idx = {}, anchor = {};
  ORDER.forEach(function(t, i){
    const a = -Math.PI / 2 + 2 * Math.PI * i / ORDER.length;
    anchor[t] = [W / 2 + 0.36 * W * Math.cos(a), H / 2 + 0.36 * H * Math.sin(a)];
  });
  nodes.forEach(function(n, i){
    const home = anchor[n.thread] || [W / 2, H / 2], a = i * 2.399963, d = 6 * Math.sqrt(i + 1);
    n.x = home[0] + d * Math.cos(a); n.y = home[1] + d * Math.sin(a); n.vx = 0; n.vy = 0; idx[n.id] = n;
  });
  const L = links.map(function(l){ return {a: idx[l.a], b: idx[l.b], w: l.w}; }).filter(function(l){ return l.a && l.b; });
  const deg = {};   // springs are divided by degree, so a 15-author clique stays stable (as d3 does)
  L.forEach(function(l){ deg[l.a.id] = (deg[l.a.id] || 0) + 1; deg[l.b.id] = (deg[l.b.id] || 0) + 1; });
  const N = 320;
  for (let it = 0; it < N; it++){
    const alpha = 1 - it / N;
    for (let i = 0; i < nodes.length; i++){
      const p = nodes[i];
      for (let j = i + 1; j < nodes.length; j++){
        const q = nodes[j];
        let dx = q.x - p.x, dy = q.y - p.y;
        const d2 = dx * dx + dy * dy || 0.01, d = Math.sqrt(d2), min = p.r + q.r + (p.label || q.label ? 14 : 5);
        if (d > 120) continue;
        let f = 18 * alpha / d2;
        if (d < min) f += (min - d) / d * 0.45;
        dx *= f; dy *= f; p.vx -= dx; p.vy -= dy; q.vx += dx; q.vy += dy;
      }
    }
    L.forEach(function(l){
      const dx = l.b.x - l.a.x, dy = l.b.y - l.a.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = (d - (l.a.r + l.b.r + 24)) / d * 0.3 * Math.min(l.w, 2) / Math.min(deg[l.a.id], deg[l.b.id]) * alpha;
      l.a.vx += dx * f; l.a.vy += dy * f; l.b.vx -= dx * f; l.b.vy -= dy * f;
    });
    nodes.forEach(function(n){
      const home = anchor[n.thread] || [W / 2, H / 2];
      n.vx += (home[0] - n.x) * 0.02 + (W / 2 - n.x) * 0.002; n.vy += (home[1] - n.y) * 0.02 + (H / 2 - n.y) * 0.002;
      const v = Math.sqrt(n.vx * n.vx + n.vy * n.vy);
      if (v > 12){ n.vx *= 12 / v; n.vy *= 12 / v; }
      n.x += n.vx; n.y += n.vy; n.vx *= 0.6; n.vy *= 0.6;
    });
  }
  // Fit: scale the bounding box (with radii and label room) into W x H, never enlarging past 1.6x.
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  nodes.forEach(function(n){ x0 = Math.min(x0, n.x - n.r); x1 = Math.max(x1, n.x + n.r); y0 = Math.min(y0, n.y - n.r); y1 = Math.max(y1, n.y + n.r + 14); });
  const pad = 24, k = Math.min((W - 2 * pad) / Math.max(x1 - x0, 1), (H - 2 * pad) / Math.max(y1 - y0, 1), 1.6);
  nodes.forEach(function(n){ n.x = pad + (n.x - x0) * k + ((W - 2 * pad) - (x1 - x0) * k) / 2; n.y = pad + (n.y - y0) * k + ((H - 2 * pad) - (y1 - y0) * k) / 2; });
}

// Greedy label placement, largest node first: below the node, else above, else
// none (the tooltip still names it). Boxes are estimated from the text length.
function placeLabels(nodes, reserved){
  const boxes = nodes.map(function(n){ return [n.x - n.r, n.y - n.r, n.x + n.r, n.y + n.r]; }).concat(reserved || []);
  const hit = function(b){ return boxes.some(function(o){ return b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1]; }); };
  nodes.slice().sort(function(a, b){ return b.r - a.r; }).forEach(function(n){
    n.lab = null; if (!n.label) return;
    const w = n.label.length * 6.6 + 4;
    [n.y + n.r + 12, n.y - n.r - 5].some(function(y){
      const b = [n.x - w / 2, y - 11, n.x + w / 2, y + 2];
      if (hit(b)) return false;
      boxes.push(b); n.lab = y; return true;
    });
  });
}

function pie(g, cx, cy, r, mix){
  const keys = Object.keys(mix), tot = keys.reduce(function(s, k){ return s + mix[k]; }, 0);
  if (keys.length <= 1){ el("circle", {cx: cx, cy: cy, r: r, fill: tcol(keys[0]), stroke: "var(--surface)", "stroke-width": 1.5}, g); return; }
  let a0 = -Math.PI / 2;
  ORDER.filter(function(t){ return mix[t]; }).forEach(function(t){
    const a1 = a0 + 2 * Math.PI * mix[t] / tot, large = a1 - a0 > Math.PI ? 1 : 0;
    el("path", {d: "M" + cx + " " + cy + "L" + (cx + r * Math.cos(a0)) + " " + (cy + r * Math.sin(a0)) +
      "A" + r + " " + r + " 0 " + large + " 1 " + (cx + r * Math.cos(a1)) + " " + (cy + r * Math.sin(a1)) + "Z",
      fill: tcol(t), stroke: "var(--surface)", "stroke-width": 1.2}, g);
    a0 = a1;
  });
}

const GW = 980, GH = 680;
function gnodes(){
  if (gstate.mode === "people"){
    const ids = Object.keys(PEOPLE).filter(function(a){ return recurring(PEOPLE[a]); });
    return ids.map(function(a){
      const p = PEOPLE[a], mix = {};
      p.works.forEach(function(k){ if (P[k]) mix[P[k].thread] = (mix[P[k].thread] || 0) + 1; });
      const th = Object.keys(mix).sort(function(x, y){ return mix[y] - mix[x]; })[0];
      return {id: "p:" + a, person: a, thread: th, r: 4 + 3.2 * Math.sqrt(p.works.length), mix: mix, works: p.works,
              label: p.works.length >= 2 ? surname(p.name) : ""};
    });
  }
  return GROUPS.filter(function(g){ return g.works.length >= gstate.min; }).map(function(g){
    return {id: "g:" + g.id, group: g, thread: g.thread, r: 5 + 4.2 * Math.sqrt(g.works.length), mix: g.threads, works: g.works,
            ring: g.other.count, label: (g.works.length >= 2 || g.other.count >= 12) ? surname((PEOPLE[g.members[0]] || {}).name || g.label) : ""};
  });
}
function glinks(){
  const links = [];
  if (gstate.mode === "people"){
    const w = {};
    DATA.papers.forEach(function(p){
      const all = p.people || [], x = all.length > 1 ? 1 / (all.length - 1) : 0;
      const ps = all.filter(function(a){ return PEOPLE[a] && recurring(PEOPLE[a]); });
      for (let i = 0; i < ps.length; i++) for (let j = i + 1; j < ps.length; j++){ const k = "p:" + ps[i] + "|p:" + ps[j]; w[k] = (w[k] || 0) + x; }
    });
    Object.keys(w).forEach(function(k){ const ab = k.split("|"); links.push({a: ab[0], b: ab[1], w: w[k], kind: "co"}); });
    return links;
  }
  if (gstate.coauth) Object.keys(GEDGES.co).forEach(function(k){ const ab = k.split("-"); links.push({a: "g:" + ab[0], b: "g:" + ab[1], w: GEDGES.co[k].length, kind: "co"}); });
  Object.keys(GEDGES.ci).forEach(function(k){ const ab = k.split("-"); links.push({a: "g:" + ab[0], b: "g:" + ab[1], w: GEDGES.ci[k].length, kind: "ci"}); });
  return links;
}

function drawGroups(){
  const svg = document.getElementById("gsvg"); if (!svg) return;
  svg.innerHTML = "";
  svg.setAttribute("viewBox", "0 0 " + GW + " " + GH);
  const nodes = gnodes(), links = glinks();
  const key = gstate.mode + gstate.min + gstate.coauth;
  if (!gstate.pos[key]){
    // Springs follow co-authorship only, so citations do not pull unrelated labs together.
    forceLayout(nodes, links.filter(function(l){ return l.kind === "co"; }), GW, GH);
    gstate.pos[key] = {}; nodes.forEach(function(n){ gstate.pos[key][n.id] = [n.x, n.y]; });
  }
  const pos = gstate.pos[key], idx = {};
  nodes.forEach(function(n){ const xy = pos[n.id] || [GW / 2, GH / 2]; n.x = xy[0]; n.y = xy[1]; idx[n.id] = n; });
  const gT = el("g", {}, svg), gL = el("g", {}, svg), gN = el("g", {}, svg), reserved = [];
  ORDER.forEach(function(t){              // cluster title above each thread's nodes; node labels avoid it
    const ns = nodes.filter(function(n){ return n.thread === t; }); if (!ns.length) return;
    const cx = ns.reduce(function(s, n){ return s + n.x; }, 0) / ns.length;
    const y = Math.max(14, Math.min.apply(null, ns.map(function(n){ return n.y - n.r; })) - 10);
    const w = THREADS[t].name.length * 7.2;
    reserved.push([cx - w / 2, y - 12, cx + w / 2, y + 3]);
    el("text", {x: cx, y: y, "text-anchor": "middle", class: "gcluster", fill: tcol(t)}, gT).textContent = THREADS[t].name;
  });
  placeLabels(nodes, reserved);
  links.forEach(function(l){
    const a = idx[l.a], b = idx[l.b]; if (!a || !b) return;
    el("line", {x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "glink " + l.kind, "data-a": l.a, "data-b": l.b,
      "stroke-width": l.kind === "ci" ? 0.6 + 0.5 * Math.min(l.w, 5) : gstate.mode === "people" ? 0.5 + 2.5 * Math.min(l.w, 1) : 1 + 1.2 * Math.min(l.w, 4)}, gL);
  });
  nodes.forEach(function(n){
    const g = el("g", {class: "gnode", tabindex: 0, role: "button", "data-id": n.id}, gN);
    if (n.ring) el("circle", {cx: n.x, cy: n.y, r: n.r + 2.5 + Math.min(6, 1.4 * Math.log2(1 + n.ring)), fill: "none", stroke: "var(--muted)", "stroke-width": Math.min(4, 0.6 + 0.5 * Math.log2(1 + n.ring)), opacity: .45}, g);
    pie(g, n.x, n.y, n.r, n.mix);
    if (n.lab) el("text", {x: n.x, y: n.lab, "text-anchor": "middle", class: "glabel"}, g).textContent = n.label;
    let tip;
    if (n.group){
      const gg = n.group;
      tip = gg.label + "\n" + gg.works.length + " mapped work(s), " + gg.other.count + " other survey paper(s)\n" +
        gg.members.length + " core member(s): " + gg.members.slice(0, 5).map(function(a){ return (PEOPLE[a] || {}).name; }).join(", ") + (gg.members.length > 5 ? "…" : "");
    } else {
      const p = PEOPLE[n.person];
      tip = p.name + (p.affiliations && p.affiliations.length ? " · " + p.affiliations[0] : "") + "\n" + p.works.length + " mapped work(s), " + p.papers + " in the survey" +
        (p.merge ? "\n⚠ " + p.merge : "") + (p.split ? "\n⇄ " + p.split : "");
    }
    el("title", {}, g).textContent = tip;
    const pick = function(){ gselect(n.group ? n.group.id : n.person); };
    g.addEventListener("click", pick);
    g.addEventListener("keydown", function(e){ if (e.key === "Enter" || e.key === " "){ e.preventDefault(); pick(); } });
  });
  gfilter();
}

function gfilter(){
  const svg = document.getElementById("gsvg"); if (!svg) return;
  const selWork = state.sel, selGroups = WORK_ALL_GROUPS[selWork] || [];
  svg.querySelectorAll(".gnode").forEach(function(g){
    const id = g.dataset.id;
    let vis, hit, inSel, isSel;
    if (id[0] === "g"){
      const gg = GROUPS[+id.slice(2)];
      vis = gvisible(gg); hit = gmatch(gg); inSel = selGroups.indexOf(gg.id) >= 0; isSel = gstate.sel === gg.id;
    } else {
      const a = id.slice(2), p = PEOPLE[a];
      vis = p.works.some(function(k){ return P[k] && visible(P[k]); });
      hit = state.q && (p.name.toLowerCase().indexOf(state.q) >= 0);
      inSel = (P[selWork] && (P[selWork].people || []).indexOf(a) >= 0); isSel = gstate.sel === a;
    }
    g.classList.toggle("dim", !vis || (!!state.q && !hit));
    g.classList.toggle("hit", !!hit);
    g.classList.toggle("insel", !!inSel);
    g.classList.toggle("sel", !!isSel);
  });
  svg.querySelectorAll(".glink").forEach(function(l){
    const on = gstate.sel != null && (l.dataset.a === "g:" + gstate.sel || l.dataset.b === "g:" + gstate.sel || l.dataset.a === "p:" + gstate.sel || l.dataset.b === "p:" + gstate.sel);
    l.classList.toggle("on", on);
    if (l.classList.contains("ci")) l.style.display = (gstate.cites || on) ? "" : "none";
  });
  const tb = document.getElementById("gtable");
  if (tb) tb.querySelectorAll("tr[data-g]").forEach(function(tr){
    const gg = GROUPS[+tr.dataset.g];
    tr.hidden = !gvisible(gg) || (!!state.q && !gmatch(gg));
    tr.classList.toggle("sel", gstate.sel === gg.id);
  });
}
ON_FILTER.push(gfilter);
ON_SELECT.push(function(){ gfilter(); });

function mixBar(mix){
  const tot = Object.keys(mix).reduce(function(s, k){ return s + mix[k]; }, 0) || 1;
  return '<div class="mix" role="img" aria-label="thread mix">' + ORDER.filter(function(t){ return mix[t]; }).map(function(t){
    return '<span style="--c:' + tcol(t) + ';flex:' + mix[t] + '" title="' + esc(THREADS[t].name) + ": " + mix[t] + '"></span>';
  }).join("") + "</div>";
}
function gchip(gid){
  const g = GROUPS[gid]; if (!g) return "";
  return '<button class="gchip" data-g="' + gid + '" style="--c:' + tcol(g.thread) + '">' + esc(g.label) + "</button>";
}
function personLine(a){
  const p = PEOPLE[a] || {name: a};
  const bits = [p.works ? p.works.length + " mapped" : "", p.papers ? p.papers + " in survey" : "", p.hIndex != null ? "h " + p.hIndex : ""].filter(Boolean).join(" · ");
  return "<li>" + (p.url ? '<a href="' + esc(p.url) + '" target="_blank" rel="noopener">' + esc(p.name) + "</a>" : esc(p.name)) + personMarks(a) +
    ' <span class="meta">' + esc(bits) + (p.affiliations && p.affiliations.length ? " · " + esc(p.affiliations[0]) : "") + "</span></li>";
}

function ginfoHTML(){
  if (gstate.sel == null){
    const top = GROUPS.slice(0, 6);
    const flagged = Object.keys(PEOPLE).filter(function(a){ return PEOPLE[a].merge || (PEOPLE[a].split && PEOPLE[a].core); }).length;
    return '<div class="eyebrow">Research groups</div><h3>' + GROUPS.length + " groups behind " + DATA.papers.length + " works</h3>" +
      '<p class="hint">A group is a co-author community: authors of mapped works who share papers in the survey store. Size = works on this map; the ring = the group\'s other survey papers; colours = threads. Groups sit in their main thread\'s cluster. Solid links = works co-authored across groups; dashed = citations between their works, shown for the selected group (or all, by the checkbox).</p>' +
      "<dl><dt>Largest</dt><dd class=\"reflist\">" + top.map(function(g){ return gchip(g.id); }).join("") + "</dd>" +
      "<dt>Identity flags</dt><dd>" + flagged + ' author id(s) flagged: <span class="warn-mark">⚠</span> possibly two people under one S2 id, <span class="warn-mark">⇄</span> one person possibly split across ids. Hover a mark for the evidence.</dd></dl>';
  }
  if (typeof gstate.sel === "string"){
    const a = gstate.sel, p = PEOPLE[a];
    return '<div class="eyebrow">Author</div><h3>' + esc(p.name) + personMarks(a) + "</h3>" +
      '<div class="meta">' + esc((p.affiliations || []).join("; ") || "affiliation not in S2") + (p.hIndex != null ? " · h-index " + p.hIndex + " · " + p.paperCount + " papers (S2)" : "") +
      (p.url ? ' · <a href="' + esc(p.url) + '" target="_blank" rel="noopener">S2 profile</a>' : "") + "</div>" +
      (p.merge ? '<p class="flag">⚠ ' + esc(p.merge) + "</p>" : "") + (p.split ? '<p class="flag">⇄ ' + esc(p.split) + "</p>" : "") +
      "<dl><dt>Group</dt><dd>" + (p.group != null ? gchip(p.group) : "none") + "</dd>" +
      "<dt>Mapped works (" + p.works.length + ')</dt><dd class="reflist">' + p.works.map(refChip).join("") + "</dd>" +
      "<dt>In the survey store</dt><dd>" + p.papers + " paper(s)</dd></dl>";
  }
  const g = GROUPS[gstate.sel];
  const years = g.works.map(function(k){ return P[k] ? P[k].year : null; }).filter(Boolean);
  const ties = citeTies(g.id);
  const tieList = function(m){ return Object.keys(m).sort(function(a, b){ return m[b] - m[a]; }).slice(0, 4).map(function(x){ return gchip(+x) + ' <span class="meta">×' + m[x] + "</span>"; }).join(" ") || '<span class="hint">none on this map</span>'; };
  const co = Object.keys(GEDGES.co).filter(function(k){ return k.split("-").map(Number).indexOf(g.id) >= 0; })
    .map(function(k){ const ab = k.split("-").map(Number); return [ab[0] === g.id ? ab[1] : ab[0], GEDGES.co[k]]; });
  const facet = SHAPE.facet ? (function(){ const c = {}; g.works.forEach(function(k){ const v = P[k] && P[k].facets[SHAPE.facet]; if (v) c[v] = (c[v] || 0) + 1; }); return Object.keys(c).map(function(v){ return esc(v) + " " + c[v]; }).join(" · "); })() : "";
  const cites = g.works.reduce(function(s, k){ return s + (P[k] ? P[k].cites : 0); }, 0);
  const other = g.other || {count: 0, decisions: {}, top: []};
  const byYear = g.works.slice().sort(function(a, b){ return tval(P[a]) - tval(P[b]); });
  return '<div class="eyebrow" style="--c:' + tcol(g.thread) + '"><span class="dot"></span>' + esc((THREADS[g.thread] || {}).name || "") + " · group " + (g.id + 1) + " of " + GROUPS.length + "</div>" +
    "<h3>" + esc(g.label) + "</h3>" +
    '<div class="meta">' + esc(g.affiliations.join("; ") || "affiliations not in S2") + "</div>" + mixBar(g.threads) +
    '<div class="gstats"><span><b>' + g.works.length + "</b> mapped</span><span><b>" + other.count + "</b> other in survey</span><span><b>" + g.members.length + "</b> core people</span><span><b>" + cites + "</b> S2 cites</span>" +
    (years.length ? "<span><b>" + Math.min.apply(null, years) + (Math.max.apply(null, years) !== Math.min.apply(null, years) ? "–" + Math.max.apply(null, years) : "") + "</b> active</span>" : "") + "</div>" +
    '<button class="chip" id="gmark">' + (state.highlight && state.highlightOf === g.id ? "Clear timeline marks" : "Mark these works on the timeline") + "</button>" +
    "<dl><dt>Mapped works</dt><dd class=\"reflist\">" + byYear.map(refChip).join("") + "</dd>" +
    (facet ? "<dt>" + esc(SHAPE.label || SHAPE.facet) + "</dt><dd>" + facet + "</dd>" : "") +
    "<dt>People (" + g.members.length + " core" + (g.extended.length ? ", +" + g.extended.length + " one-paper co-authors" : "") + ')</dt><dd><ul class="people">' + g.members.slice(0, 14).map(personLine).join("") + "</ul>" +
    (g.members.length > 14 ? '<span class="hint">+' + (g.members.length - 14) + " more</span>" : "") + "</dd>" +
    "<dt>Co-authored with</dt><dd>" + (co.length ? co.map(function(c){ return gchip(c[0]) + " " + c[1].map(refChip).join(""); }).join("<br>") : '<span class="hint">no cross-group works on this map</span>') + "</dd>" +
    "<dt>Cites</dt><dd>" + tieList(ties.out) + "</dd><dt>Cited by</dt><dd>" + tieList(ties.inn) + "</dd>" +
    "<dt>Other survey papers (" + other.count + ")</dt><dd>" + Object.keys(other.decisions).map(function(k){ return esc(k) + " " + other.decisions[k]; }).join(" · ") +
    (other.top.length ? '<ul class="people">' + other.top.map(function(t){ return "<li>" + esc(t.title) + ' <span class="meta">' + (t.year || "") + " · " + (t.cites || 0) + "c · " + esc(t.decision || "untriaged") + "</span></li>"; }).join("") + "</ul>" : "") + "</dd></dl>";
}
function renderGinfo(){
  const box = document.getElementById("ginfo"); if (!box) return;
  box.innerHTML = ginfoHTML();
  const mark = document.getElementById("gmark");
  if (mark) mark.onclick = function(){
    const g = GROUPS[gstate.sel];
    if (state.highlight && state.highlightOf === g.id){ state.highlight = null; state.highlightOf = null; }
    else { state.highlight = new Set(g.works); state.highlightOf = g.id; $(".board").scrollIntoView({behavior: "smooth", block: "start"}); }
    applyFilters(); renderGinfo();
  };
}
function gselect(id){
  gstate.sel = (gstate.sel === id) ? null : id;
  renderGinfo(); gfilter();
}

function gtableHTML(){
  return '<table class="grid" id="gtable"><thead><tr><th>#</th><th>Group</th><th>Affiliation</th><th>Mapped</th><th>Other in survey</th><th>Threads</th><th>Years</th><th>Core people</th></tr></thead><tbody>' +
    GROUPS.map(function(g){
      const ys = g.works.map(function(k){ return P[k] ? P[k].year : null; }).filter(Boolean);
      const flags = g.members.some(function(a){ return PEOPLE[a] && (PEOPLE[a].merge || PEOPLE[a].split); });
      return '<tr data-g="' + g.id + '" tabindex="0"><td class="meta">' + (g.id + 1) + "</td><td><strong>" + esc((PEOPLE[g.members[0]] || {}).name || g.label) + "</strong>" + (flags ? ' <span class="warn-mark" title="a member has an identity flag">⚠</span>' : "") + "</td><td>" + esc(g.affiliations[0] || "") +
        "</td><td>" + g.works.length + "</td><td>" + g.other.count + "</td><td>" + mixBar(g.threads) + "</td><td class=\"meta\">" + (ys.length ? Math.min.apply(null, ys) + (Math.max.apply(null, ys) > Math.min.apply(null, ys) ? "–" + Math.max.apply(null, ys) : "") : "") +
        "</td><td>" + g.members.slice(0, 4).map(function(a){ return esc((PEOPLE[a] || {}).name || a); }).join(", ") + (g.members.length > 4 ? " +" + (g.members.length - 4) : "") + "</td></tr>";
    }).join("") + "</tbody></table>";
}

if (GROUPS.length) addTab("groups", "Research groups", function(){
  const legend = ORDER.map(function(t){ return '<span><span class="sw" style="--c:' + tcol(t) + '"></span>' + esc(THREADS[t].name) + "</span>"; }).join("") +
    '<span><svg width="26" height="14" aria-hidden="true"><circle cx="13" cy="7" r="4" fill="var(--muted)"/><circle cx="13" cy="7" r="6.5" fill="none" stroke="var(--muted)" stroke-width="1.5" opacity=".6"/></svg> ring = other survey papers</span>' +
    '<span><svg width="30" height="10" aria-hidden="true"><path d="M0 5H30" class="glink co" stroke-width="2.4"/></svg> co-authored works</span>' +
    '<span><svg width="30" height="10" aria-hidden="true"><path d="M0 5H30" class="glink ci" stroke-width="1.2"/></svg> citations</span>';
  return '<div class="gview">' +
    '<div class="controls"><div class="group"><span class="lbl">Show</span>' +
      '<button class="chip" data-mode="groups" aria-pressed="' + (gstate.mode === "groups") + '">Groups</button>' +
      '<button class="chip" data-mode="people" aria-pressed="' + (gstate.mode === "people") + '">People</button></div>' +
      '<label class="tog"><input type="checkbox" id="gco"' + (gstate.coauth ? " checked" : "") + "> co-authorship</label>" +
      '<label class="tog"><input type="checkbox" id="gci"' + (gstate.cites ? " checked" : "") + "> all citation links</label>" +
      '<span class="group"><span class="lbl">Min. mapped works</span><select id="gmin">' + [1, 2, 3].map(function(n){ return '<option value="' + n + '"' + (gstate.min === n ? " selected" : "") + ">" + n + "</option>"; }).join("") + "</select></span>" +
      '<span class="hint">Thread chips and search above filter this view too.</span></div>' +
    '<div class="gmain"><div class="board"><div class="scroller"><svg id="gsvg" role="img" aria-label="Network of research groups"></svg></div><div class="legend">' + legend + "</div></div>" +
    '<aside class="detail" id="ginfo" aria-live="polite"></aside></div>' +
    '<div class="tablewrap card">' + gtableHTML() + "</div></div>";
}, function(panel){
  panel.querySelectorAll("[data-mode]").forEach(function(b){ b.onclick = function(){
    gstate.mode = b.dataset.mode; store.set(NSKEY + "gmode", gstate.mode); gstate.sel = null; renderTab(); }; });
  panel.querySelector("#gco").onchange = function(e){ gstate.coauth = e.target.checked; drawGroups(); };
  panel.querySelector("#gci").onchange = function(e){ gstate.cites = e.target.checked; gfilter(); };
  panel.querySelector("#gmin").onchange = function(e){ gstate.min = +e.target.value; drawGroups(); };
  panel.querySelectorAll("#gtable tr[data-g]").forEach(function(tr){
    const pick = function(){ gselect(+tr.dataset.g); document.getElementById("ginfo").scrollIntoView({behavior: "smooth", block: "nearest"}); };
    tr.onclick = pick; tr.onkeydown = function(e){ if (e.key === "Enter"){ e.preventDefault(); pick(); } };
  });
  drawGroups(); renderGinfo();
});
document.addEventListener("click", function(e){
  const b = e.target.closest(".gchip"); if (!b) return;
  const remount = state.tab !== "groups" || gstate.mode !== "groups";
  gstate.mode = "groups"; gstate.sel = +b.dataset.g;
  if (remount) showTab("groups"); else { renderGinfo(); gfilter(); }
  $("#tabsec").scrollIntoView({behavior: "smooth", block: "start"});
});

