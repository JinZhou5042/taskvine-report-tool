// Words of TaskVine that a reader may not know, with what they mean.  The first time that one stands in a sentence of a card it has
// its meaning at the pointer, and the help of the card has all of them that the card shows.

import {h} from "./dom.js";
import {link, machineLink} from "./open.js";

export const TERMS = [
  ["library", /\blibrar(?:y|ies)\b/i, "A program that stays at a worker and runs function calls there, with Python and its modules loaded once."],
  ["recovery task", /\brecovery (?:tasks?|attempts?)\b/i, "A task that the manager submits by itself when a task needs a temporary file of which no worker has a copy."],
  ["wave", /\bwaves?\b/i, "Recovery tasks that were submitted shortly after each other.  A wave ends when no other one follows for 60 s."],
  ["closed after failed transfers", /\bclosed after (?:repeated )?failed transfers\b/i, "The manager closed the connection after 5 failed transfers in a row from the worker, or 10 to it.  These are the limits of 7.15 and 7.16."],
  ["told to disconnect", /\btold to disconnect\b/i, "The manager told the worker to disconnect.  It does so when it shuts down."],
  ["asked to leave when idle", /\basked to leave when idle\b/i, "The worker asked to leave after a time without tasks, and the manager agreed."],
  ["forsaken by the worker", /\b(?:forsaken by the worker|gave back|forsaken)\b/i, "The worker gave the task back without a result."],
  ["worker disconnected", /\bworker disconnected\b/i, "The connection to the worker had ended before the task did."],
  ["nonzero exit code", /\bnonzero exit code\b/i, "The command ended with an exit code other than 0 or by a signal.  The log has one number for both.  A forked function call has 256 times its exit code there."],
  ["replication copy", /\breplication(?: cop(?:y|ies))?\b/i, "A copy that the manager wants by itself.  That no task needed it is worked out from the inputs of the next tasks at that worker."],
  ["attempt", /\battempts?\b/i, "One time that a task was sent to a worker.  After an attempt without a result the task goes back into the queue, and the next time that it is sent is its next attempt."],
  ["result not retrieved", /\bresult not retrieved\b/i, "The manager moved the task to its end after it had sent kill, or without the line that follows on a result."],
  ["core time", /\bcore time\b|\bcore h\b/i, "Cores multiplied by time.  One core for two hours and two cores for one hour are both 2 core h."],
];

// The words that everything else is told with, for the help behind the button at the top
export const WORDS = [
  ["task", "One piece of work that the program gives to the manager, such as a command or a function call."],
  ["attempt", TERMS.find(([word]) => word === "attempt")[2]],
  ["worker", "A process on a machine that connects to the manager, runs tasks and keeps their files."],
  ["manager", "The part of the program that sends tasks to the workers and fetches their results.  It writes the debug log."],
  ["machine", "A computer with one or more workers, by the name that the worker gave."],
  ["core", "A processor core that a worker offers.  Each attempt holds some of them, and a worker runs attempts as long as it has free ones."],
];

// The words in a text, as pairs of the word and its meaning
export const termsIn = text => TERMS.filter(([, there]) => there.test(text)).map(([word, , meaning]) => [word, meaning]);

// A sentence in large letters, with its links and without the marks of the words
export const headline = text => rich(text, [], new Set(TERMS.map(([word]) => word)));

const plain = text => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// A number stays on the line of its unit
const together = text => text.replace(/(\d) (?=(?:h|min|s|ms|core|[KMGTP]?i?B)\b)/g, "$1\u00a0");

// A sentence whose machines and tasks are links, and whose words of TaskVine have their meaning at the pointer.  told holds the words that
// have been explained before in the same place, and without links only the words are marked, for a text inside of a button
export function rich(text, hosts = [], told = new Set(), links = true) {
  if (typeof text !== "string") return text;
  text = together(text);
  const parts = [hosts.length ? `(?<![\\w.-])(?:${[...hosts].sort((p, q) => q.length - p.length).map(plain).join("|")})(?![\\w-]|\\.\\w)` : null, "\\btask \\d+\\b", ...TERMS.map(([, there]) => there.source)].filter(Boolean);
  const out = [], all = new RegExp(parts.join("|"), "gi");
  let last = 0;
  for (const {0: found, index} of text.matchAll(all)) {
    const number = /^task (\d+)$/.exec(found), term = TERMS.find(([, there]) => there.test(found)), name = hosts.includes(found);
    if (!name && (!number || !links) && (!term || told.has(term[0]))) continue;
    // A comma or a point behind a link stays on its line
    const mark = /^[.,]?/.exec(text.slice(index + found.length))[0], stick = node => mark && found.length < 32 ? h("span", {class: "as-one"}, node, mark) : [node, mark];
    out.push(text.slice(last, index), ...[name ? stick(machineLink(found)) : number ? ["task ", stick(link("task", Number(number[1])))] : [h("abbr", {title: term[2], "data-term": term[0], tabindex: links ? 0 : null, role: links ? "button" : null}, found), mark]].flat(2));
    if (!name && !number) told.add(term[0]);
    last = index + found.length + mark.length;
  }
  return [...out, text.slice(last)];
}
