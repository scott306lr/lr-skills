// ---------- timeline ----------
const ROWH = 22, LANEPAD = 14, TOP = 30;
const ctx = document.createElement("canvas").getContext("2d");
function textW(s, font){ ctx.font = font; return ctx.measureText(s).width; }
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
const LABELFONT = "700 12px 'Atkinson Hyperlegible', 'Segoe UI', system-ui, sans-serif", BADGEFONT = "10px 'IBM Plex Mono', ui-monospace, monospace";
let POS = {};        // where each work is drawn: x, y, and the end of its label
let beforeNewest = 0; // px between what is in view and the newest end
const NS = "http://www.w3.org/2000/svg";
function el(tag, attrs, parent){ const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; }

const markRadius = function(p){ return shapeOf(p) === "dot" ? 5 : 6; };
// How far the mark of a work reaches from its place, with its ring, and where its label starts.
const markReach = function(p){ return markRadius(p) + (ringOf(p) ? 5 : 2); };
const labelStart = function(p){ return markReach(p) + 5; };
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
  const svg = $("#tl"), pinSvg = $("#tlpin"), scroller = $("#scroller");
  const pinW = window.innerWidth < 600 ? 112 : 156;  // the lane names: a fixed column (#tlpin) beside the scrolling plot
  svg.innerHTML = ""; pinSvg.innerHTML = ""; pinSvg.setAttribute("width", pinW);
  svg.setAttribute("width", 0);  // or the old plot would count as room
  const plot = timeline(DATA.papers.map(function(p){
    const badge = badgeOf(p) ? textW(badgeOf(p), BADGEFONT) + 5 : 0;
    // A chosen work has a bold label, and must have the room for it.
    return {key: p.key, lane: p.thread, t: tval(p), before: markReach(p), after: labelStart(p) + textW(p.short, LABELFONT) + badge};
  }), DATA.today, scroller.clientWidth);
  POS = plot.place;
  let y = TOP;
  const gLanes = el("g", {}, svg), gTicks = el("g", {}, svg); el("g", {id: "links"}, svg);
  const gNodes = el("g", {}, svg), gPin = el("g", {}, pinSvg);
  ORDER.forEach(function(t, i){
    const ps = DATA.papers.filter(function(p){ return p.thread === t; });
    const count = ps.length + (ps.length === 1 ? " work" : " works");
    const nameL = wrapText(THREADS[t].name, NAMEFONT, pinW - 22), subL = wrapText(THREADS[t].sub, SUBFONT, pinW - 22).concat([count]);
    const h = Math.max(Math.max(plot.rows[t], 3) * ROWH + LANEPAD * 2, 8 + nameL.length * 16 + subL.length * 15 + 12);
    el("rect", {x: 0, y: y, width: plot.width, height: h, class: i % 2 ? "lane alt" : "lane"}, gLanes);
    el("rect", {x: 0, y: y, width: pinW, height: h, fill: "var(--surface)"}, gPin);
    el("rect", {x: 0, y: y, width: pinW, height: h, fill: tcol(t), opacity: i % 2 ? .12 : .07}, gPin);
    el("rect", {x: 0, y: y, width: 4, height: h, fill: tcol(t)}, gPin);
    let ty = y + 6;
    nameL.forEach(function(s){ ty += 16; el("text", {x: 14, y: ty, class: "lane-name", fill: tcol(t)}, gPin).textContent = s; });
    subL.forEach(function(s){ ty += 15; el("text", {x: 14, y: ty, class: "lane-sub"}, gPin).textContent = s; });
    ps.forEach(function(p){ POS[p.key].y = y + LANEPAD + POS[p.key].row * ROWH + ROWH / 2; });
    y += h;
  });
  const H = y;
  svg.setAttribute("viewBox", "0 0 " + plot.width + " " + H); svg.setAttribute("width", plot.width); svg.setAttribute("height", H);
  el("line", {x1: pinW - .5, x2: pinW - .5, y1: 0, y2: H, stroke: "var(--line)"}, gPin);
  pinSvg.setAttribute("viewBox", "0 0 " + pinW + " " + H); pinSvg.setAttribute("height", H);
  plot.ticks.forEach(function(tk){
    el("line", {x1: tk.x, x2: tk.x, y1: TOP - 6, y2: H, stroke: "var(--line)", "stroke-width": tk.half ? .6 : 1, "stroke-dasharray": tk.half ? "2 4" : "none"}, gTicks);
    el("text", {x: tk.x + 3, y: TOP - 12, class: "tick"}, gTicks).textContent = tk.text;
  });
  if (plot.fold != null) el("text", {x: plot.fold - 8, y: TOP - 12, class: "tick", "text-anchor": "end"}, gTicks).textContent = plot.fold > 200 ? "≀ compressed" : "≀";
  if (plot.today != null){
    el("line", {x1: plot.today, x2: plot.today, y1: TOP - 6, y2: H, stroke: "var(--accent)", "stroke-width": 1}, gTicks);
    el("text", {x: plot.today - 3, y: TOP - 12, class: "tick now", "text-anchor": "end"}, gTicks).textContent = "today";
  }
  DATA.papers.forEach(function(p){
    const pos = POS[p.key];
    const g = el("g", {class: ORDER.indexOf(p.thread) % 2 ? "node alt" : "node", transform: "translate(" + pos.x + "," + pos.y + ")", tabindex: 0, role: "button", "data-k": p.key, "aria-label": p.title + " (" + p.year + ")"}, gNodes);
    el("title", {}, g).textContent = p.title + " — " + p.year + (p.approx ? " (month approximate)" : "");
    shape(g, p, markRadius(p));
    const label = el("text", {x: labelStart(p), y: 4}, g);
    label.appendChild(document.createTextNode(p.short));
    if (badgeOf(p)){ const t = el("tspan", {class: "badge", dx: 4}, label); t.textContent = badgeOf(p); }
    g.addEventListener("click", function(){ select(p.key); });
    g.addEventListener("keydown", function(e){ if (e.key === "Enter" || e.key === " "){ e.preventDefault(); select(p.key); } });
  });
  applyFilters();
  // It opens at the newest works, and keeps its place when it is drawn again.
  scroller.scrollLeft = scroller.scrollWidth - scroller.clientWidth - beforeNewest;
  showBeyond();
  markHeight($(".main"));
}
// Says how many works are out of sight, on buttons that go there; and the lane names
// get a shadow while works are under them.
function showBeyond(){
  const scroller = $("#scroller"), scrolls = scroller.scrollWidth > scroller.clientWidth + 1;
  const hidden = outOfSight(Object.values(POS), scroller.scrollLeft, scroller.clientWidth);
  const say = function(button, n, text){ button.textContent = text; button.style.visibility = n ? "visible" : "hidden"; };
  beforeNewest = scroller.scrollWidth - scroller.clientWidth - scroller.scrollLeft;
  $("#beyond").hidden = !scrolls;
  say($("#earlier"), hidden.earlier, "← " + hidden.earlier + (hidden.earlier === 1 ? " earlier work" : " earlier works"));
  say($("#later"), hidden.later, hidden.later + (hidden.later === 1 ? " later work →" : " later works →"));
  $("#tlwrap").classList.toggle("scrolled", scroller.scrollLeft > 0);
}
$("#scroller").addEventListener("scroll", showBeyond, {passive: true});
[["#earlier", -0.8], ["#later", 0.8]].forEach(function(b){
  $(b[0]).onclick = function(){ const s = $("#scroller"); s.scrollBy({left: b[1] * s.clientWidth, behavior: "smooth"}); };
});
ON_RESIZE.push(build);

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

