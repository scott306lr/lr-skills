// ---------- detail ----------
// The work's authors with their research-group chips (groups.js), when authors.json was built.
function authorsRow(p){
  if (!p.people || !p.people.length) return "";
  const people = DATA.people || {}, gids = [];
  const names = p.people.map(function(a){
    const who = people[a] || {};
    if (who.group != null && gids.indexOf(who.group) < 0) gids.push(who.group);
    return esc(who.name || a) + (who.merge ? ' <span class="warn-mark" title="' + esc(who.merge) + '">⚠</span>' : "") +
      (who.split ? ' <span class="warn-mark" title="' + esc(who.split) + '">⇄</span>' : "");
  });
  const chips = gids.map(function(g){ const G = (DATA.groups || [])[g]; return G ? '<button class="gchip" data-g="' + g + '" style="--c:' + tcol(G.thread) + '">' + esc(G.label) + "</button>" : ""; });
  return "<dt>Authors</dt><dd>" + names.join(", ") + "</dd>" + (chips.length ? "<dt>Research group" + (chips.length > 1 ? "s" : "") + "</dt><dd>" + chips.join(" ") + "</dd>" : "");
}
function row(label, v){ return v ? "<dt>" + esc(label) + "</dt><dd>" + md(v) + "</dd>" : ""; }
function select(k, scroll){
  if (!P[k]) return;
  state.sel = k; store.set(NSKEY + "sel", k);
  const p = P[k], th = THREADS[p.thread] || {name: p.thread};
  const pills = [];
  if (SHAPE.facet && p.facets[SHAPE.facet]) pills.push('<span class="pill">' + esc(SHAPE.label || SHAPE.facet) + ": " + esc(p.facets[SHAPE.facet]) + "</span>");
  if (RING.facet && p.facets[RING.facet]) pills.push('<span class="pill' + (ringOf(p) ? " ring" : "") + '">' + esc(RING.facet) + ": " + esc(p.facets[RING.facet]) + "</span>");
  FILTERS.forEach(function(f){ if (p.facets[f.facet]) pills.push('<span class="pill">' + esc(f.label || f.facet) + ": " + esc(p.facets[f.facet]) + "</span>"); });
  if (p.counter) pills.push('<span class="pill warn">counter-evidence</span>');
  if (p.pass < 2 && !p.background) pills.push('<span class="pill warn">not deep-read</span>');
  const link = p.arxiv ? '<a href="https://arxiv.org/abs/' + esc(p.arxiv) + '" target="_blank" rel="noopener">arXiv ' + esc(p.arxiv) + "</a>" : (p.url ? '<a href="' + esc(p.url) + '" target="_blank" rel="noopener">source</a>' : "");
  const byT = function(a, b){ return tval(P[a]) - tval(P[b]); };
  const ins = (IN[k] || []).slice().sort(byT), outs = (OUT[k] || []).slice().sort(byT);
  const rows = (p.role ? row("Role in the field", p.role) : "") + authorsRow(p) +
    DATA.detail.map(function(f){ return row(f, p.fields[f]); }).join("");
  $("#detail").innerHTML =
    '<div class="eyebrow" style="--c:' + tcol(p.thread) + '"><span class="dot"></span>' + esc(th.name) + " · " + p.year + (p.approx ? " (month approx.)" : "") + "</div>" +
    "<h2>" + esc(p.title) + "</h2>" +
    '<div class="meta">' + esc(p.authors) + " · " + esc(p.venue || "preprint") + " · " + p.cites + " cites (S2)" + (link ? " · " + link : "") + "</div>" +
    '<div class="pills">' + pills.join("") + "</div>" +
    "<dl>" + rows +
    "<dt>Builds on (" + outs.length + ')</dt><dd class="reflist">' + (outs.map(refChip).join("") || '<span class="hint">no cited works on this map</span>') + "</dd>" +
    "<dt>Built upon by (" + ins.length + ')</dt><dd class="reflist">' + (ins.map(refChip).join("") || '<span class="hint">no citing works on this map yet</span>') + "</dd>" +
    "</dl>" +
    '<p class="hint">From notes/@' + esc(k) + ".md. Numbers are the authors' own, not reproduced.</p>";
  applyFilters();
  ON_SELECT.forEach(function(f){ f(k); });
  if (scroll){
    const sc = $("#scroller");
    sc.scrollTo({left: Math.max(0, POS[k].x - PINW - sc.clientWidth / 2), behavior: "smooth"});
    $(".board").scrollIntoView({behavior: "smooth", block: "nearest"});
  }
}
document.addEventListener("click", function(e){ const b = e.target.closest(".ref"); if (b) select(b.dataset.k, true); });

