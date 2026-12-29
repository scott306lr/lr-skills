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

// A mark is as large as its grade says, and a work nobody read in depth has a thin one.
const RADIUS = {5: 7.5, 4: 6, 3: 4.5}, SMALLEST = 3.5;
const markRadius = function(p){ return RADIUS[p.grade] || SMALLEST; };
// How far the mark of a work reaches from its place, with its ring, and where its label starts.
const markReach = function(p){ return markRadius(p) + (ringOf(p) ? 4 : 1.5); };
const labelStart = function(p){ return markReach(p) + 5; };
function shape(g, p, r){
  const c = tcol(p.thread), s = shapeOf(p);
  const stroke = p.counter ? "var(--warn)" : c, w = p.read ? 2 : 1.2;
  if (s === "diamond") el("path", {d: "M0 " + (-r - 1) + "L" + (r + 1) + " 0L0 " + (r + 1) + "L" + (-r - 1) + " 0Z", fill: "var(--surface)", stroke: stroke, "stroke-width": w}, g);
  else if (s === "square") el("rect", {x: -r + 0.5, y: -r + 0.5, width: 2 * r - 1, height: 2 * r - 1, fill: "var(--surface)", stroke: stroke, "stroke-width": w}, g);
  else if (s === "half"){ el("circle", {r: r, fill: "var(--surface)", stroke: stroke, "stroke-width": w}, g); el("path", {d: "M0 " + (-r + 2) + "A" + (r - 2) + " " + (r - 2) + " 0 0 1 0 " + (r - 2) + "Z", fill: c}, g); }
  else if (s === "dot"){ el("circle", {r: r, fill: "var(--surface)", stroke: stroke, "stroke-width": w}, g); el("circle", {r: r * 0.4, fill: c}, g); }
  else el("circle", {r: r, fill: p.read ? c : "var(--surface)", stroke: stroke, "stroke-width": w}, g);
  const ring = ringOf(p);
  if (ring) el("circle", {r: r + 3, fill: "none", stroke: "var(--accent)", "stroke-width": 1.4, "stroke-dasharray": ring === "solid" ? "none" : "2 2"}, g);
}

function build(works){
  const svg = $("#tl"), pinSvg = $("#tlpin"), scroller = $("#scroller");
  const pinW = window.innerWidth < 600 ? 112 : 156;  // the lane names: a fixed column (#tlpin) beside the scrolling plot
  svg.innerHTML = ""; pinSvg.innerHTML = ""; pinSvg.setAttribute("width", pinW);
  svg.setAttribute("width", 0);  // or the old plot would count as room
  const plot = timeline(works.map(function(p){
    return {key: p.key, lane: p.thread, t: tval(p), rank: p.rank[DATA.orders[0].id], reach: markReach(p), after: labelStart(p) + labelWidth(p)};
  }), DATA.today, scroller.clientWidth);
  POS = plot.place;
  let y = TOP;
  const gLanes = el("g", {}, svg), gTicks = el("g", {}, svg); el("g", {id: "links"}, svg);
  const gNodes = el("g", {}, svg), gPin = el("g", {}, pinSvg);
  const lanes = ORDER.filter(function(t){ return plot.rows[t]; });
  lanes.forEach(function(t, i){
    const ps = works.filter(function(p){ return p.thread === t; }), all = DATA.papers.filter(function(p){ return p.thread === t; }).length;
    const count = (ps.length < all ? ps.length + " of " : "") + all + (all === 1 ? " work" : " works");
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
  works.forEach(function(p){
    const pos = POS[p.key];
    const g = el("g", {class: "node" + (lanes.indexOf(p.thread) % 2 ? " alt" : "") + (p.read ? "" : " unread"), transform: "translate(" + pos.x + "," + pos.y + ")", tabindex: 0, role: "button", "data-k": p.key, "aria-label": p.title + " (" + p.year + "), " + gradeOf(p) + (p.read ? "" : ", not read in depth")}, gNodes);
    el("title", {}, g).textContent = p.title + " — " + p.year + (p.approx ? " (month approximate)" : "");
    shape(g, p, markRadius(p));
    if (pos.named) label(g, p, labelStart(p), "start");
    else [["pointerenter", p], ["focus", p], ["pointerleave", null], ["blur", null]].forEach(function(e){ g.addEventListener(e[0], function(){ nameOne(e[1]); }); });
    g.addEventListener("click", function(){ select(p.key); });
    g.addEventListener("keydown", function(e){ if (e.key === "Enter" || e.key === " "){ e.preventDefault(); select(p.key); } });
  });
  el("g", {id: "tlname"}, svg);
  // It opens at the newest works, and keeps its place when it is drawn again.
  scroller.scrollLeft = scroller.scrollWidth - scroller.clientWidth - beforeNewest;
  showBeyond();
}
// A chosen work has a bold label, and must have the room for it.
const labelWidth = function(p){ return textW(p.short, LABELFONT) + (badgeOf(p) ? textW(badgeOf(p), BADGEFONT) + 5 : 0); };
function label(g, p, x, anchor){
  const text = el("text", {x: x, y: 4, "text-anchor": anchor}, g);
  text.appendChild(document.createTextNode(p.short));
  if (badgeOf(p)){ const t = el("tspan", {class: "badge", dx: 4}, text); t.textContent = badgeOf(p); }
}
// Names a mark that has no room for a label, over all else: `p`, which someone points at,
// else the selected work.
function nameOne(p){
  const over = $("#tlname"), work = p || P[state.sel], pos = work && POS[work.key];
  if (!over) return;
  over.innerHTML = "";
  if (!pos || pos.named) return;
  const w = labelWidth(work), left = pos.x + labelStart(work) + w > +$("#tl").getAttribute("width");
  const g = el("g", {class: "node named" + (work.key === state.sel ? " sel" : ""), transform: "translate(" + pos.x + "," + pos.y + ")"}, over);
  el("rect", {x: left ? -labelStart(work) - w - 3 : labelStart(work) - 3, y: -9, width: w + 6, height: 18, rx: 3}, g);
  label(g, work, left ? -labelStart(work) : labelStart(work), left ? "end" : "start");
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

let builtWith = null;   // the works that the plot was last made for
function follow(){
  if ($("#timeline").hidden) return;   // without a width to draw in
  const works = DATA.papers.filter(function(p){ return onTimeline(p, state); }), keys = works.map(function(p){ return p.key; }).join();
  if (keys !== builtWith){
    builtWith = keys;
    keepFocus($("#tl"), function(){ build(works); });
  }
  document.querySelectorAll("#tl [data-k]").forEach(function(g){
    const p = P[g.dataset.k];
    g.classList.toggle("dim", faded(p, state));
    g.classList.toggle("hit", pointedOut(p, state));
    g.classList.toggle("sel", p.key === state.sel);
  });
  nameOne(null);
  drawLinks();
  markHeight($(".main"));
}
ON_FILTER.push(follow);
function redraw(){ builtWith = null; follow(); }
ON_RESIZE.push(redraw);
function curve(a, b){
  const A = POS[a], B = POS[b], mx = (A.x + B.x) / 2;
  return "M" + A.x + " " + A.y + "C" + mx + " " + A.y + " " + mx + " " + B.y + " " + B.x + " " + B.y;
}
function drawLinks(){
  const g = $("#links"); if (!g) return; g.innerHTML = "";
  const show = function(k){ return POS[k] && linked(P[k], state); };
  if (state.allLinks) DATA.edges.forEach(function(e){ if (show(e[0]) && show(e[1])) el("path", {d: curve(e[0], e[1]), fill: "none", stroke: "var(--muted)", "stroke-width": .6, opacity: .25}, g); });
  const s = state.sel; if (!s || !POS[s]) return;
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
    dot: '<circle r="6" fill="var(--surface)" stroke="var(--muted)" stroke-width="2"/><circle r="2.4" fill="var(--muted)"/>',
  };
  const items = Object.keys(RADIUS).reverse().map(function(grade){ return "<span>" + s('<circle r="' + RADIUS[grade] + '" fill="var(--muted)"/>') + " grade " + grade + "</span>"; });
  items.push("<span>" + s('<circle r="6" fill="var(--surface)" stroke="var(--muted)" stroke-width="1.2"/>') + " not read in depth</span>");
  if (SHAPE.facet) Object.keys(SHAPE.map).forEach(function(v){ items.push("<span>" + s(glyph[SHAPE.map[v]] || glyph.circle) + " " + esc(words(v)) + "</span>"); });
  items.push("<span>" + s('<circle r="6" fill="var(--muted)" stroke="var(--warn)" stroke-width="2"/>') + " counter-evidence</span>");
  const signs = Object.keys(BADGE.map).filter(function(v){ return BADGE.map[v]; });
  if (signs.length) items.push("<span>" + esc(BADGE.label) + ": " + signs.map(function(v){ return "<code>" + esc(BADGE.map[v]) + "</code> " + esc(words(v)); }).join(", ") + "</span>");
  if (RING.facet) items.push("<span>" + s('<circle r="4" fill="var(--muted)"/><circle r="8" fill="none" stroke="var(--accent)" stroke-width="1.4"/>') + " " + esc(RING.label) + (RING.solid.length ? ": " + esc(RING.solid.map(words).join(", ")) : "") + (RING.dashed.length ? " (dashed: " + esc(RING.dashed.map(words).join(", ")) + ")" : "") + "</span>");
  items.push('<span><svg width="30" height="10" aria-hidden="true"><path d="M0 5H30" stroke="var(--muted)" stroke-width="2"/></svg> builds on</span>');
  items.push('<span><svg width="30" height="10" aria-hidden="true"><path d="M0 5H30" stroke="var(--accent)" stroke-width="2"/></svg> built upon by</span>');
  $("#legend").innerHTML = items.join("");
})();

