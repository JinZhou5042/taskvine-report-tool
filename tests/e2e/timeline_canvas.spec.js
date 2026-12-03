const { test, expect } = require('@playwright/test');

/* run-large has 3000 tasks (> SVG mark limit), so the timeline paints on canvas. */

async function openTimeline(page) {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/?run=run-large');
  await page.locator('.nav-item[data-view="tasks"]').click();
  const timeline = page.locator('[data-module="task-execution-details"]');
  await timeline.locator('foreignObject canvas').waitFor({ state: 'attached' });
  await timeline.scrollIntoViewIfNeeded();
  await page.waitForTimeout(200);
  return { timeline, errors };
}

/* RGBA of every device pixel plus the canvas's on-screen box, once a paint landed.
   Read through drawImage: the live canvas may be a bitmaprenderer fed by the worker. */
async function readCanvas(timeline, minPaint = 1) {
  const canvas = timeline.locator('foreignObject canvas');
  await expect.poll(async () => Number(await canvas.getAttribute('data-paint-count') || 0)).toBeGreaterThanOrEqual(minPaint);
  return canvas.evaluate(node => {
    const { width, height } = node;
    const copy = document.createElement('canvas');
    copy.width = width;
    copy.height = height;
    const ctx = copy.getContext('2d');
    ctx.drawImage(node, 0, 0);
    const data = ctx.getImageData(0, 0, width, height).data;
    const box = node.getBoundingClientRect();
    return { width, height, paint: Number(node.dataset.paintCount), data: Array.from(data), box: { x: box.x, y: box.y, w: box.width, h: box.height } };
  });
}

/* Wait until a new paint lands after `action`. */
async function afterRepaint(timeline, action) {
  const canvas = timeline.locator('foreignObject canvas');
  const before = Number(await canvas.getAttribute('data-paint-count') || 0);
  await action();
  return readCanvas(timeline, before + 1);
}

test('large timeline paints on canvas and hover agrees with the pixels', async ({ page }) => {
  const { timeline, errors } = await openTimeline(page);
  await expect(timeline.locator('rect[role="button"]')).toHaveCount(0);
  const canvas = await readCanvas(timeline);
  const alpha = (x, y) => canvas.data[(y * canvas.width + x) * 4 + 3];
  const WORKER_ALPHA = Math.round(0.3 * 255);
  const neighborsEqual = (x, y, a) => [[-1, 0], [1, 0], [0, -1], [0, 1]].every(([dx, dy]) => {
    const nx = x + dx;
    const ny = y + dy;
    return nx >= 0 && ny >= 0 && nx < canvas.width && ny < canvas.height && alpha(nx, ny) === a;
  });
  let opaque = 0;
  for (let i = 3; i < canvas.data.length; i += 4) if (canvas.data[i] === 255) opaque++;
  expect(opaque).toBeGreaterThan(1000);

  /* the server-built hover index matches the browser reference implementation */
  const indexesMatch = await page.evaluate(async () => {
    const tb = await import('/static/js/modules/timeline_bars.js');
    const runs = await (await fetch('/api/v1/runs/run-large')).json();
    const revision = runs.data.current_revision;
    const buffer = await (await fetch(`/api/v1/runs/run-large/revisions/${revision}/charts/task-execution-details/bars`)).arrayBuffer();
    const bars = tb.decodeBars(buffer);
    const server = tb.payloadHitIndex(bars);
    const local = tb.buildHitIndex(bars);
    const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
    return Boolean(server) && same(server.order, local.order) && same(server.offsets, local.offsets)
      && same(server.reach, local.reach) && same(server.workers, local.workers);
  });
  expect(indexesMatch).toBe(true);

  const tooltip = page.locator('#vine-tooltip');
  let solid = 0;
  let empty = 0;
  let seed = 12345;
  const random = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32);
  for (let n = 0; n < 400 && (solid < 40 || empty < 15); n++) {
    const x = Math.floor(random() * canvas.width);
    const y = Math.floor(random() * canvas.height);
    const a = alpha(x, y);
    /* a fully covered pixel holds a task bar; one at exactly the worker
       session alpha (0.3) holds only a worker session */
    const workerOnly = a === WORKER_ALPHA && neighborsEqual(x, y, a);
    if (a !== 255 && !workerOnly) continue;
    if (a === 255 && solid >= 40) continue;
    if (workerOnly && empty >= 15) continue;
    const cx = canvas.box.x + (x + 0.5) * canvas.box.w / canvas.width;
    const cy = canvas.box.y + (y + 0.5) * canvas.box.h / canvas.height;
    await page.mouse.move(cx, cy);
    if (a === 255) {
      await expect(tooltip).toBeVisible();
      await expect(tooltip).toContainText('Task ID');
      const box = await timeline.locator('.task-execution-highlight').boundingBox();
      expect(cx).toBeGreaterThanOrEqual(box.x - 1.5);
      expect(cx).toBeLessThanOrEqual(box.x + box.width + 1.5);
      expect(cy).toBeGreaterThanOrEqual(box.y - 1.5);
      expect(cy).toBeLessThanOrEqual(box.y + box.height + 1.5);
      solid++;
    } else {
      await expect(tooltip).toBeVisible();
      await expect(tooltip).toContainText('worker entry');
      empty++;
    }
  }
  expect(solid).toBeGreaterThanOrEqual(40);
  expect(empty).toBeGreaterThanOrEqual(15);
  expect(errors).toEqual([]);
});

test('tooltip details load lazily, pin with click and release with Escape', async ({ page }) => {
  const { timeline } = await openTimeline(page);
  const canvas = await readCanvas(timeline);
  let target = null;
  for (let y = 0; y < canvas.height && !target; y += 3) {
    for (let x = 0; x < canvas.width; x += 3) {
      if (canvas.data[(y * canvas.width + x) * 4 + 3] === 255) { target = { x, y }; break; }
    }
  }
  const cx = canvas.box.x + (target.x + 0.5) * canvas.box.w / canvas.width;
  const cy = canvas.box.y + (target.y + 0.5) * canvas.box.h / canvas.height;
  const tooltip = page.locator('#vine-tooltip');
  await page.mouse.move(cx, cy);
  await expect(tooltip).toContainText('Inputs: in-');
  await page.mouse.click(cx, cy);
  await expect(tooltip).toHaveClass(/cursor-pinned/);
  await page.mouse.move(cx + 200, cy + 40);
  await expect(tooltip).toHaveClass(/cursor-pinned/);
  await page.keyboard.press('Escape');
  await expect(tooltip).toBeHidden();
});

test('legend toggles repaint, zoom repaints only the viewport, export carries the bars', async ({ page }) => {
  const { timeline } = await openTimeline(page);
  const executing = [0x2f, 0x6f, 0x9f];
  const countColor = c => {
    let n = 0;
    for (let i = 0; i < c.data.length; i += 4) {
      if (c.data[i + 3] === 255 && c.data[i] === executing[0] && c.data[i + 1] === executing[1] && c.data[i + 2] === executing[2]) n++;
    }
    return n;
  };
  expect(countColor(await readCanvas(timeline))).toBeGreaterThan(100);
  expect(countColor(await afterRepaint(timeline, () => timeline.locator('label', { hasText: 'Executing' }).click()))).toBe(0);
  expect(countColor(await afterRepaint(timeline, () => timeline.locator('label', { hasText: 'Executing' }).click()))).toBeGreaterThan(100);

  const zoom = timeline.locator('.chart-zoom-controls');
  for (let i = 0; i < 5; i++) await zoom.getByRole('button', { name: 'Zoom in' }).click();
  const zoomed = await afterRepaint(timeline, () => zoom.getByRole('button', { name: 'Zoom in' }).click());
  const container = await timeline.locator('.chart-zoom-controls').evaluate(node => node.closest('[data-module]').getBoundingClientRect().width);
  /* the canvas covers the visible part only, at screen resolution */
  expect(zoomed.width).toBeLessThanOrEqual(Math.ceil(container) + 2);
  expect(Math.abs(zoomed.box.w - zoomed.width)).toBeLessThanOrEqual(2);
  let opaque = 0;
  for (let i = 3; i < zoomed.data.length; i += 4) if (zoomed.data[i] === 255) opaque++;
  expect(opaque).toBeGreaterThan(1000);
  await zoom.getByRole('button', { name: 'Reset zoom' }).click();

  const exported = await page.evaluate(async () => {
    const select = document.getElementById('selector-task-execution-details-export');
    const blobs = [];
    const original = URL.createObjectURL;
    URL.createObjectURL = blob => { blobs.push(blob); return original.call(URL, blob); };
    const click = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () {};
    try {
      select.value = 'svg';
      select.parentElement.querySelector('button').click();
    } finally {
      HTMLAnchorElement.prototype.click = click;
      URL.createObjectURL = original;
    }
    return blobs.length ? blobs[0].text() : null;
  });
  expect(exported).toContain('data:image/png');
  expect(exported).not.toContain('<foreignObject');
  /* the live chart is restored after export */
  await expect(timeline.locator('foreignObject canvas')).toHaveCount(1);
});
