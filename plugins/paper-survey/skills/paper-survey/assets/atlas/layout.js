// Where things go in the two drawings, the timeline and the network of groups, worked out
// from widths alone. Like text.js this knows neither DATA nor the page.

// ---------- the timeline ----------
const AXIS = {
  narrowest: 480,   // px; in less room than this the plot scrolls
  widest: 1560,     // and it gets no wider than this, or than the room there is
  rows: 8,          // a lane with more rows of labels asks for a wider plot
  spare: 2,         // rows for labels in a lane whose bare marks are more than that
  detailed: 3,      // years before the last one that are drawn to scale
  folded: 0.17,     // the part of the axis for all the years before those
  quiet: 1,         // years without a new work after which today is off the axis
  left: 14, right: 12, gap: 8,
};
// An axis on a plot this wide on which every label ends inside the plot.
function timeAxis(works, today, width){
  const ts = works.map(function(w){ return w.t; });
  const last = Math.max.apply(null, ts.concat(today || []));
  const first = Math.min(Math.floor(Math.min.apply(null, ts)), Math.floor(last));
  let from = Math.max(first, Math.floor(last) - AXIS.detailed);
  if (from - first < 2) from = first;   // not worth a break in the axis
  const folded = from > first ? AXIS.folded : 0;
  const part = function(t){
    return t < from ? folded * (t - first) / (from - first) : folded + (1 - folded) * (t - from) / Math.max(last - from, 0.1);
  };
  const room = width - AXIS.left - AXIS.right;
  const span = works.reduce(function(s, w){ return part(w.t) > 0 ? Math.min(s, (room - w.after) / part(w.t)) : s; }, room);
  return {first: first, from: from, last: last, x: function(t){ return AXIS.left + Math.max(span, 1) * part(t); }};
}
function axisTicks(axis, today){
  const ticks = [], x = axis.x, foldAt = x(axis.from), now = today ? x(today) : Infinity;
  const add = function(t, text, half){
    const at = x(t);   // no text under "today", which stands before its line
    ticks.push({x: at, text: at > now - 65 && at < now - 6 ? "" : text, half: !!half});
  };
  if (axis.from > axis.first){
    const step = Math.ceil((axis.from - axis.first) / 3);
    for (let y = axis.first; y < axis.from; y += step) if (y === axis.first || foldAt - x(y) > 120) add(y, String(y));
  }
  for (let y = axis.from; y <= axis.last; y++){
    add(y, String(y));
    if (y + 0.5 <= axis.last && x(y + 0.5) - x(y) > 44) add(y + 0.5, "H2", true);
  }
  return ticks;
}
// The rows of one lane: each work, in the order of time, in the first row that is free
// at its place. Those in `named` take the room of their label too.
function pack(works, axis, named){
  const ends = [], place = {};
  works.forEach(function(w){
    const x = axis.x(w.t), has = named.has(w.key), end = x + (has ? w.after : w.reach);
    let row = ends.findIndex(function(e){ return e + AXIS.gap <= x - w.reach; });
    if (row < 0) row = ends.length;
    ends[row] = end; place[w.key] = {x: x, row: row, end: end, named: has};
  });
  return {place: place, rows: ends.length};
}
// works: [{key, lane,
//          t      its date in years,
//          rank   1 for the work that matters most,
//          reach  how far its mark goes to either side of its place, in px,
//          after  where its label ends, in px from its place}]
// now: a date in years. room: px that can be seen at once.
// Everything fits into the room unless that is too narrow, or a lane would get too tall.
// A lane that is too tall at any width names the works that matter most, and of the others
// those whose labels still fit.
function timeline(works, now, room){
  // A survey of years long past would open on an empty stretch.
  const today = works.length && works.every(function(w){ return w.t < now - AXIS.quiet; }) ? null : now;
  const lanes = {}, most = Math.max(room, AXIS.widest);
  works.slice().sort(function(a, b){ return a.t - b.t; }).forEach(function(w){ (lanes[w.lane] = lanes[w.lane] || []).push(w); });
  const all = new Set(works.map(function(w){ return w.key; }));
  for (let width = Math.max(room, AXIS.narrowest); ; width = Math.min(width * 1.2, most)){
    const axis = timeAxis(works, today, width), packed = {};
    Object.keys(lanes).forEach(function(lane){ packed[lane] = pack(lanes[lane], axis, all); });
    const tall = Object.keys(lanes).filter(function(lane){ return packed[lane].rows > AXIS.rows; });
    if (tall.length && width < most) continue;
    tall.forEach(function(lane){
      const named = new Set(), bare = pack(lanes[lane], axis, named), allowed = Math.max(bare.rows + AXIS.spare, AXIS.rows);
      packed[lane] = bare;
      lanes[lane].slice().sort(function(a, b){ return a.rank - b.rank; }).forEach(function(w){
        const tried = pack(lanes[lane], axis, named.add(w.key));
        if (tried.rows <= allowed) packed[lane] = tried; else named.delete(w.key);
      });
    });
    const place = {}, rows = {};
    Object.keys(lanes).forEach(function(lane){ Object.assign(place, packed[lane].place); rows[lane] = packed[lane].rows; });
    return {width: Math.floor(width), place: place, rows: rows, ticks: axisTicks(axis, today),
            fold: axis.from > axis.first ? axis.x(axis.from) : null, today: today ? axis.x(today) : null};
  }
}
// How many of these places are out of sight, on either side.
function outOfSight(places, left, room){
  return {earlier: places.filter(function(p){ return p.x < left; }).length,
          later: places.filter(function(p){ return p.end > left + room; }).length};
}

// ---------- the network of groups ----------
// Deterministic force layout: phyllotaxis start, short-range charge, springs on the
// links, and a pull toward an anchor per thread, so that nodes cluster by topic.
function spread(nodes, links, threads, W, H){
  const idx = {}, anchor = {}, middle = [W / 2, H / 2];
  threads.forEach(function(t, i){    // on an ellipse; two threads stand side by side
    const a = (threads.length === 2 ? -Math.PI : -Math.PI / 2) + 2 * Math.PI * i / threads.length;
    anchor[t.id] = threads.length === 1 ? middle : [W / 2 + 0.36 * W * Math.cos(a), H / 2 + 0.36 * H * Math.sin(a)];
  });
  nodes.forEach(function(n, i){
    const home = anchor[n.thread] || middle, a = i * 2.399963, d = 6 * Math.sqrt(i + 1);
    n.x = home[0] + d * Math.cos(a); n.y = home[1] + d * Math.sin(a); n.vx = 0; n.vy = 0; idx[n.id] = n;
  });
  const L = links.map(function(l){ return {a: idx[l.a], b: idx[l.b], w: l.w}; }).filter(function(l){ return l.a && l.b; });
  const deg = {};   // springs are divided by degree, so a 15-author clique stays stable (as d3 does)
  L.forEach(function(l){ deg[l.a.id] = (deg[l.a.id] || 0) + 1; deg[l.b.id] = (deg[l.b.id] || 0) + 1; });
  const N = 320;
  for (let it = 0; it < N; it++){
    const alpha = 1 - it / N;
    for (let i = 0; i < nodes.length; i++){
      const p = nodes[i];
      for (let j = i + 1; j < nodes.length; j++){
        const q = nodes[j];
        let dx = q.x - p.x, dy = q.y - p.y;
        const d2 = dx * dx + dy * dy || 0.01, d = Math.sqrt(d2), min = p.reach + q.reach + (p.label || q.label ? 14 : 5);
        if (d > 120) continue;
        let f = 18 * alpha / d2;
        if (d < min) f += (min - d) / d * 0.45;
        dx *= f; dy *= f; p.vx -= dx; p.vy -= dy; q.vx += dx; q.vy += dy;
      }
    }
    L.forEach(function(l){
      const dx = l.b.x - l.a.x, dy = l.b.y - l.a.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = (d - (l.a.r + l.b.r + 24)) / d * 0.3 * Math.min(l.w, 2) / Math.min(deg[l.a.id], deg[l.b.id]) * alpha;
      l.a.vx += dx * f; l.a.vy += dy * f; l.b.vx -= dx * f; l.b.vy -= dy * f;
    });
    nodes.forEach(function(n){
      const home = anchor[n.thread] || middle;
      n.vx += (home[0] - n.x) * 0.02 + (W / 2 - n.x) * 0.002; n.vy += (home[1] - n.y) * 0.02 + (H / 2 - n.y) * 0.002;
      const v = Math.sqrt(n.vx * n.vx + n.vy * n.vy);
      if (v > 12){ n.vx *= 12 / v; n.vy *= 12 / v; }
      n.x += n.vx; n.y += n.vy; n.vx *= 0.6; n.vy *= 0.6;
    });
  }
}
const PER_LETTER = {label: 6.6, title: 7.2};   // px, an estimate
const textWidth = function(text, kind){ return text ? text.length * PER_LETTER[kind] + 4 : 0; };
// What a text takes up: left, top, right, bottom.
function textBox(text, kind, at){
  const w = textWidth(text, kind), left = {middle: at.x - w / 2, start: at.x, end: at.x - w}[at.anchor];
  return [left, at.y - 12, left + w, at.y + 3];
}
const nodeBox = function(n){ return [n.x - n.reach, n.y - n.reach, n.x + n.reach, n.y + n.reach]; };
const clash = function(box, boxes){ return boxes.some(function(o){ return box[0] < o[2] && box[2] > o[0] && box[1] < o[3] && box[3] > o[1]; }); };
// Greedy label placement, largest node first: below the node, else above or beside it,
// else none (the tooltip still names it). `taken` are the boxes of all else there is.
function placeLabels(nodes, taken, W){
  const boxes = taken.slice();
  nodes.slice().sort(function(a, b){ return b.r - a.r; }).forEach(function(n){
    n.lab = null; if (!n.label) return;
    const aside = n.reach + 5;
    [["middle", 0, n.reach + 13], ["middle", 0, -n.reach - 4], ["start", aside, 4], ["end", -aside, 4]].some(function(place){
      const at = {anchor: place[0], x: n.x + place[1], y: n.y + place[2]}, box = textBox(n.label, "label", at);
      if (box[0] < 0 || box[2] > W || clash(box, boxes)) return false;
      boxes.push(box); n.lab = at; return true;
    });
  });
}
// Places nodes ({id, thread, r, reach: r with its ring, label}) in a drawing as wide as
// the room, unless they are many and it is narrow, and only as tall as they need. Sets
// x, y and lab (where the label goes, or null) of each; returns the size, and a title
// above the nodes of each thread.
function network(nodes, links, threads, room){
  const many = nodes.length > 20, pad = 14, W = Math.max(room, many ? 720 : 340);
  if (!nodes.length) return {width: W, height: 120, titles: []};
  const w = many ? W : Math.min(W, 320 + 40 * nodes.length), h = many ? 640 : 180 + 22 * nodes.length;
  const present = threads.filter(function(t){ return nodes.some(function(n){ return n.thread === t.id; }); });
  spread(nodes, links, present, w, h);
  // Fit: scale the places into the middle of w x h, never enlarging past 1.6x.
  const xs = nodes.map(function(n){ return n.x; }), ys = nodes.map(function(n){ return n.y; });
  const x0 = Math.min.apply(null, xs), y0 = Math.min.apply(null, ys), dx = Math.max.apply(null, xs) - x0, dy = Math.max.apply(null, ys) - y0;
  const edge = pad + Math.max.apply(null, nodes.map(function(n){ return Math.max(n.reach, textWidth(n.label, "label") / 2); }));
  const k = Math.min((w - 2 * edge) / Math.max(dx, 1), (h - 2 * edge) / Math.max(dy, 1), 1.6);
  nodes.forEach(function(n){ n.x = W / 2 + (n.x - x0 - dx / 2) * k; n.y = (n.y - y0) * k; });
  const taken = nodes.map(nodeBox);
  const titles = present.map(function(t){
    const ns = nodes.filter(function(n){ return n.thread === t.id; }), half = textWidth(t.name, "title") / 2;
    const mean = ns.reduce(function(s, n){ return s + n.x; }, 0) / ns.length, x = Math.min(Math.max(mean, half + 6), W - half - 6);
    const title = {id: t.id, name: t.name, anchor: "middle", x: x, y: Math.min.apply(null, ns.map(function(n){ return n.y - n.reach; })) - 10};
    const box = function(){ return textBox(t.name, "title", title); };
    while (clash(box(), taken)) title.y -= 4;   // up, until it is free
    taken.push(box());
    return title;
  });
  placeLabels(nodes, taken, W);
  // Cut the drawing to what is in it.
  const top = Math.min.apply(null, nodes.map(function(n){ return n.y - n.reach; }).concat(titles.map(function(t){ return t.y - 12; })));
  const down = pad - top;
  nodes.concat(titles, nodes.map(function(n){ return n.lab; }).filter(Boolean)).forEach(function(o){ o.y += down; });
  const bottom = Math.max.apply(null, nodes.map(function(n){ return Math.max(n.y + n.reach, n.lab ? n.lab.y + 3 : 0); }));
  return {width: W, height: Math.ceil(bottom + pad), titles: titles};
}
