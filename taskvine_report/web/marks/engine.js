// The worker that holds all attempts of a run and paints them, marks/timeline_worker.js.  The picture of the run and its small copy on the axis use the same one.

let engine = null;              // stays when the page changes, so the bytes are asked for once for each run

export function engineOf(run) {
  const address = `/api/v2/runs/${run.id}/timeline?v=${run.version}`;
  if (engine?.address === address) return engine;
  engine?.drop();
  const worker = new Worker(new URL("./timeline_worker.js", import.meta.url), {type: "module"}), waiting = new Map();
  let last = 0, broken = false;
  const rest = () => { if (!waiting.size) worker.terminate(); };
  const ask = (op, message = {}) => new Promise((resolve, reject) => { waiting.set(++last, {resolve, reject}); worker.postMessage({id: last, op, ...message}); });
  worker.onmessage = ({data: {id, value, error}}) => {
    const {resolve, reject} = waiting.get(id);
    waiting.delete(id);
    if (broken) rest();
    if (error) reject(Object.assign(new Error(error.message), error)); else resolve(value);
  };
  worker.onerror = event => { for (const {reject} of waiting.values()) reject(new Error(event.message || "The timeline cannot be painted in this browser")); waiting.clear(); };
  // A question that is still open has to end too, else the page would wait for it forever
  const drop = () => { worker.terminate(); for (const {reject} of waiting.values()) reject(new Error("Another run was opened")); waiting.clear(); };
  engine = {address, worker, ask, drop};
  const mine = engine;
  // The first picture says what is wrong, and the next one begins with a new worker
  ask("open", {address}).catch(() => { broken = true; rest(); if (engine === mine) engine = null; });
  return mine;
}
