// ---------- card tabs ----------
// The survey's written findings, from atlas.json "cards": one tab per section present.
function refs(list){ return '<div class="reflist">' + (list || []).map(refChip).join("") + "</div>"; }
if (CARDS.progression) addTab("prog", CARDS.progressionTitle || "How the state of the art moved", function(){
  return ORDER.filter(function(t){ return CARDS.progression[t]; }).map(function(t){
    return '<div class="card" style="--c:' + tcol(t) + '"><div class="kicker">' + esc(THREADS[t].name) + '</div><ol class="steps">' +
      CARDS.progression[t].map(function(s){ return "<li><span>" + refChip(s[0]) + " " + esc(s[1]) + "</span></li>"; }).join("") + "</ol></div>";
  }).join("");
});
if (CARDS.insights) addTab("ins", "Insights", function(){
  return CARDS.insights.map(function(x){
    return '<div class="card" style="--c:' + tcol(x.thread) + '">' + (x.thread ? '<div class="kicker">' + esc((THREADS[x.thread] || {}).name || "") + "</div>" : "") + "<h3>" + esc(x.title) + "</h3><p>" + esc(x.body) + "</p>" + refs(x.refs) + "</div>";
  }).join("");
});
if (CARDS.open) addTab("open", "Open questions", function(){
  return CARDS.open.map(function(x, i){
    return '<div class="card"><div class="kicker">Open question ' + (i + 1) + " of " + CARDS.open.length + "</div><h3>" + esc(x.title) + "</h3><p>" + esc(x.body) + "</p>" + refs(x.refs) + "</div>";
  }).join("");
});
if (CARDS.possibilities) addTab("poss", "Possibilities", function(){
  return CARDS.possibilities.map(function(x, i){
    return '<div class="card"><div class="kicker">Untested · possibility ' + (i + 1) + " of " + CARDS.possibilities.length + "</div><h3>" + esc(x.title) + "</h3><p>" + md(x.body) + "</p>" + refs(x.refs) + "</div>";
  }).join("");
});
if (CARDS.methods) addTab("meth", CARDS.methodsTitle || "Methods & benchmarks", function(){
  return CARDS.methods.map(function(x){ return '<div class="card"><h3>' + esc(x.title) + "</h3><p>" + md(x.body) + "</p></div>"; }).join("");
});
if (CARDS.table) addTab("table", CARDS.table.title || "Table", function(){
  const T = CARDS.table;
  return '<div class="tablewrap card"><table class="grid"><thead><tr>' + T.columns.map(function(c){ return "<th>" + esc(c) + "</th>"; }).join("") + "<th>Read</th></tr></thead><tbody>" +
    T.rows.map(function(r){ return "<tr>" + r.cells.map(function(c, i){ return "<td>" + (i === 0 ? "<strong>" + esc(c) + "</strong>" : esc(c)) + "</td>"; }).join("") + "<td>" + refs(r.refs) + "</td></tr>"; }).join("") +
    "</tbody></table></div>";
});

