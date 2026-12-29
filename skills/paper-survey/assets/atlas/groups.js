// ---------- research groups ----------
// Co-author communities (authors.py). Two modes share one force layout: groups (pie of
// thread mix, ring = their papers that were found and are not on the map) and people (the
// authors who recur). Edges are works co-authored across groups and citations between
// their works. ties.js says what of each there is.
const GROUPS = DATA.groups || [], PEOPLE = DATA.people || {};
// The panel beside the drawing tells of all the works on the map. The drawing and the table
// count those in the cut.
const ALL = groupTies(DATA.papers, DATA.edges, GROUPS, PEOPLE);
let SEEN = ALL, gcut = null;   // the cut that the tab was last made for
function countWorks(){
  gcut = state.cut;
  SEEN = groupTies(DATA.papers.filter(function(p){ return inCut(p, state); }), DATA.edges, GROUPS, PEOPLE);
}
// "1 of 4", or "4" when all are in the cut.
const ofAll = function(has, all){ const n = has.works.length; return n + (n < all.works.length ? " of " + all.works.length : ""); };
const gstate = {mode: store.get(NSKEY + "gmode") || "groups", coauth: true, cites: false, min: 1, sel: null, drawn: {}};

const someFit = function(has){ return has.works.some(function(k){ return fits(P[k], state); }); };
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

const NAME_ALL = 12;   // of so few nodes each has a label, else only the larger ones
const ringWidth = function(n){ return n.ring ? Math.min(4, 0.6 + 0.5 * Math.log2(1 + n.ring)) : 0; };
const ringRadius = function(n){ return n.ring ? n.r + 2.5 + Math.min(6, 1.4 * Math.log2(1 + n.ring)) : n.r; };
function gnodes(){
  if (gstate.mode === "people"){
    const ids = Object.keys(PEOPLE).filter(function(a){ return SEEN.people[a].recurs; });
    return ids.map(function(a){
      const has = SEEN.people[a], n = has.works.length;
      return {id: "p:" + a, person: a, thread: has.thread, r: 4 + 3.2 * Math.sqrt(n), mix: has.threads,
              label: ids.length <= NAME_ALL || n >= 2 ? surname(PEOPLE[a].name) : ""};
    });
  }
  const large = GROUPS.filter(function(g){ return SEEN.groups[g.id].works.length >= gstate.min; });
  return large.map(function(g){
    const has = SEEN.groups[g.id], n = has.works.length, named = large.length <= NAME_ALL || n >= 2 || g.other.count >= 12;
    return {id: "g:" + g.id, group: g, thread: has.thread, r: 5 + 4.2 * Math.sqrt(n), mix: has.threads,
            ring: g.other.count, label: named ? surname((PEOPLE[g.members[0]] || {}).name || g.label) : ""};
  });
}
function glinks(){
  if (gstate.mode === "people") return SEEN.together.map(function(t){ return {a: "p:" + t.a, b: "p:" + t.b, w: t.w, kind: "co"}; });
  const links = function(ties, kind, weight){ return ties.map(function(t){ return {a: "g:" + t.a, b: "g:" + t.b, w: weight(t), kind: kind}; }); };
  return links(gstate.coauth ? SEEN.coauthored : [], "co", function(t){ return t.by.length; })
    .concat(links(SEEN.cited, "ci", function(t){ return t.there + t.back; }));
}

function drawGroups(){
  const svg = document.getElementById("gsvg"); if (!svg) return;
  const room = svg.parentNode.clientWidth, key = [gstate.mode, gstate.min, gstate.coauth, room, gcut].join();
  const links = glinks();
  if (gstate.drawn.key !== key){
    const nodes = gnodes();
    nodes.forEach(function(n){ n.reach = ringRadius(n) + ringWidth(n) / 2; });
    // Springs follow co-authorship only, so citations do not pull unrelated labs together.
    const net = network(nodes, links.filter(function(l){ return l.kind === "co"; }), DATA.threads, room);
    gstate.drawn = Object.assign({key: key, nodes: nodes}, net);
  }
  const net = gstate.drawn, nodes = net.nodes, idx = {};
  nodes.forEach(function(n){ idx[n.id] = n; });
  svg.innerHTML = "";
  svg.setAttribute("viewBox", "0 0 " + net.width + " " + net.height); svg.setAttribute("width", net.width); svg.setAttribute("height", net.height);
  const gT = el("g", {}, svg), gL = el("g", {}, svg), gN = el("g", {}, svg);
  net.titles.forEach(function(t){
    el("text", {x: t.x, y: t.y, "text-anchor": "middle", class: "gcluster", fill: tcol(t.id)}, gT).textContent = t.name;
  });
  links.forEach(function(l){
    const a = idx[l.a], b = idx[l.b]; if (!a || !b) return;
    el("line", {x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "glink " + l.kind, "data-a": l.a, "data-b": l.b,
      "stroke-width": l.kind === "ci" ? 0.6 + 0.5 * Math.min(l.w, 5) : gstate.mode === "people" ? 0.5 + 2.5 * Math.min(l.w, 1) : 1 + 1.2 * Math.min(l.w, 4)}, gL);
  });
  nodes.forEach(function(n){
    const g = el("g", {class: "gnode", tabindex: 0, role: "button", "data-id": n.id}, gN);
    if (n.ring) el("circle", {cx: n.x, cy: n.y, r: ringRadius(n), fill: "none", stroke: "var(--muted)", "stroke-width": ringWidth(n), opacity: .45}, g);
    pie(g, n.x, n.y, n.r, n.mix);
    if (n.lab) el("text", {x: n.lab.x, y: n.lab.y, "text-anchor": n.lab.anchor, class: "glabel"}, g).textContent = n.label;
    let tip;
    if (n.group){
      const gg = n.group;
      tip = gg.label + "\n" + ofAll(SEEN.groups[gg.id], ALL.groups[gg.id]) + " mapped work(s), " + gg.other.count + " found but not on the map\n" +
        gg.members.length + " core member(s): " + gg.members.slice(0, 5).map(function(a){ return (PEOPLE[a] || {}).name; }).join(", ") + (gg.members.length > 5 ? "…" : "");
    } else {
      const p = PEOPLE[n.person];
      tip = p.name + (p.affiliations && p.affiliations.length ? " · " + p.affiliations[0] : "") + "\n" + ofAll(SEEN.people[n.person], ALL.people[n.person]) + " mapped work(s), " + p.papers + " found" +
        (p.merge ? "\n⚠ " + p.merge : "") + (p.split ? "\n⇄ " + p.split : "");
    }
    el("title", {}, g).textContent = tip;
    const pick = function(){ gselect(n.group ? n.group.id : n.person); };
    g.addEventListener("click", pick);
    g.addEventListener("keydown", function(e){ if (e.key === "Enter" || e.key === " "){ e.preventDefault(); pick(); } });
  });
  gfilter();
  markHeight($(".gmain"));
}

function gfilter(){
  const svg = document.getElementById("gsvg"); if (!svg) return;
  const selWork = state.sel, selGroups = ALL.authorsIn[selWork] || [];
  svg.querySelectorAll(".gnode").forEach(function(g){
    const id = g.dataset.id;
    let vis, hit, inSel, isSel;
    if (id[0] === "g"){
      const gg = GROUPS[+id.slice(2)];
      vis = someFit(SEEN.groups[gg.id]); hit = gmatch(gg); inSel = selGroups.indexOf(gg.id) >= 0; isSel = gstate.sel === gg.id;
    } else {
      const a = id.slice(2), p = PEOPLE[a];
      vis = someFit(SEEN.people[a]);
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
    tr.hidden = !someFit(SEEN.groups[gg.id]) || (!!state.q && !gmatch(gg));
    tr.classList.toggle("sel", gstate.sel === gg.id);
  });
}
ON_FILTER.push(function(){
  if (!document.getElementById("gsvg")) return;
  if (gcut !== state.cut) renderTab(); else gfilter();
});

function mixBar(mix){
  const tot = Object.keys(mix).reduce(function(s, k){ return s + mix[k]; }, 0) || 1;
  return '<div class="mix" role="img" aria-label="thread mix">' + ORDER.filter(function(t){ return mix[t]; }).map(function(t){
    return '<span style="--c:' + tcol(t) + ';flex:' + mix[t] + '" title="' + esc(THREADS[t].name) + ": " + mix[t] + '"></span>';
  }).join("") + "</div>";
}
function gchip(gid){
  const g = GROUPS[gid]; if (!g) return "";
  return '<button class="gchip" data-g="' + gid + '" style="--c:' + tcol(ALL.groups[gid].thread) + '">' + esc(g.label) + "</button>";
}
function personLine(a){
  const p = PEOPLE[a] || {name: a};
  const bits = [p.works ? p.works.length + " mapped" : "", p.papers ? p.papers + " found" : "", p.hIndex != null ? "h " + p.hIndex : ""].filter(Boolean).join(" · ");
  return "<li>" + (p.url ? '<a href="' + esc(p.url) + '" target="_blank" rel="noopener">' + esc(p.name) + "</a>" : esc(p.name)) + personMarks(a) +
    ' <span class="meta">' + esc(bits) + (p.affiliations && p.affiliations.length ? " · " + esc(p.affiliations[0]) : "") + "</span></li>";
}

function ginfoHTML(){
  if (gstate.sel == null){
    const top = GROUPS.slice(0, 6);
    const flagged = Object.keys(PEOPLE).filter(function(a){ return PEOPLE[a].merge || (PEOPLE[a].split && PEOPLE[a].core); }).length;
    return '<div class="eyebrow">Research groups</div><h3>' + GROUPS.length + " groups behind " + DATA.papers.length + " works</h3>" +
      '<p class="hint">A group is a co-author community: authors of mapped works who share papers that the search found. Size = its works at the importance chosen above; the ring = papers of the group that the search found and that are not on the map; colours = threads. Groups sit in their main thread\'s cluster. Solid links = works co-authored across groups; dashed = citations between their works, shown for the selected group (or all, by the checkbox).</p>' +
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
      "<dt>Found by the search</dt><dd>" + p.papers + " paper(s)</dd></dl>";
  }
  const g = GROUPS[gstate.sel];
  const years = g.works.map(function(k){ return P[k] ? P[k].year : null; }).filter(Boolean);
  // The groups that this one cites most, or that cite it: `out` and `back` name the count in
  // a tie that has this group first, and in one that has it second.
  const tieList = function(out, back){
    return ALL.cited.filter(function(t){ return t.a === g.id || t.b === g.id; })
      .map(function(t){ return t.a === g.id ? [t.b, t[out]] : [t.a, t[back]]; }).filter(function(x){ return x[1]; })
      .sort(function(x, y){ return y[1] - x[1] || x[0] - y[0]; }).slice(0, 4)
      .map(function(x){ return gchip(x[0]) + ' <span class="meta">×' + x[1] + "</span>"; }).join(" ") || '<span class="hint">none on this map</span>';
  };
  const co = ALL.coauthored.filter(function(t){ return t.a === g.id || t.b === g.id; })
    .map(function(t){ return [t.a === g.id ? t.b : t.a, t.by]; });
  const facet = SHAPE.facet ? (function(){ const c = {}; g.works.forEach(function(k){ const v = P[k] && P[k].facets[SHAPE.facet]; if (v) c[v] = (c[v] || 0) + 1; }); return Object.keys(c).map(function(v){ return esc(words(v)) + " " + c[v]; }).join(" · "); })() : "";
  const cites = g.works.reduce(function(s, k){ return s + (P[k] ? P[k].cites : 0); }, 0);
  const other = g.other || {count: 0, grades: {}, top: []};
  const byYear = g.works.slice().sort(function(a, b){ return tval(P[a]) - tval(P[b]); });
  return '<div class="eyebrow" style="--c:' + tcol(ALL.groups[g.id].thread) + '"><span class="dot"></span>' + esc((THREADS[ALL.groups[g.id].thread] || {}).name || "") + " · group " + (g.id + 1) + " of " + GROUPS.length + "</div>" +
    "<h3>" + esc(g.label) + "</h3>" +
    '<div class="meta">' + esc(g.affiliations.join("; ") || "affiliations not in S2") + "</div>" + mixBar(ALL.groups[g.id].threads) +
    '<div class="gstats"><span><b>' + g.works.length + "</b> mapped</span><span><b>" + other.count + "</b> not on the map</span><span><b>" + g.members.length + "</b> core people</span><span><b>" + cites + "</b> S2 cites</span>" +
    (years.length ? "<span><b>" + Math.min.apply(null, years) + (Math.max.apply(null, years) !== Math.min.apply(null, years) ? "–" + Math.max.apply(null, years) : "") + "</b> active</span>" : "") + "</div>" +
    '<button class="chip" id="gmark">' + (state.highlight && state.highlightOf === g.id ? "Clear timeline marks" : "Mark these works on the timeline") + "</button>" +
    "<dl><dt>Mapped works</dt><dd class=\"reflist\">" + byYear.map(refChip).join("") + "</dd>" +
    (facet ? "<dt>" + esc(SHAPE.label) + "</dt><dd>" + facet + "</dd>" : "") +
    "<dt>People (" + g.members.length + " core" + (g.extended.length ? ", +" + g.extended.length + " one-paper co-authors" : "") + ')</dt><dd><ul class="people">' + g.members.slice(0, 14).map(personLine).join("") + "</ul>" +
    (g.members.length > 14 ? '<span class="hint">+' + (g.members.length - 14) + " more</span>" : "") + "</dd>" +
    "<dt>Co-authored with</dt><dd>" + (co.length ? co.map(function(c){ return gchip(c[0]) + " " + c[1].map(refChip).join(""); }).join("<br>") : '<span class="hint">no cross-group works on this map</span>') + "</dd>" +
    "<dt>Cites</dt><dd>" + tieList("there", "back") + "</dd><dt>Cited by</dt><dd>" + tieList("back", "there") + "</dd>" +
    "<dt>Found but not on the map (" + other.count + ")</dt><dd>" + Object.keys(other.grades).map(function(k){ return esc(k) + ": " + other.grades[k]; }).join(" · ") +
    (other.top.length ? '<ul class="people">' + other.top.map(function(t){ return "<li>" + esc(t.title) + ' <span class="meta">' + (t.year || "") + " · " + (t.cites || 0) + "c · " + (t.grade ? "grade " + t.grade : "not graded") + "</span></li>"; }).join("") + "</ul>" : "") + "</dd></dl>";
}
function renderGinfo(){
  const box = document.getElementById("ginfo"); if (!box) return;
  box.innerHTML = ginfoHTML(); box.scrollTop = 0;
  const mark = document.getElementById("gmark");
  if (mark) mark.onclick = function(){
    const g = GROUPS[gstate.sel];
    if (state.highlight && state.highlightOf === g.id){ state.highlight = null; state.highlightOf = null; }
    else { state.highlight = new Set(g.works); state.highlightOf = g.id; showView("timeline"); $(".board").scrollIntoView({behavior: "smooth", block: "start"}); }
    applyFilters(); renderGinfo();
  };
}
function gselect(id){
  gstate.sel = (gstate.sel === id) ? null : id;
  renderGinfo(); gfilter();
}

function gtableHTML(){
  const placed = GROUPS.some(function(g){ return g.affiliations.length; });  // S2 may not have said
  return '<table class="grid" id="gtable"><thead><tr><th>#</th><th>Group</th>' + (placed ? "<th>Affiliation</th>" : "") + '<th>Mapped</th><th>Not on the map</th><th>Threads</th><th>Years</th><th>Core people</th></tr></thead><tbody>' +
    GROUPS.map(function(g){
      const has = SEEN.groups[g.id], ys = has.works.map(function(k){ return P[k].year; }).filter(Boolean);
      const flags = g.members.some(function(a){ return PEOPLE[a] && (PEOPLE[a].merge || PEOPLE[a].split); });
      return '<tr data-g="' + g.id + '" tabindex="0"><td class="meta">' + (g.id + 1) + "</td><td><strong>" + esc((PEOPLE[g.members[0]] || {}).name || g.label) + "</strong>" + (flags ? ' <span class="warn-mark" title="a member has an identity flag">⚠</span>' : "") + "</td>" + (placed ? "<td>" + esc(g.affiliations[0] || "") + "</td>" : "") +
        "<td>" + ofAll(has, ALL.groups[g.id]) + "</td><td>" + g.other.count + "</td><td>" + mixBar(has.threads) + "</td><td class=\"meta\">" + (ys.length ? Math.min.apply(null, ys) + (Math.max.apply(null, ys) > Math.min.apply(null, ys) ? "–" + Math.max.apply(null, ys) : "") : "") +
        "</td><td>" + g.members.slice(0, 4).map(function(a){ return esc((PEOPLE[a] || {}).name || a); }).join(", ") + (g.members.length > 4 ? " +" + (g.members.length - 4) : "") + "</td></tr>";
    }).join("") + "</tbody></table>";
}

if (GROUPS.length) addTab("groups", "Research groups", function(){
  countWorks();
  const legend = ORDER.map(function(t){ return '<span><span class="sw" style="--c:' + tcol(t) + '"></span>' + esc(THREADS[t].name) + "</span>"; }).join("") +
    '<span><svg width="26" height="14" aria-hidden="true"><circle cx="13" cy="7" r="4" fill="var(--muted)"/><circle cx="13" cy="7" r="6.5" fill="none" stroke="var(--muted)" stroke-width="1.5" opacity=".6"/></svg> ring = found but not on the map</span>' +
    '<span><svg width="30" height="10" aria-hidden="true"><path d="M0 5H30" class="glink co" stroke-width="2.4"/></svg> co-authored works</span>' +
    '<span><svg width="30" height="10" aria-hidden="true"><path d="M0 5H30" class="glink ci" stroke-width="1.2"/></svg> citations</span>';
  return '<div class="gview">' +
    '<div class="controls"><div class="group"><span class="lbl">Show</span>' +
      '<button class="chip" data-mode="groups" aria-pressed="' + (gstate.mode === "groups") + '">Groups</button>' +
      '<button class="chip" data-mode="people" aria-pressed="' + (gstate.mode === "people") + '">People</button></div>' +
      '<label class="tog"><input type="checkbox" id="gco"' + (gstate.coauth ? " checked" : "") + "> co-authorship</label>" +
      '<label class="tog"><input type="checkbox" id="gci"' + (gstate.cites ? " checked" : "") + "> all citation links</label>" +
      '<span class="group"><span class="lbl">Min. works shown</span><select id="gmin">' + [1, 2, 3].map(function(n){ return '<option value="' + n + '"' + (gstate.min === n ? " selected" : "") + ">" + n + "</option>"; }).join("") + "</select></span>" +
      '<span class="hint">The filters above apply here too.</span></div>' +
    '<div class="gmain"><div class="board"><div class="scroller scrolls"><svg id="gsvg" role="img" aria-label="Network of research groups"></svg></div><div class="legend">' + legend + "</div></div>" +
    '<aside class="detail" id="ginfo" aria-live="polite"></aside>' +
    '<div class="tablewrap card scrolls">' + gtableHTML() + "</div></div></div>";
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
ON_RESIZE.push(drawGroups);
document.addEventListener("click", function(e){
  const b = e.target.closest(".gchip"); if (!b) return;
  const remount = state.tab !== "groups" || gstate.mode !== "groups";
  gstate.mode = "groups"; gstate.sel = +b.dataset.g;
  if (remount) showTab("groups"); else { renderGinfo(); gfilter(); }
  $("#tabsec").scrollIntoView({behavior: "smooth", block: "start"});
});

