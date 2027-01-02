// What the charts of more than one page pick and say.

import {total} from "../core/charts.js";
import {count, some} from "../core/format.js";

// What picks the attempts and the transfers that the charts count as failed.  A transfer fails also when its worker leaves
export const FAILED = {result: ["failed"], kind: ["workflow"]}, BAD = ["failed", "worker left", "given up"];
// Tasks that never came to a worker are in no number of attempts, so the sentence about those has to name them
export const inQueue = ({counted, tables: {totals}}) => {
  if (!counted) return null;
  const {data} = totals, n = data.series.indexOf("failed"), failed = n < 0 ? 0 : data.count[n];
  return `${some(counted, "task")} ${failed === counted ? "failed" : "ended"} in the queue, where no worker had ${counted === 1 ? "it" : "them"}${failed && failed < counted ? `, and ${count(failed)} of them failed` : ""}`;
};

// A time range can have cores in failed attempts without an attempt that failed in it
export const failsLater = (lost, ended) => lost && total(ended, "failed") === "0" ? "No attempt of the workflow failed in this time range.  The cores in failed attempts were held by attempts that failed later, or by recovery tasks." : null;
