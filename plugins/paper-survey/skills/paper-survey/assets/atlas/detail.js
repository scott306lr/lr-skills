// ---------- detail ----------
// The work's authors with their research-group chips (groups.js).
function authorsRow(p){
  if (!p.people.length) return p.authors.length ? "<dt>Authors</dt><dd>" + esc(p.authors.join(", ")) + "</dd>" : "";
  const gids = [];
  const names = p.people.map(function(a){
    const who = PEOPLE[a] || {};
    if (who.group != null && gids.indexOf(who.group) < 0) gids.push(who.group);
    return esc(who.name || a) + personMarks(a);
  });
  const chips = gids.map(gchip);
  return "<dt>Authors</dt><dd>" + names.join(", ") + "</dd>" + (chips.length ? "<dt>Research group" + (chips.length > 1 ? "s" : "") + "</dt><dd>" + chips.join(" ") + "</dd>" : "");
}
// A long list of works stands closed, or on a phone it is most of the page.
const SHORT = 12;
function workList(title, keys, none){
  return "<details" + (keys.length > SHORT ? "" : " open") + "><summary>" + title + " (" + keys.length + ')</summary><div class="reflist">' +
    (keys.map(refChip).join("") || '<span class="hint">' + none + "</span>") + "</div></details>";
}
function row(label, v){ return v ? "<dt>" + esc(label) + "</dt><dd>" + md(v) + "</dd>" : ""; }
function select(k, scroll){
  if (!P[k]) return;
  state.sel = k; store.set(NSKEY + "sel", k);
  const p = P[k], th = THREADS[p.thread] || {name: p.thread};
  const best = DATA.orders[0].id;
  const pills = ['<span class="pill">' + gradeOf(p) + '</span>', '<span class="pill">no. ' + p.rank[best] + " of " + DATA.papers.length + " by importance</span>"];
  FILTERS.forEach(function(f){
    const ring = f.facet === RING.facet && ringOf(p);
    if (p.facets[f.facet]) pills.push('<span class="pill' + (ring ? " ring" : "") + '">' + esc(f.label) + ": " + esc(words(p.facets[f.facet])) + "</span>");
  });
  if (p.counter) pills.push('<span class="pill warn">counter-evidence</span>');
  if (!p.read) pills.push('<span class="pill">not read in depth</span>');
  const source = p.arxiv ? link("https://arxiv.org/abs/" + p.arxiv, "arXiv " + p.arxiv) : p.url ? link(p.url, "source") : "";
  const byT = function(a, b){ return P[a].t - P[b].t; };
  const ins = (IN[k] || []).slice().sort(byT), outs = (OUT[k] || []).slice().sort(byT);
  const rows = (p.role ? row("Role in the field", p.role) : "") + authorsRow(p) +
    DATA.detail.map(function(f){ return row(words(f), p.fields[f]); }).join("");
  // The abstract stands in for a note, and is there to open beside one.
  const text = p.abstract || p.tldr;
  const about = text ? "<details" + (Object.keys(p.fields).length ? "" : " open") + "><summary>" + (p.abstract ? "Abstract" : "Summary by Semantic Scholar") + "</summary><p>" + esc(text) + "</p></details>" : "";
  $("#detail").innerHTML =
    '<div class="eyebrow" style="--c:' + tcol(p.thread) + '"><span class="dot"></span>' + esc(th.name) + " · " + (p.date || "no date") + "</div>" +
    "<h2>" + esc(p.title) + "</h2>" +
    '<div class="meta">' + byline(p) + " · " + esc(p.venue || "preprint") + " · " + p.cites + " cites (S2)" + (source ? " · " + source : "") + "</div>" +
    '<div class="pills">' + pills.join("") + "</div>" +
    (rows ? "<dl>" + rows + "</dl>" : "") + about +
    workList("Builds on", outs, "no cited works on this map") + workList("Built upon by", ins, "no citing works on this map yet") +
    '<p class="hint">' + (p.noted ? "From notes/@" + esc(k) + ".md. Numbers are the authors' own, not reproduced." : "It has no note. What is here comes from Semantic Scholar.") + "</p>";
  $("#detail").scrollTop = 0;
  applyFilters();
  if (scroll) VIEWS.find(function(v){ return v.id === state.view; }).reveal(k);
}
document.addEventListener("click", function(e){ const b = e.target.closest(".ref"); if (b) select(b.dataset.k, true); });

