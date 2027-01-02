// The picture of the timeline as the page paints it, for the test that compares it with the one of the figures.
//
//   node pixels.mjs file      reads {from, to, rows, width, height, ratio, where} for each picture from the standard input, takes the
//                             bytes of the server from file, and writes the pixels one picture after the other to file.pixels

import {readFileSync, writeFileSync} from "node:fs";
import * as marks from "../../taskvine_report/web/marks/timeline.js";

const file = process.argv[2], {buffer, byteOffset, length} = readFileSync(file), data = marks.decode(buffer.slice(byteOffset, byteOffset + length)), all = [];
const about = JSON.parse(readFileSync(0, "utf8")).map(({from, to, rows: how, width, height, ratio, where}) => {
  const window = [from / data.tick, to / data.tick], keep = marks.chosen(data, where), rows = marks.arrange(data, marks.order(data, how), window, keep.sessions, height, ratio);
  if (!rows.rows) return {rows: 0};
  const picture = marks.paint(data, rows, window, width, ratio, marks.shownAs(data, keep.attempts));
  all.push(picture.pixels);
  return {level: rows.level, each: rows.each, rows: rows.rows, height: picture.height};
});
writeFileSync(`${file}.pixels`, Buffer.concat(all));
process.stdout.write(JSON.stringify(about));
