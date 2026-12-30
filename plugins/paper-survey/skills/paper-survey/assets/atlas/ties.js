// The research groups in the light of some works: how many of them each group and author
// has, on which threads, and what ties the groups and the authors. Like text.js and
// layout.js it knows neither DATA nor the page, so a test can run it.
// works: those that count, {key, thread, people: ids of the authors}. edges: [citing key,
// cited key]. groups, people: as authors.py gives them. Returns
//   groups    {id: {works: keys, threads: {thread: how many}, thread: the main one}}
//   people    {id: the same, and recurs: whether the drawing of authors has a place for it}
//   authorsIn {key: ids of the groups with an author of it, who may be of another lab}
//   coauthored  [{a, b: ids of two groups, by: keys of the works that both wrote}]
//   cited     [{a, b: ids of two groups, there: how often a work of a cites one of b, back}]
//   together  [{a, b: ids of two authors who recur, w: how much they wrote together}]
function groupTies(works, edges, groups, people){
  const known = {}, groupsOf = {}, authorsIn = {};
  works.forEach(function(w){ known[w.key] = w; groupsOf[w.key] = []; });
  const share = function(keys){
    const own = (keys || []).filter(function(k){ return known[k]; }), threads = {};
    own.forEach(function(k){ threads[known[k].thread] = (threads[known[k].thread] || 0) + 1; });
    return {works: own, threads: threads, thread: Object.keys(threads).sort(function(a, b){ return threads[b] - threads[a]; })[0]};
  };
  const ofGroup = {}, ofPerson = {};
  groups.forEach(function(g){
    ofGroup[g.id] = share(g.works);
    ofGroup[g.id].works.forEach(function(k){ groupsOf[k].push(g.id); });
  });
  Object.keys(people).forEach(function(a){
    const has = ofPerson[a] = share(people[a].works), n = has.works.length;
    has.recurs = !!people[a].core && n > 0 && (n >= 2 || people[a].papers >= 5);
  });
  // Ties go both ways, and there is one for each two that differ.
  const tie = function(ties, a, b, start){
    const ends = a < b ? [a, b] : [b, a], id = ends.join("|");
    if (!ties.has(id)) ties.set(id, Object.assign({a: ends[0], b: ends[1]}, start));
    return ties.get(id);
  };
  const pairs = function(ids, f){ ids.forEach(function(a, i){ ids.slice(i + 1).forEach(function(b){ f(a, b); }); }); };
  const coauthored = new Map(), cited = new Map(), together = new Map();
  works.forEach(function(w){
    const authors = w.people || [];
    const there = new Set(authors.map(function(a){ return (people[a] || {}).group; }).filter(function(g){ return g != null; }));
    authorsIn[w.key] = Array.from(there).sort(function(a, b){ return a - b; });
    pairs(authorsIn[w.key], function(a, b){ tie(coauthored, a, b, {by: []}).by.push(w.key); });
    // A work of many authors says little about any two of them.
    pairs(authors.filter(function(a){ return ofPerson[a] && ofPerson[a].recurs; }), function(a, b){ tie(together, a, b, {w: 0}).w += 1 / (authors.length - 1); });
  });
  edges.forEach(function(e){
    (groupsOf[e[0]] || []).forEach(function(a){ (groupsOf[e[1]] || []).forEach(function(b){ if (a !== b) tie(cited, a, b, {there: 0, back: 0})[a < b ? "there" : "back"]++; }); });
  });
  const list = function(ties){ return Array.from(ties.values()); };
  return {groups: ofGroup, people: ofPerson, authorsIn: authorsIn,
          coauthored: list(coauthored), cited: list(cited), together: list(together)};
}
