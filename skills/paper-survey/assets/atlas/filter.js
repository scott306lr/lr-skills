// Which works the page shows. This is the one place that decides it, for every view.
// Like text.js and layout.js it knows neither DATA nor the page, so a test can run it.
// p: a work of DATA.papers. on: what the user has chosen,
//   threads    Set of the threads that are on
//   facets     [{facet, chosen: Set of its values}], where an empty Set means all
//   q          the text searched for, in lower case, or ""
//   highlight  Set of the keys that a view asked the timeline to mark, or null
const fits = function(p, on){
  return on.threads.has(p.thread) && on.facets.every(function(f){ return !f.chosen.size || f.chosen.has(p.facets[f.facet]); });
};
const matches = function(p, on){ return (p.title + " " + p.short + " " + Object.values(p.fields).join(" ")).toLowerCase().indexOf(on.q) >= 0; };
// The timeline fades a work that does not fit, and all that nothing points out while a
// search or a view points at some.
const faded = function(p, on){
  const hit = on.q && matches(p, on) || on.highlight && on.highlight.has(p.key);
  return !fits(p, on) || !!(on.q || on.highlight) && !hit;
};
