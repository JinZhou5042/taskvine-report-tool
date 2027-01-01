// The timeline of all attempts, as plain functions on plain numbers.  A worker thread calls them, and the tests do too.
//
// Three steps lead to the picture.
//   decode    the bytes of the server as columns
//   arrange   which rows there are for a window, and how high they are
//   paint     one state for each pixel
//
// One rule holds at every zoom.  Every pixel stands for the same amount of core time.  A row is as high as the most cores
// that it had at once, and each of its pixel columns is divided among the states by the core time that they really have
// there.  What does not come out even is carried to the next column.  So the coloured area is the core time, no short bar
// is widened, and the order of the attempts never decides what is on top.  When there is room for single cores, an attempt
// fills its columns alone and is a bar.

// From the top of a row to its bottom, like the areas above.  The four before failed are only there when failures are coloured by their
// reason, and then failed is a lost worker
export const STATES = ["idle", "other", "waiting", "unfinished", "cancelled", "other reason", "exit code", "output not fetched", "forsaken", "failed", "recovery", "success"];
const [IDLE, OTHER, WAITING, UNFINISHED, CANCELLED, , , , , FAILED, RECOVERY, SUCCESS] = STATES.keys();
// The reasons with a colour of their own, in the order of the legend, and which one a reason of the log belongs to
export const REASONS = ["worker lost", "forsaken", "output not fetched", "exit code", "other reason"];
export const groupOf = reason => reason === "signal" ? "exit code" : REASONS.includes(reason) ? reason : "other reason";
export const NOTHING = 255, BORDER = 254;                       // no worker, and the place where another worker takes over a row
export const LEAST = 3;                                         // pixels, the smallest height of a row
const TYPES = {uint8: Uint8Array, uint16: Uint16Array, uint32: Uint32Array, float32: Float32Array};

// ------------------------------------------------------------------------------------------------------------- decode

export function decode(buffer) {
  const bytes = new Uint8Array(buffer);
  if (String.fromCharCode(...bytes.subarray(0, 4)) !== "TVT1") throw new Error("These are not the bytes of a timeline");
  const size = new DataView(buffer).getUint32(4, true), head = JSON.parse(new TextDecoder().decode(bytes.subarray(8, 8 + size))), c = {};
  for (const {name, length, value, type, place} of head.columns) {
    const Type = TYPES[type] || (Number.isInteger(value) && !name.endsWith("cores") ? Uint32Array : Float32Array);
    c[name] = type ? new Type(buffer, 8 + size + place, length) : new Type(length).fill(value);
  }
  const data = {...c, tick: head.tick, length: head.length / head.tick, attempts: head.attempts, sessions: head.sessions, words: head.words};
  place(data);
  return data;
}

// The log does not say which core an attempt had, only on which worker it was.  Each attempt gets the lowest cores of its
// worker that are free.  A part of a core shares a core with others.
function place(data) {
  const {attempts, sessions, session, a, d, cores} = data;
  const lanes = data.lanes = new Uint16Array(sessions), open = Array.from({length: sessions}, () => null);
  for (let s = 0; s < sessions; s++) lanes[s] = Math.max(1, Math.ceil(data.session_cores[s] - 1e-6));
  // A piece is an attempt on one core
  let room = attempts + 1024, count = 0, piece = new Uint32Array(room), lane = new Uint16Array(room), part = new Float32Array(room);
  const add = (n, l, weight) => {
    if (count === room) {
      room *= 2;
      const grown = Type => old => { const more = new Type(room); more.set(old); return more; };
      piece = grown(Uint32Array)(piece); lane = grown(Uint16Array)(lane); part = grown(Float32Array)(part);
    }
    piece[count] = n; lane[count] = l; part[count++] = weight;
  };
  for (let n = 0; n < attempts; n++) {
    if (d[n] <= a[n]) continue;
    const s = session[n], all = lanes[s], free = open[s] ||= {until: new Float64Array(all), parts: null};
    let need = cores[n];
    if (need === 1 && !free.parts) {
      let l = 0;
      while (l < all && free.until[l] > a[n]) l++;
      if (l < all) { free.until[l] = d[n]; add(n, l, 1); continue; }
    }
    // Cores in parts, or several of them.  Then every core has a list of what is on it
    if (!free.parts) free.parts = Array.from(free.until, end => end > a[n] ? [[end, 1]] : []);
    const left = free.parts.map((list, l) => { const now = free.parts[l] = list.filter(([end]) => end > a[n]); return 1 - now.reduce((sum, [, w]) => sum + w, 0); });
    const put = (l, w) => { free.parts[l].push([d[n], w]); left[l] -= w; need -= w; add(n, l, w); };
    const whole = Math.floor(need + 1e-6);
    for (let l = 0, run = 0; whole > 1 && l < all; l++) {               // side by side when there is such a place
      run = left[l] > 1 - 1e-6 ? run + 1 : 0;
      if (run === whole) { for (let k = l - whole + 1; k <= l; k++) put(k, 1); break; }
    }
    for (let l = 0; l < all && need > 1e-6; l++) if (left[l] >= Math.min(1, need) - 1e-6) put(l, Math.min(1, need));
    for (let l = 0; l < all && need > 1e-6; l++) if (left[l] > 1e-6) put(l, Math.min(left[l], need));
    if (need > 1e-6) add(n, all - 1, need);
  }
  Object.assign(data, {pieces: count, piece: piece.subarray(0, count), lane: lane.subarray(0, count), part: part.subarray(0, count)});
  // How often each task was tried, for the words at the pointer
  data.tries = new Uint32Array(data.task.reduce((most, t) => Math.max(most, t), 0) + 1);
  for (let n = 0; n < attempts; n++) data.tries[data.task[n]]++;
}

// The state of an attempt while it holds its cores.  One that fails is lost from its dispatch on.
const LOOKS = [SUCCESS, FAILED, CANCELLED, UNFINISHED];              // success, failed, cancelled, unfinished
export const looks = (data, n) => data.result[n] === 0 && data.kind[n] === 1 ? RECOVERY : LOOKS[data.result[n]];

// ------------------------------------------------------------------------------------------------------------ arrange

const compare = new Intl.Collator("en", {numeric: true}).compare;

// The order of all sessions for the whole run, so that a row does not jump when the window moves.
//   join      workers by their first connection             machine   the same, with the workers of one machine side by side
//   compact   a new worker takes the first row that is free, so a row is a place and not a worker
export function order(data, how) {
  const {sessions, session_worker: worker, session_host: host, session_start: start, session_end: end, lanes} = data;
  const all = Array.from({length: sessions}, (_, s) => s).sort((p, q) => start[p] - start[q] || p - q), unit = new Uint32Array(sessions);
  if (how === "compact") {
    const until = [], last = new Map(), wide = [];
    for (const s of all) {
      const own = last.get(worker[s]), free = own !== undefined && until[own] <= start[s] ? own : until.findIndex(t => t <= start[s]), at = free < 0 ? until.length : free;
      until[at] = Math.max(end[s], start[s] + 1);
      wide[at] = Math.max(wide[at] || 0, lanes[s]);
      last.set(worker[s], at);
      unit[s] = at;
    }
    return {how, unit, wide, group: null, worker: null};
  }
  const first = new Map(), wide = [], group = [], names = data.words.host;
  const hosts = new Map();
  for (const s of all) if (!hosts.has(host[s])) hosts.set(host[s], hosts.size);
  if (how === "machine") [...hosts.keys()].sort((p, q) => compare(names[p] ?? "", names[q] ?? "")).forEach((h, n) => hosts.set(h, n));
  const inOrder = how === "machine" ? all.toSorted((p, q) => hosts.get(host[p]) - hosts.get(host[q])) : all;
  for (const s of inOrder) {
    let at = first.get(worker[s]);
    if (at === undefined) { first.set(worker[s], at = first.size); group[at] = hosts.get(host[s]); }
    unit[s] = at;
    wide[at] = Math.max(wide[at] || 0, lanes[s]);
  }
  return {how, unit, wide, group, worker: [...first.keys()]};
}

// The rows for a window, only those that have a worker in it.  A row is a core when that leaves 3 pixels for each of
// them, else a worker, else a machine, else several of them.
//   keep     for each session 1 when the filter leaves it in, or null
//   view     the enlarged part, as two places in the cores of all rows, or null.  Then the rows are those of the whole run, so that they stay
//            where they are while the time moves
//   height   pixels of the page that the plot should have, and ratio is how many pixels of the screen one of them has
// places of the answer has the place and the cores of each row among the cores of all rows, all is their number, and skip is what the
// picture has above the part that was asked for, in pixels of the screen
export function arrange(data, ranks, window, keep, height, ratio = 1, view = null) {
  const {sessions, session_start: start, session_end: end} = data, {unit, wide} = ranks, ever = new Uint8Array(wide.length), base = new Float64Array(wide.length);
  for (let s = 0; s < sessions; s++) if ((!keep || keep[s]) && end[s] > start[s]) ever[unit[s]] = 1;
  let all = 0;
  const units = [];
  for (let u = 0; u < wide.length; u++) { base[u] = all; if (ever[u]) { all += wide[u]; units.push(u); } }
  if (view) return {...enlarged(data, ranks, window, keep, height * ratio, ratio, view, units, base), all};
  const out = fitted(data, ranks, window, keep, height, ratio), places = Array.from({length: out.rows}, () => [Infinity, 0]);
  for (const [u, r] of out.place) {
    if (out.level === "core") for (let l = 0; l < wide[u]; l++) places[r + l] = [base[u] + l, 1];
    else places[r] = [Math.min(places[r][0], base[u]), places[r][1] + wide[u]];
  }
  return {...out, all, places, skip: 0};
}

// The rows of the enlarged part, cores when they have 3 pixels each, else workers, else several of them
function enlarged(data, {how, unit, wide, worker}, [from, to], keep, height, ratio, [low, high], units, base) {
  const {sessions, session_start: start, session_end: end} = data, scale = height / (high - low), core = scale >= LEAST * ratio - 1e-9;
  const middle = units.map(u => wide[u]).sort((p, q) => p - q)[units.length >> 1], each = core ? 1 : Math.max(1, Math.ceil(LEAST * ratio / (middle * scale) - 1e-9));
  const groups = [];
  for (let n = 0; n < units.length; n += each) {
    const mine = units.slice(n, n + each), cores = mine.reduce((sum, u) => sum + wide[u], 0);
    if (base[mine[0]] + cores > low && base[mine[0]] < high) groups.push({mine, cores});
  }
  const first = groups.length ? base[groups[0].mine[0]] : 0, place = new Map(), places = [], row = new Int32Array(sessions).fill(-1), inside = [];
  for (const {mine, cores} of groups) {
    for (const u of mine) place.set(u, places.length);
    if (core) for (let l = 0; l < cores; l++) places.push([base[mine[0]] + l, 1]); else places.push([base[mine[0]], cores]);
  }
  for (let s = 0; s < sessions; s++) if ((!keep || keep[s]) && place.has(unit[s]) && start[s] < to && end[s] > from && end[s] > start[s]) { row[s] = place.get(unit[s]); inside.push(s); }
  const tops = new Float64Array(places.length + 1);
  places.forEach(([at, cores], r) => { tops[r + 1] = Math.round((at + cores - first) * scale); });
  return {how, units: groups.length * each, inside, row, place, level: core ? "core" : "worker", each, rows: places.length, tops, weights: Float64Array.from(places, ([, cores]) => cores), places, skip: Math.round((low - first) * scale),
    starts: core ? groups.map(({mine: [u]}) => [place.get(u), wide[u], worker?.[u] ?? null]) : []};
}

function fitted(data, ranks, [from, to], keep, height, ratio) {
  const {sessions, session_start: start, session_end: end, session_cores: size} = data, {unit, wide, group} = ranks, most = height * 1.05;
  const seen = new Uint8Array(wide.length), row = new Int32Array(sessions).fill(-1), inside = [];
  for (let s = 0; s < sessions; s++) if ((!keep || keep[s]) && start[s] < to && end[s] > from && end[s] > start[s]) { seen[unit[s]] = 1; inside.push(s); }
  const units = [], place = new Map();
  for (let u = 0; u < wide.length; u++) if (seen[u]) units.push(u);
  const cores = units.reduce((sum, u) => sum + wide[u], 0), sum = list => list.reduce((p, q) => p + q, 0);
  const about = {how: ranks.how, units: units.length, inside, row, place};
  if (cores * LEAST <= most) {
    let at = 0;
    for (const u of units) { place.set(u, at); at += wide[u]; }
    for (const s of inside) row[s] = place.get(unit[s]);
    // With a few cores their rows are higher, so that the picture is no thin strip
    const fits = high => Math.floor(high / Math.max(cores, 1)), high = Math.round(Math.max(LEAST, Math.min(Math.max(14, Math.min(28, fits(96))), fits(height))) * ratio);
    return {...about, level: "core", each: 1, rows: cores, tops: Float64Array.from({length: cores + 1}, (_, r) => r * high), weights: new Float64Array(cores).fill(1), starts: units.map(u => [place.get(u), wide[u], ranks.worker?.[u] ?? null])};
  }
  // The most cores that each row has at once.  Rows are as high as that
  const weigh = rows => {
    const steps = inside.flatMap(s => [[row[s], start[s], size[s]], [row[s], end[s], -size[s]]]).sort((p, q) => p[0] - q[0] || p[1] - q[1] || p[2] - q[2]), out = new Float64Array(rows);
    let now = 0, last = -1;
    for (const [r, , change] of steps) { now = r === last ? now + change : change; last = r; out[r] = Math.max(out[r], now); }
    return out.map(w => w || 1);
  };
  let level = "worker", each = 1, rows = units.length;
  const settle = () => { for (const s of inside) row[s] = place.get(unit[s]); return weigh(rows); };
  units.forEach((u, n) => place.set(u, n));
  let weights = settle(), middle = [...weights].sort((p, q) => p - q)[rows >> 1];
  if (middle * most / sum(weights) < LEAST) {
    if (group) {
      level = "machine";
      const known = [...new Set(units.map(u => group[u]))].sort((p, q) => p - q), at = new Map(known.map((g, n) => [g, n]));
      for (const u of units) place.set(u, at.get(group[u]));
      rows = known.length;
      weights = settle();
    }
    // A machine may have a line of one pixel of the screen, and with more machines than that several of them share a row
    each = Math.ceil(level === "machine" ? rows / (height * ratio / 2) : rows * LEAST / most);
    if (each > 1) {
      for (const [u, n] of place) place.set(u, Math.floor(n / each));
      rows = Math.ceil(rows / each);
      weights = settle();
    }
  }
  const total = sum(weights), best = Math.min(level === "worker" && each === 1 && middle * height / total < LEAST ? most : height, 18 * rows) * ratio, tops = new Float64Array(rows + 1);
  let along = 0;
  for (let r = 0; r < rows; r++) { along += weights[r]; tops[r + 1] = Math.max(tops[r] + 1, Math.round(best * along / total)); }
  return {...about, level, each, rows, tops, weights, starts: []};
}

// -------------------------------------------------------------------------------------------------------------- paint

// The state of each attempt, and OTHER for those that the filter leaves out
export function shownAs(data, keep, reasons = false) {
  const out = new Uint8Array(data.attempts), by = !reasons ? [] : data.words.reason.map(r => groupOf(r) === "worker lost" ? FAILED : STATES.indexOf(groupOf(r))), other = STATES.indexOf("other reason");
  for (let n = 0; n < data.attempts; n++) {
    const state = looks(data, n);
    out[n] = keep && !keep[n] ? OTHER : reasons && state === FAILED ? by[data.reason[n]] ?? other : state;
  }
  return out;
}

// The state of an attempt at a time.  One that succeeds waits until it begins, and all wait from their finish until the manager has the result.
const stateAt = (data, states, n, t) => {
  const state = states[n];
  if (state === OTHER) return OTHER;
  return t >= data.c[n] ? WAITING : t < data.b[n] && (state === SUCCESS || state === RECOVERY) ? WAITING : state;
};

// One state for each pixel, as {width, height, pixels}.  Sizes are in pixels of the screen.
export function paint(data, rows, [from, to], width, ratio, states) {
  const {level, row, tops, weights, inside} = rows, count = rows.rows, height = tops[count], pixels = new Uint8Array(width * height).fill(NOTHING);
  const scale = width / (to - from), cells = count * width, area = STATES.map(() => null);
  const use = s => area[s] ||= new Float32Array(cells);
  const add = (target, r, t0, t1, weight) => {
    const x0 = Math.max(0, (t0 - from) * scale), x1 = Math.min(width, (t1 - from) * scale);
    if (!(x1 > x0)) return;
    const base = r * width, i = Math.floor(x0), k = Math.min(width - 1, Math.floor(x1));
    if (i === k) { target[base + i] += (x1 - x0) * weight; return; }
    target[base + i] += (i + 1 - x0) * weight;
    for (let x = base + i + 1; x < base + k; x++) target[x] += weight;
    target[base + k] += (x1 - k) * weight;
  };
  const {session, a, b, c, d, session_start: start, session_end: end, lanes, part, piece, lane} = data, core = level === "core", idle = use(IDLE);
  const attempt = (n, r, weight) => {
    if (b[n] > a[n]) add(use(stateAt(data, states, n, a[n])), r, a[n], b[n], weight);
    if (c[n] > b[n]) add(use(states[n]), r, b[n], c[n], weight);
    if (d[n] > c[n]) add(use(stateAt(data, states, n, c[n])), r, c[n], d[n], weight);
  };
  if (core) {
    for (let p = 0; p < data.pieces; p++) { const n = piece[p], r = row[session[n]]; if (r >= 0 && a[n] < to && d[n] > from) attempt(n, r + lane[p], part[p]); }
    // What is left of a core is idle
    const open = new Float32Array(cells);
    for (const s of inside) for (let l = 0; l < lanes[s]; l++) add(open, row[s] + l, start[s], end[s], 1);
    for (let x = 0; x < cells; x++) { let busy = 0; for (let s = 1; s < area.length; s++) if (area[s]) busy += area[s][x]; idle[x] = Math.max(0, open[x] - busy); }
  } else {
    for (let n = 0; n < data.attempts; n++) { const r = row[session[n]]; if (r >= 0 && d[n] > a[n] && a[n] < to && d[n] > from) attempt(n, r, data.cores[n]); }
    const {idle_session: who, idle_start: t0, idle_end: t1, idle_cores: free} = data;
    for (let n = 0; n < who.length; n++) { const r = row[who[n]]; if (r >= 0 && t0[n] < to && t1[n] > from) add(idle, r, t0[n], t1[n], free[n]); }
  }
  const used = area.flatMap((values, s) => values ? [s] : []), none = STATES.length, carry = new Float64Array(none + 1), wish = new Float64Array(none + 1), take = new Int32Array(none + 1);
  const fill = (top, x, n, state) => { for (let k = 0, at = top * width + x; k < n; k++, at += width) pixels[at] = state; };
  const gap = gapOf(rows, ratio);
  for (let r = 0; r < count; r++) {
    // Each row begins with other rests, else the rare states would come up in all rows at the same time.  The rests come to 0,
    // since the state with the most core time in the row takes what the others have
    let most = used[0], all = 0, rests = 0;
    for (const s of used) { let sum = 0; for (let k = r * width; k < (r + 1) * width; k++) sum += area[s][k]; if (sum > all) { all = sum; most = s; } }
    for (const s of used) if (s !== most) rests += carry[s] = (r + 1) * Math.sqrt(4 * s + 2) % 1 - 0.5;
    carry[most] = -rests;
    const top = tops[r], h = tops[r + 1] - top - gap, each = h / weights[r];
    for (let x = 0, cell = r * width; x < width; x++, cell++) {
      let sum = 0, one = 0, many = 0;
      for (const s of used) { const v = area[s][cell]; if (v > 1e-6) { sum += v; one = s; many++; } }
      if (!sum) continue;
      const full = sum * each > h - 1e-3, unit = full ? h / sum : each;
      if (many === 1 && full) { fill(top, x, h, one); continue; }
      // Whole pixels for each state, the rest goes along to the next column that has this state
      let left = h;
      for (const s of used) { wish[s] = area[s][cell] > 1e-6 ? area[s][cell] * unit + carry[s] : NaN; take[s] = Math.max(0, Math.floor(wish[s] + 1e-6)) || 0; left -= take[s]; }
      wish[none] = full ? NaN : h - sum * unit + carry[none]; take[none] = Math.max(0, Math.floor(wish[none] + 1e-6)) || 0; left -= take[none];
      while (left) {
        const sign = Math.sign(left);
        let best = -1, most = -Infinity;
        for (let s = 0; s <= none; s++) { if (s < none && !area[s] || Number.isNaN(wish[s]) || sign < 0 && !take[s]) continue; const v = (wish[s] - take[s]) * sign; if (v > most) { most = v; best = s; } }
        take[best] += sign;
        left -= sign;
      }
      let y = top + take[none];
      for (const s of used) if (!Number.isNaN(wish[s])) { carry[s] = wish[s] - take[s]; if (take[s]) fill(y, x, take[s], s); y += take[s]; }
      if (!full) carry[none] = wish[none] - take[none];
    }
  }
  // Attempts one after the other on a core are kept apart by a thin line when there is room
  if (core) {
    const least = 4 * ratio;
    for (let p = 0; p < data.pieces; p++) {
      const n = piece[p], r = row[session[n]];
      if (r < 0 || a[n] <= from || a[n] >= to || (d[n] - a[n]) * scale < least) continue;
      fill(tops[r + lane[p]], Math.floor((a[n] - from) * scale), tops[r + 1] - tops[r] - gap, NOTHING);
    }
  }
  // In the compact order a line where another worker takes over, when the empty place between the two cannot be seen.  Workers
  // that stay for a few pixels only have none, else the lines would be the picture
  if (rows.how === "compact" && rows.each === 1) {
    const last = new Map(), wide = s => (end[s] - start[s]) * scale >= 8 * ratio;
    for (const s of inside.toSorted((p, q) => start[p] - start[q])) {
      const r = row[s], x = Math.round((start[s] - from) * scale), before = last.get(r);
      if (before !== undefined && data.session_worker[before] !== data.session_worker[s] && wide(before) && wide(s) && x > 0 && x < width && (start[s] - end[before]) * scale < 1.5 * ratio) fill(tops[r], x, tops[r + (core ? lanes[s] : 1)] - tops[r] - gap, BORDER);
      last.set(r, s);
    }
  }
  return {width, height, pixels};
}

// Rows that are high enough have a thin gap below them, the same for all
const gapOf = ({tops, rows, level}, ratio) => rows && tops[rows] / rows >= (level === "core" ? 6 : 5) * ratio ? Math.max(1, Math.round(ratio)) : 0;

function rowAt({tops, rows}, y) {
  let low = 0, high = rows;
  if (!(y >= 0 && y < tops[rows])) return -1;
  while (high - low > 1) { const mid = (low + high) >> 1; if (tops[mid] <= y) low = mid; else high = mid; }
  return low;
}

// ---------------------------------------------------------------------------------------------------------------- hit

// What is at a time t and a height y, in pixels of the picture.  near is how far an attempt may be away, in time.
// The first attempt is the one under the pointer.  In a row of several cores its height tells which one that is.
export function hit(data, rows, picture, [from, to], states, x, y, near) {
  const {width, pixels} = picture, r = rowAt(rows, y), t = from + (x + 0.5) * (to - from) / width;
  if (r < 0 || x < 0 || x >= width) return null;
  const {session, a, d, session_start: start, session_end: end} = data, core = rows.level === "core", there = [], found = [];
  for (const s of rows.inside) {
    const first = rows.row[s];
    if (core ? r < first || r >= first + data.lanes[s] : r !== first) continue;
    if (start[s] <= t && end[s] > t) there.push(s);
  }
  // A session is in one row only, so its attempts are looked through, which are in the order of their dispatch
  const mine = n => core || rows.row[session[n]] === r;
  const see = n => {
    if (d[n] <= a[n] || a[n] > t + near || d[n] < t - near || !mine(n)) return;
    const away = t < a[n] ? a[n] - t : t >= d[n] ? t - d[n] : 0;
    found.push({n, away, state: away ? states[n] : stateAt(data, states, n, t)});
  };
  if (core) for (let p = 0; p < data.pieces; p++) {
    const n = data.piece[p], first = rows.row[session[n]];           // -1 for a worker that has no row here
    if (first >= 0 && a[n] <= t + near && first + data.lane[p] === r) see(n);
  }
  else for (let n = 0; n < data.attempts && a[n] <= t + near; n++) see(n);
  const now = found.filter(f => !f.away), state = pixels[Math.floor(y) * width + Math.floor(x)];
  // The attempts of the colour under the pointer, by their place in it
  const same = now.filter(f => f.state === state);
  let first = same[0];
  if (same.length > 1 && !core) {
    let top = Math.floor(y), bottom = top;
    const column = Math.floor(x);
    while (top > rows.tops[r] && pixels[(top - 1) * width + column] === state) top--;
    while (bottom < rows.tops[r + 1] - 1 && pixels[(bottom + 1) * width + column] === state) bottom++;
    first = same[Math.min(same.length - 1, Math.floor((y - top) / (bottom + 1 - top) * same.length))];
  }
  // Else the nearest one, first of the same colour, but free cores and an empty place only give way to what is very near
  if (!first) first = found.toSorted((p, q) => (q.state === state) - (p.state === state) || p.away - q.away)[0];
  const others = now.filter(f => f !== first).map(f => f.n);
  return {time: t, row: r, sessions: there, cores: core ? there.length : there.reduce((sum, s) => sum + data.session_cores[s], 0), busy: core ? Math.min(1, now.length) : now.reduce((sum, f) => sum + data.cores[f.n], 0),
    state, attempt: first ? first.n : null, at: first ? first.state : null, others};
}

// The words and numbers of an attempt, with times in seconds
export function describe(data, n) {
  const {words, tick} = data, s = data.session[n], at = t => t * tick;
  // The times in the log, where they are not those of the cores
  const k = data.other.indexOf(n), [start, stop, end] = k < 0 ? [data.b[n], data.c[n], data.d[n]] : [data.other_start[k], data.other_stop[k], data.other_end[k]];
  return {attempt: n, task: data.task[n], try: data.try[n], tries: data.tries[data.task[n]], kind: words.kind[data.kind[n]], result: words.result[data.result[n]], reason: words.reason[data.reason[n]] ?? null,
    category: words.category[data.category[n]] ?? null, host: words.host[data.session_host[s]] ?? null, worker: data.session_worker[s], cores: data.cores[n], state: STATES[looks(data, n)],
    sent: at(data.a[n]), began: at(start), stopped: at(stop), end: at(end), finished: at(data.c[n]), ended: at(data.d[n])};
}

// 1 for each attempt and each session that passes the filter, or null when nothing is left out
export function chosen(data, where) {
  const {words} = data, set = (name, list) => new Set(where[name].map(v => v === null ? list.length : list.indexOf(v))), list = name => where[name]?.length;
  const tests = ["kind", "result", "category", "reason"].filter(list).map(name => { const s = set(name, words[name]); return n => s.has(data[name][n]); });
  const own = [];
  if (list("host")) { const s = set("host", words.host); own.push(n => s.has(data.session_host[n])); }
  if (list("worker")) { const s = new Set(where.worker.map(Number)); own.push(n => s.has(data.session_worker[n])); }
  const make = (length, rules) => rules.length ? Uint8Array.from({length}, (_, n) => Number(rules.every(rule => rule(n)))) : null;
  return {attempts: make(data.attempts, tests), sessions: make(data.sessions, own)};
}
