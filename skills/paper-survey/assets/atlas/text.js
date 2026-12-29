// The texts and cards of the page: what a person, a reader or S2 wrote, as HTML, all of it
// escaped. Like layout.js this knows neither DATA nor the page, so a test can run it.
const esc = function(s){ return String(s == null ? "" : s).replace(/[&<>"]/g, function(c){ return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]; }); };
// The name of a facet, a value or a field as a person would write it.
const words = function(name){ return String(name == null ? "" : name).replace(/_+/g, " ").trim(); };
// How many of the works have each value of a facet ({facet, label, values}), as HTML. The
// label stands before the numbers, since people write it as a name or as a question.
const tally = function(f, works){
  const counts = f.values.map(function(v){ return [works.filter(function(p){ return p.facets[f.facet] === v; }).length, v]; }).filter(function(c){ return c[0]; });
  return counts.length ? esc(f.label) + ": " + counts.map(function(c){ return "<b>" + c[0] + "</b> " + esc(words(c[1])); }).join(" · ") : "";
};
const link = function(url, text){ return '<a href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(text) + "</a>"; };

// `code` | **bold** | [@key; @key] | @key | [text](address) | address
const MARK = /`([^`]+)`|\*\*(.+?)\*\*|\[(@[\p{L}\p{N}_-]+(?:[;,\s]+@[\p{L}\p{N}_-]+)*)\]|(^|[^\p{L}\p{N}_.])@([\p{L}\p{N}_-]+)|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s)<>",;]+[^\s)<>",;.])/gu;
// `chip(key)` is the HTML of a link to a work, "" when the key is of none. The mention
// of such a key stays as it was written.
function rich(text, chip){
  const s = String(text == null ? "" : text);
  let out = "", at = 0;
  for (const m of s.matchAll(MARK)){
    out += esc(s.slice(at, m.index)); at = m.index + m[0].length;
    if (m[1]) out += (m[1][0] === "@" && chip(m[1].slice(1))) || "<code>" + esc(m[1]) + "</code>";
    else if (m[2]) out += "<strong>" + rich(m[2], chip) + "</strong>";
    else if (m[3]) out += m[3].split(/[;,\s]+/).some(function(k){ return chip(k.slice(1)); })
      ? m[3].split(/[;,\s]+/).map(function(k){ return chip(k.slice(1)) || esc(k); }).join(" ") : esc(m[0]);
    else if (m[5]) out += esc(m[4]) + (chip(m[5]) || "@" + esc(m[5]));
    else if (m[7]) out += link(m[7], m[6]);
    else out += link(m[8], m[8]);
  }
  return out + esc(s.slice(at));
}
// A card. A work that its text names is linked there; its other refs follow the text.
function card(c, kicker, colour, chip){
  const title = rich(c.title, chip), body = rich(c.body, chip);
  const refs = (c.refs || []).map(chip).filter(function(link){ return link && (title + body).indexOf(link) < 0; });
  return '<div class="card" style="--c:' + colour + '">' + (kicker ? '<div class="kicker">' + esc(kicker) + "</div>" : "") +
    (title ? "<h3>" + title + "</h3>" : "") + (body ? "<p>" + body + "</p>" : "") +
    (refs.length ? '<div class="reflist">' + refs.join("") + "</div>" : "") + "</div>";
}
// The tabs of DATA.cards: {id, title, html} for each section there is. threads: {id,
// name}, in their order. `colour(id)` is the CSS colour of a thread.
function cardTabs(cards, threads, colour, chip){
  const nameOf = {}, tabs = [];
  threads.forEach(function(t){ nameOf[t.id] = t.name; });
  const add = function(id, title, html){ tabs.push({id: id, title: title, html: html}); };
  const section = function(id, title, list, counted){
    if (list) add(id, title, list.map(function(c, i){
      const number = counted ? counted + " " + (i + 1) + " of " + list.length : "";
      return card(c, [number, nameOf[c.thread]].filter(Boolean).join(" · "), c.thread ? colour(c.thread) : "var(--muted)", chip);
    }).join(""));
  };
  const steps = cards.progression;
  if (steps) add("prog", cards.progressionTitle || "How the state of the art moved",
    threads.filter(function(t){ return steps[t.id]; }).map(function(t){
      return '<div class="card" style="--c:' + colour(t.id) + '"><div class="kicker">' + esc(t.name) + '</div><ol class="steps">' +
        steps[t.id].map(function(s){ return "<li><span>" + chip(s[0]) + " " + rich(s[1], chip) + "</span></li>"; }).join("") + "</ol></div>";
    }).join(""));
  section("ins", "Insights", cards.insights);
  section("open", "Open questions", cards.open, "Open question");
  section("poss", "Possibilities", cards.possibilities, "Untested · possibility");
  section("meth", cards.methodsTitle || "Methods & benchmarks", cards.methods);
  if (cards.table) add("table", cards.table.title || "Table", cardTable(cards.table, chip));
  return tabs;
}
function cardTable(table, chip){
  const rows = table.rows || [], names = table.columns || [];
  // A row may have more cells than there are column names, and any row may have fewer.
  const n = Math.max.apply(null, rows.map(function(r){ return (r.cells || []).length; }).concat(names.length));
  const columns = Array.from({length: n}, function(_, i){ return i; });
  const cited = rows.some(function(r){ return (r.refs || []).length; });
  return '<div class="tablewrap card scrolls"><table class="grid"><thead><tr>' +
    columns.map(function(i){ return "<th>" + rich(names[i], chip) + "</th>"; }).join("") + (cited ? "<th>Read</th>" : "") + "</tr></thead><tbody>" +
    rows.map(function(r){
      return "<tr>" + columns.map(function(i){ const cell = rich((r.cells || [])[i], chip); return "<td>" + (i === 0 ? "<strong>" + cell + "</strong>" : cell) + "</td>"; }).join("") +
        (cited ? '<td><div class="reflist">' + (r.refs || []).map(chip).join("") + "</div></td>" : "") + "</tr>";
    }).join("") + "</tbody></table></div>";
}
