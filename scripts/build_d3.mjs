// Makes taskvine_report/web/vendor/d3.min.js, which has only the functions of D3 that the pages use, and d3.LICENSE.txt
// with the notices of every package that has code in it.  Run it with  npm ci && npm run vendor  and commit both files.
// The versions stand in package.json.  They are the ones that D3 7.9.0 was made of.

import {readFileSync, writeFileSync} from "node:fs";
import {fileURLToPath} from "node:url";
import {build} from "esbuild";

const USED = {"d3-array": ["range", "ticks"], "d3-scale": ["scaleLinear", "scaleLog"]};
const root = fileURLToPath(new URL("..", import.meta.url)), vendor = `${root}taskvine_report/web/vendor/`;
const ISC = /^Copyright [^\n]+\n\nPermission to use, copy, modify, and\/or distribute this software for any purpose\s+with or without fee is hereby granted, provided that the above copyright notice\s+and this permission notice appear in all copies\.\n\nTHE SOFTWARE IS PROVIDED "AS IS"[^\n]*(\n[^\n]+)*\n?$/;

// The bundle sets the global d3 itself.  With exports the bundler would put helpers of its own into the file, which have another license
const entry = `${Object.entries(USED).map(([name, functions]) => `import {${functions.join(", ")}} from "${name}";`).join("\n")}
globalThis.d3 = {${Object.values(USED).flat().join(", ")}};`;
const {outputFiles: [{text}], metafile} = await build({
  stdin: {contents: entry, resolveDir: root}, absWorkingDir: root, bundle: true, format: "iife", footer: {js: 'if (typeof module === "object") module.exports = globalThis.d3;  // for require in the tests'},
  minify: true, charset: "ascii", target: "es2020", legalComments: "inline", metafile: true, write: false,
});

// Only what has code in the bundle counts, and its license has to be read by someone when it is another one
const files = Object.entries(Object.values(metafile.outputs)[0].inputs).filter(([, {bytesInOutput}]) => bytesInOutput).map(([file]) => file).filter(file => file !== "<stdin>");
const packages = [...new Set(files.map(file => file.match(/^node_modules\/((?:@[^/]+\/)?[^/]+)\//)[1]))].sort().map(name => {
  const about = JSON.parse(readFileSync(`${root}node_modules/${name}/package.json`, "utf8")), license = readFileSync(`${root}node_modules/${name}/LICENSE`, "utf8");
  if (about.license !== "ISC" || !ISC.test(license)) throw new Error(`${name} does not have the ISC license.  Look whether its license goes with GPL-2.0-only`);
  return {title: `${name} ${about.version}`, from: `https://github.com/d3/${name}`, license: license.trim()};
});

writeFileSync(`${vendor}d3.min.js`, `// ${packages.map(p => p.title).join(", ")}, the parts that the pages use, see d3.LICENSE.txt\n${text}`);
writeFileSync(`${vendor}d3.LICENSE.txt`, `d3.min.js has parts of these packages.  Each of them has the ISC license.\n${packages.map(p => `\n${"-".repeat(80)}\n${p.title}, ${p.from}\n\n${p.license}\n`).join("")}`);
console.log(`${text.length} bytes from ${packages.map(p => p.title).join(", ")}`);
