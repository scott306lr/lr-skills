// Atlas modules share one scope: atlas.py joins them, in the order of its MODULES,
// into a single <script>. A module adds a tab with addTab(), reacts to the shared
// filters and to the selected work through ON_FILTER and to another width of the window
// through ON_RESIZE, and reads only DATA. What can be worked out without the page is in
// text.js, layout.js, filter.js and ties.js.
const P = Object.create(null); DATA.papers.forEach(function(p){ P[p.key] = p; });
const OUT = {}, IN = {};
DATA.edges.forEach(function(e){ (OUT[e[0]] = OUT[e[0]] || []).push(e[1]); (IN[e[1]] = IN[e[1]] || []).push(e[0]); });
const ORDER = DATA.threads.map(function(t){ return t.id; });
const THREADS = {}; DATA.threads.forEach(function(t, i){ THREADS[t.id] = Object.assign({color: t.id ? "var(--c" + (i % 10) + ")" : "var(--muted)"}, t); });
const labelled = function(style){ return Object.assign({}, style, {label: style.label || words(style.facet)}); };
const SHAPE = labelled(Object.assign({map: {}}, DATA.shape));
const RING = labelled(Object.assign({solid: [], dashed: []}, DATA.ring));
const CARDS = DATA.cards || {};
const FILTERS = (DATA.filters || []).map(labelled);
const BADGE = labelled(Object.assign({map: {}}, DATA.badge));
const badgeOf = function(p){ return BADGE.facet ? (BADGE.map[p.facets[BADGE.facet]] || "") : ""; };

const $ = function(s){ return document.querySelector(s); };
const tcol = function(t){ return (THREADS[t] || {color: "var(--muted)"}).color; };
const tval = function(p){ return p.year + ((p.month || 6) - 0.5) / 12; };
const shapeOf = function(p){ return SHAPE.facet ? (SHAPE.map[p.facets[SHAPE.facet]] || "circle") : "circle"; };
const ringOf = function(p){
  const v = RING.facet ? p.facets[RING.facet] : null;
  return RING.solid.indexOf(v) >= 0 ? "solid" : RING.dashed.indexOf(v) >= 0 ? "dashed" : null;
};
const swatch = function(p){ return '<span class="sw' + (p.read ? "" : " unread") + '"></span>'; };
const gradeOf = function(p){ return p.grade ? "grade " + p.grade : "not graded"; };
const byline = function(p){ return esc(p.authors[0] || "") + (p.authors.length > 1 ? " et al." : ""); };
function refChip(k){
  const p = P[k]; if (!p) return "";
  return '<button class="ref" data-k="' + esc(k) + '" style="--c:' + tcol(p.thread) + '">' + swatch(p) + esc(p.short) + ' <span class="meta">' + (p.year || "") + "</span></button>";
}

const md = function(s){ return rich(s, refChip); };

const store = {
  get: function(k){ try { return localStorage.getItem(k); } catch (e) { return null; } },
  set: function(k, v){ try { localStorage.setItem(k, v); } catch (e) {} },
};
const NSKEY = "atlas." + (DATA.id || "survey") + ".";
// What the user has chosen; filter.js says what each part of it that filters means.
const state = {threads: new Set(ORDER), cut: DATA.cut, facets: [], q: "", allLinks: false,
  sel: store.get(NSKEY + "sel") || DATA.initial || (DATA.papers[0] || {}).key, tab: store.get(NSKEY + "tab") || "", view: store.get(NSKEY + "view")};
if (!P[state.sel]) state.sel = DATA.initial || (DATA.papers[0] || {}).key;
state.highlight = null;   // Set of work keys a view asked the others to mark
const ON_FILTER = [], ON_RESIZE = [];
let drawnAt = window.innerWidth;
window.addEventListener("resize", function(){
  if (window.innerWidth === drawnAt) return;
  drawnAt = window.innerWidth; ON_RESIZE.forEach(function(f){ f(); });
});
// Lets the panel beside a drawing be as tall as that (base.css).
const markHeight = function(side){ side.style.setProperty("--board", side.querySelector(".board").offsetHeight + "px"); };

// ---------- tab registry ----------
// addTab(id, title, render[, mount]): render() returns the panel's HTML; mount(panel)
// runs after it is in the DOM (for views that draw into it).
const TABS = [];
function addTab(id, title, render, mount){ TABS.push({id: id, title: title, render: render, mount: mount}); }
function showTab(id){ state.tab = id; store.set(NSKEY + "tab", id); renderTab(); }
function renderTab(){
  if (!TABS.length){ $("#tabsec").hidden = true; return; }
  if (!TABS.some(function(t){ return t.id === state.tab; })) state.tab = TABS[0].id;
  $("#tabs").innerHTML = TABS.map(function(t){ return '<button class="tab" role="tab" id="tab-' + t.id + '" aria-selected="' + (state.tab === t.id) + '" data-t="' + t.id + '">' + esc(t.title) + "</button>"; }).join("");
  document.querySelectorAll(".tab").forEach(function(b){ b.onclick = function(){ showTab(b.dataset.t); }; });
  const tab = TABS.find(function(t){ return t.id === state.tab; });
  $("#tabpanel").innerHTML = '<div class="panel" role="tabpanel" aria-labelledby="tab-' + tab.id + '">' + tab.render() + "</div>";
  if (tab.mount) tab.mount($("#tabpanel .panel"));
}

// ---------- header ----------
$("#h1").textContent = DATA.title;
$("#eyebrow").textContent = DATA.eyebrow || "";
$("#lede").textContent = DATA.lede || "";
// What the filters leave, in numbers.
ON_FILTER.push(function(){
  const works = DATA.papers.filter(function(p){ return shown(p, state); }), m = works.filter(function(p){ return !p.background; }), all = DATA.papers.length;
  const undated = works.filter(function(p){ return !p.year; }).length;
  const bits = ["<span><b>" + works.length + "</b> " + (works.length < all ? "of " + all + " " : "") + "works</span>",
                "<span><b>" + works.filter(function(p){ return p.read; }).length + "</b> read in depth</span>",
                "<span><b>" + DATA.edges.filter(function(e){ return shown(P[e[0]], state) && shown(P[e[1]], state); }).length + "</b> citation links among them</span>"];
  if (undated) bits.push("<span><b>" + undated + "</b> without a year, only in the ranked list</span>");
  if (SHAPE.facet){
    const counts = (SHAPE.values || []).map(function(v){ return [m.filter(function(p){ return p.facets[SHAPE.facet] === v; }).length, v]; })
      .filter(function(c){ return c[0]; }).map(function(c){ return "<b>" + c[0] + "</b> " + esc(words(c[1])); });
    bits.push("<span>" + counts.join(" · ") + "</span>");
  }
  if (RING.facet) bits.push("<span><b>" + m.filter(function(p){ return ringOf(p); }).length + "</b> of " + m.length + " " + esc(RING.label) + "</span>");
  $("#stats").innerHTML = bits.join("");
});

function applyFilters(){ ON_FILTER.forEach(function(f){ f(); }); }

// ---------- controls ----------
// One of several: radio buttons that look like chips. options: {id, name}. Returns what
// makes them show another choice.
function choice(host, options, chosen, pick){
  host.setAttribute("role", "radiogroup");
  host.insertAdjacentHTML("beforeend", options.map(function(o){
    return '<label class="chip one"><input type="radio" name="' + host.id + '" value="' + esc(o.id) + '"' + (o.id === chosen ? " checked" : "") + "> " + esc(o.name) + ' <b class="count"></b></label>';
  }).join(""));
  host.querySelectorAll("input").forEach(function(input, i){ input.onchange = function(){ pick(options[i].id); }; });
  return function(id){ options.forEach(function(o, i){ host.querySelectorAll("input")[i].checked = o.id === id; }); };
}
// Draws anew what is in the box. The keyboard stays at the same work.
function keepFocus(box, draw){
  const at = box.contains(document.activeElement) && document.activeElement.closest("[data-k]"), key = at && at.dataset.k;
  draw();
  const now = at && box.querySelector('[data-k="' + CSS.escape(key) + '"]');
  if (now) (now.querySelector("button") || now).focus({preventScroll: true});
}
const CUTS = DATA.cuts.map(function(c){ return {id: c.from, name: c.name}; });
choice($("#cuts"), CUTS, state.cut, function(from){ state.cut = from; applyFilters(); });
// How many works each of them would show, with all the other filters as they are.
ON_FILTER.push(function(){
  $("#cuts").querySelectorAll(".count").forEach(function(count, i){
    const on = Object.assign({}, state, {cut: CUTS[i].id});
    count.textContent = DATA.papers.filter(function(p){ return shown(p, on); }).length;
  });
});
function facetFilter(facet){ const f = {facet: facet, chosen: new Set()}; state.facets.push(f); return f.chosen; }
// A facet filter: a checkbox menu of the values.
function multiSelect(host, label, facet, values){
  const chosen = facetFilter(facet);
  host.innerHTML = '<details class="msel"><summary aria-label="Filter by ' + esc(label) + '">All</summary><div class="mopts">' +
    values.map(function(v){ return '<label><input type="checkbox" value="' + esc(v) + '"> ' + esc(words(v)) + "</label>"; }).join("") +
    '<button type="button" class="mclear">All</button></div></details>';
  const sum = host.querySelector("summary"), boxes = host.querySelectorAll("input");
  function update(){
    const on = values.filter(function(v){ return chosen.has(v); });
    sum.textContent = on.length === 0 || on.length === values.length ? "All" : on.length <= 2 ? on.map(words).join(", ") : on.length + " of " + values.length;
    applyFilters();
  }
  boxes.forEach(function(b){ b.onchange = function(){ b.checked ? chosen.add(b.value) : chosen.delete(b.value); update(); }; });
  host.querySelector(".mclear").onclick = function(){ chosen.clear(); boxes.forEach(function(b){ b.checked = false; }); update(); };
}
document.addEventListener("click", function(e){
  document.querySelectorAll("details.msel[open]").forEach(function(d){ if (!d.contains(e.target)) d.open = false; });
});
ORDER.forEach(function(t){
  const b = document.createElement("button");
  b.className = "chip"; b.style.setProperty("--c", tcol(t)); b.setAttribute("aria-pressed", "true"); b.id = "chip-" + t;
  b.innerHTML = '<span class="sw"></span>' + esc(THREADS[t].name);
  b.onclick = function(){ state.threads.has(t) ? state.threads.delete(t) : state.threads.add(t); b.setAttribute("aria-pressed", state.threads.has(t)); applyFilters(); };
  $("#threadChips").appendChild(b);
});
if (SHAPE.facet){
  $("#shapeLbl").textContent = SHAPE.label;
  multiSelect($("#shapeSel"), SHAPE.label, SHAPE.facet, SHAPE.values || []);
} else $("#shapeGroup").hidden = true;
if (RING.facet){
  $("#ringLbl").textContent = RING.label;
  const chosen = facetFilter(RING.facet);
  $("#ringOnly").onchange = function(e){ RING.solid.concat(RING.dashed).forEach(function(v){ e.target.checked ? chosen.add(v) : chosen.delete(v); }); applyFilters(); };
} else $("#ringTog").hidden = true;
FILTERS.forEach(function(f, i){
  const wrap = document.createElement("span"); wrap.className = "group";
  wrap.innerHTML = '<span class="lbl">' + esc(f.label) + '</span><span id="filter-' + i + '"></span>';
  $("#filterGroups").appendChild(wrap);
  multiSelect(wrap.lastChild, f.label, f.facet, f.values);
});
$("#allLinks").onchange = function(e){ state.allLinks = e.target.checked; drawLinks(); };
$("#q").oninput = function(e){ state.q = e.target.value.trim().toLowerCase(); applyFilters(); };

