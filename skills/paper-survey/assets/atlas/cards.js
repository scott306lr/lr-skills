// ---------- card tabs ----------
// The survey's written findings (cardTabs in text.js).
cardTabs(CARDS, DATA.threads, tcol, refChip).forEach(function(t){
  addTab(t.id, t.title, function(){ return t.html; });
});
