// Where things go in the two drawings, the timeline and the network of groups, worked out
// from widths alone. Like text.js this knows neither DATA nor the page.

// ---------- the timeline ----------
const AXIS = {
  narrowest: 480,   // px; in less room than this the plot scrolls
  widest: 1560,     // and it gets no wider than this, or than the room there is
  rows: 8,          // a lane with more rows of labels asks for a wider plot
  detailed: 3,      // years before the last one that are drawn to scale
  folded: 0.17,     // the part of the axis for all the years before those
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
// works: {key, lane, t: years, before, after: px that the mark and its label take on
// either side of its place}. today: years. room: px that can be seen at once.
// Everything fits into the room unless that is too narrow, or a lane would get too tall.
function timeline(works, today, room){
  const inOrder = works.slice().sort(function(a, b){ return a.t - b.t; });
  const most = Math.max(room, AXIS.widest);
  for (let width = Math.max(room, AXIS.narrowest); ; width = Math.min(width * 1.2, most)){
    const axis = timeAxis(works, today, width), ends = {}, place = {};
    inOrder.forEach(function(w){
      const x = axis.x(w.t), rows = ends[w.lane] = ends[w.lane] || [];
      let row = rows.findIndex(function(end){ return end + AXIS.gap <= x - w.before; });
      if (row < 0) row = rows.length;
      rows[row] = x + w.after; place[w.key] = {x: x, row: row, end: x + w.after};
    });
    const rows = {};
    Object.keys(ends).forEach(function(lane){ rows[lane] = ends[lane].length; });
    if (width >= most || Math.max.apply(null, Object.values(rows)) <= AXIS.rows)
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
// Deterministic force layout: phyllotaxis start, short-range charge, springs on
// co-authorship, and a pull toward an anchor per thread (so groups cluster by
// topic).
function spread(nodes, links, threads, W, H){
  const idx = {}, anchor = {};
  threads.forEach(function(t, i){
    const a = -Math.PI / 2 + 2 * Math.PI * i / threads.length;
    anchor[t.id] = [W / 2 + 0.36 * W * Math.cos(a), H / 2 + 0.36 * H * Math.sin(a)];
  });
  nodes.forEach(function(n, i){
    const home = anchor[n.thread] || [W / 2, H / 2], a = i * 2.399963, d = 6 * Math.sqrt(i + 1);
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
        const d2 = dx * dx + dy * dy || 0.01, d = Math.sqrt(d2), min = p.r + q.r + (p.label || q.label ? 14 : 5);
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
      const home = anchor[n.thread] || [W / 2, H / 2];
      n.vx += (home[0] - n.x) * 0.02 + (W / 2 - n.x) * 0.002; n.vy += (home[1] - n.y) * 0.02 + (H / 2 - n.y) * 0.002;
      const v = Math.sqrt(n.vx * n.vx + n.vy * n.vy);
      if (v > 12){ n.vx *= 12 / v; n.vy *= 12 / v; }
      n.x += n.vx; n.y += n.vy; n.vx *= 0.6; n.vy *= 0.6;
    });
  }
}
// Fit: scale the bounding box (with radii and label room) into W x H, never enlarging past 1.6x.
function fit(nodes, W, H){
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  nodes.forEach(function(n){ x0 = Math.min(x0, n.x - n.r); x1 = Math.max(x1, n.x + n.r); y0 = Math.min(y0, n.y - n.r); y1 = Math.max(y1, n.y + n.r + 14); });
  const pad = 24, k = Math.min((W - 2 * pad) / Math.max(x1 - x0, 1), (H - 2 * pad) / Math.max(y1 - y0, 1), 1.6);
  nodes.forEach(function(n){ n.x = pad + (n.x - x0) * k + ((W - 2 * pad) - (x1 - x0) * k) / 2; n.y = pad + (n.y - y0) * k + ((H - 2 * pad) - (y1 - y0) * k) / 2; });
}
// Greedy label placement, largest node first: below the node, else above, else
// none (the tooltip still names it). Boxes are estimated from the text length.
function placeLabels(nodes, reserved){
  const boxes = nodes.map(function(n){ return [n.x - n.r, n.y - n.r, n.x + n.r, n.y + n.r]; }).concat(reserved || []);
  const hit = function(b){ return boxes.some(function(o){ return b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1]; }); };
  nodes.slice().sort(function(a, b){ return b.r - a.r; }).forEach(function(n){
    n.lab = null; if (!n.label) return;
    const w = n.label.length * 6.6 + 4;
    [n.y + n.r + 12, n.y - n.r - 5].some(function(y){
      const b = [n.x - w / 2, y - 11, n.x + w / 2, y + 2];
      if (hit(b)) return false;
      boxes.push(b); n.lab = y; return true;
    });
  });
}
