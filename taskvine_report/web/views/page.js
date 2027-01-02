// The views of a page.  The menu at the left names them and one of them has the screen, so nothing has to be opened or looked for further down.

import {dataCard} from "../core/datacard.js";
import {h} from "../core/dom.js";
import {some} from "../core/format.js";
import {rows} from "../core/open.js";
import {pictureCard} from "../core/picturecard.js";
import {timeCard} from "../core/timecard.js";

// A card from its plain values, or from its own function made
export const cardOf = (spec, run) => spec.made ? spec.made(run) : (spec.rows ? timeCard : spec.paint ? pictureCard : dataCard)(spec, run, true);

// All cards by their ids, which main.js fills in, for a fact that shows the card that it came from
export const specs = {};

// A view is {id, title, make}.  value stands behind its title in the menu, patch is what the state needs for it, and head is a title above it
export const viewOf = spec => ({id: spec.id, title: spec.title, make: run => cardOf(spec, run)});
export function viewsOf(run, needs, list) {
  const nothing = missing(run, needs);
  return nothing ? [{id: "nothing-here", title: nothing[0], make: () => onlyThis(run, nothing)}] : list.map(viewOf);
}

// What a whole run does not have, as [title, sentence], or null
export function missing({counts}, needs) {
  const sent = counts.tasks ? `${some(counts.tasks, "task")} ${counts.tasks === 1 ? "was" : "were"} submitted, and none was sent to a worker.` : "No task was submitted either.";
  if (!counts.workers) return ["No worker connected in this run", sent];
  if (needs === "tasks" && !counts.tasks && !counts.attempts) return ["No task was submitted in this run", `${some(counts.workers, "worker")} connected.`];
  if (needs === "files" && !counts.transfers && !counts.copies) return ["No file moved in this run", "The log has no transfer of a file, and no worker had a copy of one."];
  return null;
}

export function onlyThis(run, [title, text]) {
  const list = run.counts.tasks ? h("p", {class: "links"}, rows("tasks", {}, `List the ${some(run.counts.tasks, "task")}`)) : null;
  return {node: h("section", {class: "card bare", id: "nothing-here", "aria-labelledby": "nothing-here-title"}, h("h2", {class: "headline", id: "nothing-here-title"}, title), h("p", {}, text), list), stop: () => {}};
}
