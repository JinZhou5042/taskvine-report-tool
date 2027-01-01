// The pages in a real browser, on small logs of the tests.  VINE_WEB_PORT and PYTHON can be set.
import {defineConfig} from "@playwright/test";
import {tmpdir} from "node:os";
import {join} from "node:path";

const port = process.env.VINE_WEB_PORT || 9377, root = new URL("../..", import.meta.url).pathname;
export default defineConfig({
  testDir: ".", testMatch: "*.spec.mjs", outputDir: join(tmpdir(), "vine-web-results"), workers: 1, timeout: 30000, reporter: "line",
  use: {baseURL: `http://127.0.0.1:${port}`, viewport: {width: 1440, height: 900}, trace: "off"},
  webServer: {command: `${process.env.PYTHON || "python3"} tests/web/serve.py ${port}`, cwd: root, url: `http://127.0.0.1:${port}/api/v2/runs`, reuseExistingServer: false, timeout: 60000,
    gracefulShutdown: {signal: "SIGINT", timeout: 5000}},             // so that it can remove its copies of the logs
});
