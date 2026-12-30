// The texts and cards of the page: what a person, a reader or S2 wrote, as HTML, all of it
// escaped. Like layout.js this knows neither DATA nor the page, so a test can run it.
const esc = function(s){ return String(s == null ? "" : s).replace(/[&<>"]/g, function(c){ return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]; }); };
// The years of several dates, each 2024-05-03 or as much of it as is known.
const yearsOf = function(dates){
  const years = dates.filter(Boolean).map(function(d){ return d.slice(0, 4); }).sort(), first = years[0], last = years[years.length - 1];
  return first === last ? first || "" : first + "–" + last;
};
// The name of a facet, a value or a field as a person would write it.
const words = function(name){ return String(name == null ? "" : name).replace(/_+/g, " ").trim(); };
// How many of the works have each value of a facet ({facet, label, values}), as HTML. The
// label stands before the numbers, since people write it as a name or as a question.
const tally = function(f, works){
  const counts = f.values.map(function(v){ return [works.filter(function(p){ return p.facets[f.facet] === v; }).length, v]; }).filter(function(c){ return c[0]; });
  return counts.length ? esc(f.label) + ": " + counts.map(function(c){ return "<b>" + c[0] + "</b> " + esc(words(c[1])); }).join(" · ") : "";
};
// The text of a link may use `code` and **bold**.
const link = function(url, text){
  const label = esc(text).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  return '<a href="' + esc(url) + '" target="_blank" rel="noopener">' + label + "</a>";
};

// `code` | **bold** | [@key; @key] | @key | [text](address) | address | *italic*
const MARK = /`([^`]+)`|\*\*(.+?)\*\*|\[(@[\p{L}\p{N}_-]+(?:[;,\s]+@[\p{L}\p{N}_-]+)*)\]|(^|[^\p{L}\p{N}_.])@([\p{L}\p{N}_-]+)|\[((?:[^\[\]]|\[[^\[\]]*\])+)\]\((https?:\/\/(?:[^\s()]|\([^\s()]*\))+)\)|(https?:\/\/[^\s)<>",;]+[^\s)<>",;.])|(?<![\p{L}\p{N}*])\*([^\s*](?:[^*]*[^\s*])?)\*(?![\p{L}\p{N}*])/gu;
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
    else if (m[8]) out += link(m[8], m[8]);
    else out += "<em>" + rich(m[9], chip) + "</em>";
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
// The tabs of DATA.cards: {id, title, html} for each section there is. `tables` has the
// Markdown of the tables that stand above the cards of a section, by its name. threads:
// {id, name}, in their order. `colour(id)` is the CSS colour of a thread.
function cardTabs(cards, tables, threads, colour, chip){
  const nameOf = {}, tabs = [];
  threads.forEach(function(t){ nameOf[t.id] = t.name; });
  const add = function(id, title, html){ tabs.push({id: id, title: title, html: html}); };
  const section = function(id, title, name, counted){
    const list = cards[name] || [], table = markdown(tables[name] || [], chip);
    if (table || list.length) add(id, title, table + list.map(function(c, i){
      const number = counted ? counted + " " + (i + 1) + " of " + list.length : "";
      return card(c, [number, nameOf[c.thread]].filter(Boolean).join(" · "), c.thread ? colour(c.thread) : "var(--muted)", chip);
    }).join(""));
  };
  section("sota", "State of the art", "sota", tables.sota ? "" : "Setting");
  section("dir", "New directions", "directions", "New direction");
  const steps = cards.progression;
  if (steps) add("prog", cards.progressionTitle || "How the state of the art moved",
    threads.filter(function(t){ return steps[t.id]; }).map(function(t){
      return '<div class="card" style="--c:' + colour(t.id) + '"><div class="kicker">' + esc(t.name) + '</div><ol class="steps">' +
        steps[t.id].map(function(s){ return "<li><span>" + chip(s[0]) + " " + rich(s[1], chip) + "</span></li>"; }).join("") + "</ol></div>";
    }).join(""));
  section("ins", "Insights", "insights");
  section("open", "Open questions", "open", "Open question");
  section("poss", "Possibilities", "possibilities", "Untested · possibility");
  section("meth", cards.methodsTitle || "Methods & benchmarks", "methods");
  if (cards.table) add("table", cards.table.title || "Table", cardTable(cards.table, chip));
  return tabs;
}
function cardTable(table, chip){
  const rows = table.rows || [], names = table.columns || [];
  // A row may have more cells than there are column names, and any row may have fewer.
  const n = Math.max.apply(null, rows.map(function(r){ return (r.cells || []).length; }).concat(names.length));
  const columns = Array.from({length: n}, function(_, i){ return i; });
  const cited = rows.some(function(r){ return (r.refs || []).length; });
  return '<div class="tablewrap card scrolls"><table class="grid" style="--columns:' + (n + cited) + '"><thead><tr>' +
    columns.map(function(i){ return "<th>" + rich(names[i], chip) + "</th>"; }).join("") + (cited ? "<th>Read</th>" : "") + "</tr></thead><tbody>" +
    rows.map(function(r){
      return "<tr>" + columns.map(function(i){ const cell = rich((r.cells || [])[i], chip); return "<td>" + (i === 0 ? "<strong>" + cell + "</strong>" : cell) + "</td>"; }).join("") +
        (cited ? '<td><div class="reflist">' + (r.refs || []).map(chip).join("") + "</div></td>" : "") + "</tr>";
    }).join("") + "</tbody></table></div>";
}
// A text in Markdown as HTML, from its lines: headings, paragraphs, lists, tables, and code
// between ``` fences. What else it has stays as it was written.
const HEADING = /^(#+)\s+(.*)$/, ITEM = /^(\s*)([-*+]|\d{1,2}[.)])\s+(?=\S)/, FENCE = /^\s*```/, ROW = /^\s*\|/, RULE = /^[\s|:-]*-[\s|:-]*$/;
function markdown(lines, chip){
  let out = "", at = 0;
  // The lines from here on for which `belongs` holds.
  const take = function(belongs){ const from = at; while (at < lines.length && belongs(lines[at])) at++; return lines.slice(from, at); };
  const isTable = function(){ return ROW.test(lines[at]) && RULE.test(lines[at + 1] || ""); };
  const isText = function(l){ return l.trim() && !HEADING.test(l) && !ITEM.test(l) && !FENCE.test(l) && !isTable(); };
  const cells = function(row){   // "\|" is a sign in a cell, not its end
    return row.replace(/\\\|/g, "\uE000").trim().replace(/^\||\|$/g, "").split("|").map(function(c){ return c.replace(/\uE000/g, "|").trim(); });
  };
  // An item has the lines that are further in than its mark, and those that go on with its text.
  const item = function(mark){
    const first = lines[at++].slice(mark[0].length), depth = mark[1].length;
    const rest = take(function(l){ return !l.trim() || l.search(/\S/) > depth || (lines[at - 1].trim() && isText(l)); });
    const inner = rest.map(function(l){ return l.slice(Math.min(l.length - l.trimStart().length, mark[0].length)); });
    return "<li>" + markdown([first].concat(inner), chip) + "</li>";
  };
  while (at < lines.length){
    const l = lines[at], heading = l.match(HEADING), mark = l.match(ITEM);
    if (!l.trim()) at++;
    else if (heading){
      const tag = heading[1].length < 3 ? "h3" : "h4"; at++;
      out += "<" + tag + ">" + rich(heading[2], chip) + "</" + tag + ">";
    } else if (FENCE.test(l)){
      at++; out += "<pre>" + esc(take(function(l){ return !FENCE.test(l); }).join("\n")) + "</pre>"; at++;
    } else if (isTable()){
      const rows = take(function(l){ return ROW.test(l); }).map(cells);
      out += cardTable({columns: rows[0], rows: rows.slice(2).map(function(row){ return {cells: row}; })}, chip);
    } else if (mark){
      const numbered = parseInt(mark[2], 10); let items = "";
      for (let m = mark; m && m[1].length === mark[1].length; m = (lines[at] || "").match(ITEM)) items += item(m);
      out += numbered >= 0 ? '<ol start="' + numbered + '">' + items + "</ol>" : "<ul>" + items + "</ul>";
    } else out += "<p>" + rich(take(isText).join(" "), chip) + "</p>";
  }
  return out;
}
// The text of web-sources.md, in which how far to trust a source is easy to find.
function webText(lines, chip){
  return markdown(lines, chip).replace(/\bReliability: (?:high|medium|low)\b/gi, '<span class="pill">$&</span>');
}
