// ---------- card tabs ----------
// The survey's written findings (cardTabs in text.js).
cardTabs(CARDS, DATA.tables, DATA.threads, tcol, refChip).forEach(function(t){
  addTab(t.id, t.title, function(){ return t.html; });
});
// What web-sources.md says, as it was written.
if (DATA.web) addTab("web", "From the web", function(){
  return '<article class="card web"><p class="hint">From web-sources.md. These are no papers: nobody graded or counted them, and they go out of date.</p>' + webText(DATA.web, refChip) + "</article>";
});
