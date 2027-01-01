// Holds all attempts of a run and paints the timeline beside the page, so that the page never waits for it.
//
//   open    {address}                                              gets the bytes from the server
//   paint   {window, lanes, rows, where, width, ratio, height, colours, reasons}   gives a bitmap and what the rows are
//   sketch  {where, width, ratio, height, colours}                gives a bitmap of the whole run in a height that is filled
//   hit     {x, y, near}                                           gives what is at a place of the last picture
//   attempt {attempt}                                              gives the words and numbers of one attempt

import {arrange, BORDER, chosen, decode, describe, hit, NOTHING, order, paint, shownAs, STATES} from "./timeline.js";

let data = null, opening = null, orders = {}, filter = null, last = null;
const COMPACT = "compact";

async function open({address}) {
  const answer = await fetch(address).catch(() => { throw Object.assign(new Error("Is vine_report still running?"), {status: 0}); });
  if (!answer.ok) {
    const {error} = await answer.json().catch(() => ({}));
    throw Object.assign(new Error(error?.message || `The server answered with ${answer.status}`), {code: error?.code, status: answer.status});
  }
  data = decode(await answer.arrayBuffer());
  return {attempts: data.attempts};
}

const known = (old, key, make) => old?.key === key ? old : {key, ...make()};
const colour = text => (255 << 24 | parseInt(text.slice(5, 7), 16) << 16 | parseInt(text.slice(3, 5), 16) << 8 | parseInt(text.slice(1, 3), 16)) >>> 0;

function imageOf(pixels, width, high, colours, skip = 0) {
  const canvas = new OffscreenCanvas(width, high), context = canvas.getContext("2d"), image = context.createImageData(width, high), inks = new Uint32Array(256), out = new Uint32Array(image.data.buffer), seen = {empty: true, borders: false};
  STATES.forEach((name, n) => { if (colours[name]) inks[n] = colour(colours[name]); });
  inks[BORDER] = colour(colours.border);
  inks[NOTHING] = 0;
  for (let n = 0, at = skip * width; n < out.length && at < pixels.length; n++, at++) { out[n] = inks[pixels[at]]; if (pixels[at] !== NOTHING) seen.empty = false; if (pixels[at] === BORDER) seen.borders = true; }
  context.putImageData(image, 0, 0);
  return {...seen, bitmap: canvas.transferToImageBitmap()};
}

const work = {
  open: message => opening = open(message),
  paint({window, lanes, rows: how, where, width, ratio, height, colours, reasons}) {
    const ticks = window.map(t => t / data.tick);
    filter = known(filter, JSON.stringify([where, reasons]), () => { const keep = chosen(data, where); return {sessions: keep.sessions, states: shownAs(data, keep.attempts, reasons)}; });
    last = known(last, JSON.stringify([window, lanes, how, where, width, ratio, height, reasons]), () => {
      const rows = arrange(data, orders[how] ||= order(data, how), ticks, filter.sessions, height, ratio, lanes);
      return {ticks, rows, states: filter.states, picture: paint(data, rows, ticks, width, ratio, filter.states)};
    });
    const {rows, picture} = last, about = {level: rows.level, each: rows.each, rows: rows.rows, all: rows.all, places: rows.places, tops: Array.from(rows.tops, y => (y - rows.skip) / ratio), cores: rows.weights.reduce((p, q) => p + q, 0), starts: rows.starts};
    if (!picture.height) return {rows: about, bitmap: null};
    const {bitmap, ...seen} = imageOf(picture.pixels, picture.width, lanes ? Math.round(height * ratio) : picture.height, colours, rows.skip);
    return {rows: {...about, ...seen}, bitmap};
  },
  // It leaves the last picture as it is, since hit is about that one
  sketch({where, width, ratio, height, colours}) {
    const window = [0, data.length], keep = chosen(data, where), rows = arrange(data, orders[COMPACT] ||= order(data, COMPACT), window, keep.sessions, height, ratio);
    const {pixels, height: high} = paint(data, rows, window, width, ratio, shownAs(data, keep.attempts));
    return {bitmap: high ? imageOf(pixels, width, high, {...colours, border: colours.idle}).bitmap : null};
  },
  hit({x, y, near}) {
    if (!last) return null;
    const {ticks: [from, to], picture, rows, states} = last, found = hit(data, rows, picture, [from, to], states, x, y + rows.skip, near * (to - from) / picture.width);
    if (!found) return null;
    const session = found.sessions[0];
    return {...found, state: STATES[found.state] ?? null, at: STATES[found.at] ?? null, time: found.time * data.tick, attempt: found.attempt === null ? null : describe(data, found.attempt), others: found.others.slice(0, 200), more: found.others.length,
      workers: new Set(found.sessions.map(s => data.session_worker[s])).size, worker: session === undefined ? null : data.session_worker[session], host: session === undefined ? null : data.words.host[data.session_host[session]]};
  },
  attempt({attempt}) {
    if (!(attempt >= 0 && attempt < data.attempts)) return null;
    // Its first row in the picture, which it has only when its worker is in the window
    let row = last?.rows.row[data.session[attempt]] ?? -1;
    if (row >= 0 && last.rows.level === "core") { const p = data.piece.indexOf(attempt); row = p < 0 ? -1 : row + data.lane[p]; }
    return {...describe(data, attempt), row};
  },
};

self.onmessage = async ({data: {id, op, ...message}}) => {
  try {
    if (op !== "open") await opening;
    const value = await work[op](message);
    self.postMessage({id, value}, value?.bitmap ? [value.bitmap] : []);
  } catch (error) {
    self.postMessage({id, error: {message: error.message, code: error.code, status: error.status}});
  }
};
