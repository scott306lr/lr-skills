// Which works the page shows. This is the one place that decides it, for every view.
// Like text.js and layout.js it knows neither DATA nor the page, so a test can run it.
// p: a work of DATA.papers. on: what the user has chosen,
//   cut        the lowest grade
//   threads    Set of the threads that are on
//   facets     [{facet, chosen: Set of its values}], where an empty Set means all
//   q          the text searched for, in lower case, or ""
//   sel        the key of the selected work
//   highlight  Set of the keys that a view asked the others to mark, or null
const inCut = function(p, on){ return p.grade >= on.cut; };
const fits = function(p, on){
  return on.threads.has(p.thread) && on.facets.every(function(f){ return !f.chosen.size || f.chosen.has(p.facets[f.facet]); });
};
const TEXTS = new WeakMap();   // what can be searched of a work, put together once
const matches = function(p, on){
  if (!TEXTS.has(p)) TEXTS.set(p, [p.title, p.short, p.role, p.abstract, p.tldr].concat(p.authors, Object.values(p.fields)).join(" ").toLowerCase());
  return TEXTS.get(p).indexOf(on.q) >= 0;
};
// Whether a work passes all of it.
const shown = function(p, on){ return inCut(p, on) && fits(p, on) && matches(p, on); };
// Whether a search or a view points at a work.
const pointedOut = function(p, on){ return !!on.q && matches(p, on) || !!on.highlight && on.highlight.has(p.key); };
// A work that a link led to, or that a view marks, is there whatever the filters say.
const askedFor = function(p, on){ return p.key === on.sel || !!on.highlight && on.highlight.has(p.key); };
// The cut takes works out of the timeline, which makes room; the other filters fade them.
const onTimeline = function(p, on){ return !!p.year && (inCut(p, on) || askedFor(p, on)); };
const inList = function(p, on){ return shown(p, on) || askedFor(p, on); };
// Whether the links of a work are drawn. A search leaves them, to show what is around it.
const linked = function(p, on){ return inCut(p, on) && fits(p, on) || askedFor(p, on); };
// The timeline fades a work that the filters leave out, and all that are not marked while
// some are, but for those that a search finds.
const faded = function(p, on){ return !askedFor(p, on) && (!shown(p, on) || !!on.highlight && !on.q); };
