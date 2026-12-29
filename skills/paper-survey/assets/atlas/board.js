// ---------- the two views of the board ----------
// The timeline, and the works as a list with the one that matters most first. The program
// ranks the works (Survey.by_importance), and the page only sorts by the places it gave.
const VIEWS = [
  {id: "timeline", name: "Timeline", draw: redraw, reveal: function(k){
    const sc = $("#scroller");
    if (POS[k]) sc.scrollTo({left: POS[k].x - sc.clientWidth / 2, behavior: "smooth"});
    $(".board").scrollIntoView({behavior: "smooth", block: "nearest"});
  }},
  {id: "ranked", name: "Ranked list", draw: drawRanked, reveal: function(k){
    const tr = [].find.call($("#ranked").querySelectorAll("tr"), function(tr){ return tr.dataset.k === k; }), box = $("#ranked");
    if (tr) box.scrollTo({top: tr.offsetTop - box.clientHeight / 2, behavior: "smooth"});
    $(".board").scrollIntoView({behavior: "smooth", block: "nearest"});
  }},
];
if (!VIEWS.some(function(v){ return v.id === state.view; })) state.view = VIEWS[0].id;
function showView(id){
  state.view = id; store.set(NSKEY + "view", id);
  setView(id);
  VIEWS.forEach(function(v){ $("#" + v.id).hidden = v.id !== id; });
  $("#orderTog").hidden = id !== "ranked";
  VIEWS.find(function(v){ return v.id === id; }).draw();
}
const setView = choice($("#views"), VIEWS, state.view, showView);
$("#order").innerHTML = DATA.orders.map(function(o){ return '<option value="' + esc(o.id) + '">' + esc(o.name) + "</option>"; }).join("");
$("#order").onchange = function(){ $("#ranked").scrollTop = 0; drawRanked(); };

let listed = null;   // the order and the works that the list was last made for
function drawRanked(){
  const box = $("#ranked"); if (box.hidden) return;
  const order = $("#order").value, works = DATA.papers.filter(function(p){ return inList(p, state); }).sort(function(a, b){ return a.rank[order] - b.rank[order]; });
  const now = [order].concat(works.map(function(p){ return p.key; })).join();
  if (now !== listed){ listed = now; keepFocus(box, function(){ fillRanked(box, order, works); }); }
  box.querySelectorAll("tr[data-k]").forEach(function(tr){
    tr.classList.toggle("sel", tr.dataset.k === state.sel);
    tr.classList.toggle("dim", !shown(P[tr.dataset.k], state));
    if (tr.dataset.k === state.sel) tr.setAttribute("aria-current", "true"); else tr.removeAttribute("aria-current");
  });
  $("#nothing").hidden = works.some(function(p){ return shown(p, state); });
  markHeight($(".main"));
}
function fillRanked(box, order, works){
  box.innerHTML = '<p class="hint" id="nothing">No paper fits these filters.</p><table class="grid"><thead><tr><th><abbr title="place in the whole survey">No.</abbr></th><th>Paper</th><th>Grade</th><th class="wide">Year</th><th class="wide">Thread</th><th>Read</th></tr></thead><tbody>' +
    works.map(function(p){
      const thread = '<span class="sw"></span>' + esc(THREADS[p.thread].name);
      return '<tr data-k="' + esc(p.key) + '" style="--c:' + tcol(p.thread) + '"><td class="meta">' + p.rank[order] +
        '</td><td><button class="title">' + esc(p.title) + '</button><div class="meta">' + byline(p) + (p.venue ? " · " + esc(p.venue) : "") + '</div><div class="meta narrow">' + (p.year || "no year") + " · " + thread +
        '</div></td><td class="meta">' + (p.grade || "–") + '</td><td class="meta wide">' + (p.year || "–") + '</td><td class="wide">' + thread + '</td><td class="meta">' + (p.read ? "in depth" : "no") + "</td></tr>";
    }).join("") + "</tbody></table>";
}
ON_FILTER.push(drawRanked);
$("#ranked").addEventListener("click", function(e){
  const tr = e.target.closest("tr[data-k]"); if (!tr) return;
  select(tr.dataset.k);
  $("#detail").scrollIntoView({behavior: "smooth", block: "nearest"});   // under the list in a narrow window
});
