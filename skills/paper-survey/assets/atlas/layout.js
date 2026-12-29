// Where things go on the timeline, worked out from widths alone. Like text.js this knows
// neither DATA nor the page.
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
