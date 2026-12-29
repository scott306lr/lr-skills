// ---------- timeline ----------
const W = 1560, LEFT = 168, PINW = LEFT - 12, RIGHT = 24, ROWH = 22, LANEPAD = 14, TOP = 30;
const years = DATA.papers.map(tval);
const T1 = Math.max.apply(null, years.concat([DATA.today || 0])) + 0.15;
const TS = Math.max(Math.floor(T1) - 3, Math.floor(Math.min.apply(null, years)));  // detailed window start
const T0 = Math.min(Math.floor(Math.min.apply(null, years)), TS);
const SPLIT = T0 < TS ? 0.17 : 0;
function X(t){
  const span = W - LEFT - RIGHT;
  if (t < TS) return LEFT + span * SPLIT * (Math.max(t, T0) - T0) / Math.max(TS - T0, 1);
  return LEFT + span * (SPLIT + (1 - SPLIT) * (t - TS) / (T1 - TS));
}
const ctx = document.createElement("canvas").getContext("2d");
function textW(s, font){ ctx.font = font || "12px 'Atkinson Hyperlegible', system-ui, sans-serif"; return ctx.measureText(s).width; }
// Greedy word wrap of s into lines no wider than maxW at the given canvas font.
function wrapText(s, font, maxW){
  const lines = [];
  String(s || "").split(/\s+/).filter(Boolean).forEach(function(w){
    const last = lines.length ? lines[lines.length - 1] + " " + w : null;
    if (last !== null && textW(last, font) <= maxW) lines[lines.length - 1] = last; else lines.push(w);
  });
  return lines;
}
const NAMEFONT = "700 13px 'Bricolage Grotesque', 'Segoe UI', system-ui, sans-serif", SUBFONT = "11px 'Atkinson Hyperlegible', 'Segoe UI', system-ui, sans-serif";
let POS = {};
const NS = "http://www.w3.org/2000/svg";
function el(tag, attrs, parent){ const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; }

function shape(g, p, r){
  const c = tcol(p.thread), s = shapeOf(p);
  const stroke = p.counter ? "var(--warn)" : c;
  if (s === "diamond") el("path", {d: "M0 " + (-r - 1) + "L" + (r + 1) + " 0L0 " + (r + 1) + "L" + (-r - 1) + " 0Z", fill: "var(--surface)", stroke: stroke, "stroke-width": 2}, g);
  else if (s === "square") el("rect", {x: -r + 0.5, y: -r + 0.5, width: 2 * r - 1, height: 2 * r - 1, fill: "var(--surface)", stroke: stroke, "stroke-width": 2}, g);
  else if (s === "half"){ el("circle", {r: r, fill: "var(--surface)", stroke: stroke, "stroke-width": 2}, g); el("path", {d: "M0 " + (-r + 2) + "A" + (r - 2) + " " + (r - 2) + " 0 0 1 0 " + (r - 2) + "Z", fill: c}, g); }
  else if (s === "dot") el("circle", {r: r - 1, fill: c, stroke: c, "stroke-width": 1}, g);
  else el("circle", {r: r, fill: c, stroke: stroke, "stroke-width": 2}, g);
  const ring = ringOf(p);
  if (ring) el("circle", {r: r + 4, fill: "none", stroke: "var(--accent)", "stroke-width": 1.4, "stroke-dasharray": ring === "solid" ? "none" : "2 2"}, g);
}

function build(){
  const svg = $("#tl"), pinSvg = $("#tlpin"); svg.innerHTML = ""; pinSvg.innerHTML = ""; POS = {};
  let y = TOP, WD = W;  // WD: drawn width, grown so the latest labels fit past the axis
  const lanes = [], gLanes = el("g", {}, svg), gTicks = el("g", {}, svg), gLinks = el("g", {id: "links"}, svg), gNodes = el("g", {}, svg);
  const gPin = el("g", {}, pinSvg);  // lane names: a fixed column (#tlpin) beside the scrolling plot
  ORDER.forEach(function(t, i){
    const ps = DATA.papers.filter(function(p){ return p.thread === t; }).sort(function(a, b){ return tval(a) - tval(b); });
    const rows = [];
    ps.forEach(function(p){
      const b = badgeOf(p);
      const x = X(tval(p)), w = textW(p.short) + (b ? textW(b) + 6 : 0) + 22;
      let r = rows.findIndex(function(end){ return end < x - 8; });
      if (r < 0){ rows.push(0); r = rows.length - 1; }
      rows[r] = x + w; POS[p.key] = {x: x, row: r}; WD = Math.max(WD, Math.ceil(x + w + RIGHT));
    });
    const nameL = wrapText(THREADS[t].name, NAMEFONT, PINW - 22), subL = wrapText(THREADS[t].sub, SUBFONT, PINW - 22).concat([ps.length + " works"]);
    const h = Math.max(rows.length * ROWH + LANEPAD * 2, 3 * ROWH + LANEPAD * 2, 8 + nameL.length * 16 + subL.length * 15 + 12);
    lanes.push(el("rect", {x: 0, y: y, width: W, height: h, fill: i % 2 ? "var(--soft)" : "var(--surface)", opacity: i % 2 ? .55 : 1}, gLanes));
    el("rect", {x: 0, y: y, width: PINW, height: h, fill: "var(--surface)"}, gPin);
    el("rect", {x: 0, y: y, width: PINW, height: h, fill: tcol(t), opacity: i % 2 ? .12 : .07}, gPin);
    el("rect", {x: 0, y: y, width: 4, height: h, fill: tcol(t)}, gPin);
    let ty = y + 6;
    nameL.forEach(function(s){ ty += 16; el("text", {x: 14, y: ty, class: "lane-name", fill: tcol(t)}, gPin).textContent = s; });
    subL.forEach(function(s){ ty += 15; el("text", {x: 14, y: ty, class: "lane-sub"}, gPin).textContent = s; });
    ps.forEach(function(p){ POS[p.key].y = y + LANEPAD + POS[p.key].row * ROWH + ROWH / 2; });
    y += h;
  });
  const H = y + 8;
  lanes.forEach(function(r){ r.setAttribute("width", WD); });
  // The plot's own label gutter (x < PINW) sits behind the fixed column, so the plot view starts at PINW.
  svg.setAttribute("viewBox", PINW + " 0 " + (WD - PINW) + " " + H); svg.setAttribute("width", WD - PINW); svg.setAttribute("height", H);
  el("rect", {x: 0, y: 0, width: PINW, height: TOP - 6, fill: "var(--surface)"}, gPin);
  el("line", {x1: PINW - .5, x2: PINW - .5, y1: 0, y2: H, stroke: "var(--line)"}, gPin);
  pinSvg.setAttribute("viewBox", "0 0 " + PINW + " " + H); pinSvg.setAttribute("width", PINW); pinSvg.setAttribute("height", H);
  const ticks = [];
  if (SPLIT){ for (let yr = T0; yr < TS; yr += Math.max(1, Math.ceil((TS - T0) / 3))) if (X(TS) - X(yr) > 90) ticks.push([yr, String(yr)]); }
  for (let yr = TS; yr <= Math.floor(T1); yr++){ ticks.push([yr, String(yr)]); if (yr + .5 < T1) ticks.push([yr + .5, "H2"]); }
  ticks.forEach(function(tk){
    const x = X(tk[0]), half = tk[1] === "H2";
    el("line", {x1: x, x2: x, y1: TOP - 6, y2: H - 8, stroke: "var(--line)", "stroke-width": half ? .6 : 1, "stroke-dasharray": half ? "2 4" : "none"}, gTicks);
    el("text", {x: x + 3, y: TOP - 12, class: "tick"}, gTicks).textContent = tk[1];
  });
  if (SPLIT) el("text", {x: X(TS) - 8, y: TOP - 12, class: "tick", "text-anchor": "end"}, gTicks).textContent = "≀ compressed";
  if (DATA.today){
    const tx = X(DATA.today);
    el("line", {x1: tx, x2: tx, y1: TOP - 6, y2: H - 8, stroke: "var(--accent)", "stroke-width": 1}, gTicks);
    el("text", {x: tx - 3, y: TOP - 12, class: "tick", "text-anchor": "end", fill: "var(--accent)"}, gTicks).textContent = "today";
  }
  DATA.papers.forEach(function(p){
    const pos = POS[p.key];
    const g = el("g", {class: "node", transform: "translate(" + pos.x + "," + pos.y + ")", tabindex: 0, role: "button", "data-k": p.key, "aria-label": p.title + " (" + p.year + ")"}, gNodes);
    el("title", {}, g).textContent = p.title + " — " + p.year + (p.approx ? " (month approximate)" : "");
    shape(g, p, shapeOf(p) === "dot" ? 5 : 6);
    const label = el("text", {x: 11, y: 4}, g);
    label.appendChild(document.createTextNode(p.short));
    if (badgeOf(p)){ const t = el("tspan", {class: "badge", dx: 4}, label); t.textContent = badgeOf(p); }
    g.addEventListener("click", function(){ select(p.key); });
    g.addEventListener("keydown", function(e){ if (e.key === "Enter" || e.key === " "){ e.preventDefault(); select(p.key); } });
  });
  applyFilters();
}
// The shadow on the lane-name column shows only while the plot is scrolled under it.
$("#scroller").addEventListener("scroll", function(e){ $("#tlwrap").classList.toggle("scrolled", e.target.scrollLeft > 0); }, {passive: true});

function visible(p){
  if (!state.threads.has(p.thread)) return false;
  if (state.shape.size && !state.shape.has(p.facets[SHAPE.facet])) return false;
  if (state.ringOnly && !ringOf(p)) return false;
  for (const f in state.filters){ if (state.filters[f].size && !state.filters[f].has(p.facets[f])) return false; }
  return true;
}
function haystack(p){ return (p.title + " " + p.short + " " + Object.values(p.fields).join(" ")).toLowerCase(); }
function applyFilters(){
  const hl = state.highlight;
  document.querySelectorAll("#tl .node").forEach(function(g){
    const p = P[g.dataset.k];
    const hit = (state.q && haystack(p).indexOf(state.q) >= 0) || (hl && hl.has(p.key));
    g.classList.toggle("dim", !visible(p) || ((state.q || hl) && !hit));
    g.classList.toggle("hit", !!hit);
    g.classList.toggle("sel", p.key === state.sel);
  });
  drawLinks();
  ON_FILTER.forEach(function(f){ f(); });
}
function curve(a, b){
  const A = POS[a], B = POS[b], mx = (A.x + B.x) / 2;
  return "M" + A.x + " " + A.y + "C" + mx + " " + A.y + " " + mx + " " + B.y + " " + B.x + " " + B.y;
}
function drawLinks(){
  const g = $("#links"); if (!g) return; g.innerHTML = "";
  const show = function(k){ return visible(P[k]); };
  if (state.allLinks) DATA.edges.forEach(function(e){ if (show(e[0]) && show(e[1])) el("path", {d: curve(e[0], e[1]), fill: "none", stroke: "var(--muted)", "stroke-width": .6, opacity: .25}, g); });
  const s = state.sel; if (!s) return;
  (OUT[s] || []).forEach(function(b){ if (show(b)) el("path", {d: curve(s, b), fill: "none", stroke: "var(--muted)", "stroke-width": 1.6, opacity: .85}, g); });
  (IN[s] || []).forEach(function(a){ if (show(a)) el("path", {d: curve(a, s), fill: "none", stroke: "var(--accent)", "stroke-width": 1.6, opacity: .85}, g); });
}

// ---------- legend ----------
(function(){
  const s = function(inner){ return '<svg width="22" height="18" viewBox="-11 -9 22 18" aria-hidden="true">' + inner + "</svg>"; };
  const glyph = {
    circle: '<circle r="6" fill="var(--muted)" stroke="var(--muted)" stroke-width="2"/>',
    diamond: '<path d="M0 -7L7 0L0 7L-7 0Z" fill="var(--surface)" stroke="var(--muted)" stroke-width="2"/>',
    half: '<circle r="6" fill="var(--surface)" stroke="var(--muted)" stroke-width="2"/><path d="M0 -4A4 4 0 0 1 0 4Z" fill="var(--muted)"/>',
    square: '<rect x="-5.5" y="-5.5" width="11" height="11" fill="var(--surface)" stroke="var(--muted)" stroke-width="2"/>',
    dot: '<circle r="4" fill="var(--muted)"/>',
  };
  const items = [];
  if (SHAPE.facet) Object.keys(SHAPE.map).forEach(function(v){ items.push("<span>" + s(glyph[SHAPE.map[v]] || glyph.circle) + " " + esc(words(v)) + "</span>"); });
  items.push("<span>" + s('<circle r="5" fill="var(--surface)" stroke="var(--warn)" stroke-width="2"/>') + " counter-evidence</span>");
  const signs = Object.keys(BADGE.map).filter(function(v){ return BADGE.map[v]; });
  if (signs.length) items.push("<span>" + esc(BADGE.label) + ": " + signs.map(function(v){ return "<code>" + esc(BADGE.map[v]) + "</code> " + esc(words(v)); }).join(", ") + "</span>");
  if (RING.facet) items.push("<span>" + s('<circle r="4" fill="var(--muted)"/><circle r="8" fill="none" stroke="var(--accent)" stroke-width="1.4"/>') + " " + esc(RING.label) + (RING.dashed.length ? " (dashed: " + esc(RING.dashed.map(words).join(", ")) + ")" : "") + "</span>");
  items.push('<span><svg width="30" height="10" aria-hidden="true"><path d="M0 5H30" stroke="var(--muted)" stroke-width="2"/></svg> builds on</span>');
  items.push('<span><svg width="30" height="10" aria-hidden="true"><path d="M0 5H30" stroke="var(--accent)" stroke-width="2"/></svg> built upon by</span>');
  $("#legend").innerHTML = items.join("");
})();

