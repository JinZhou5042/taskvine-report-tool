/* Paints timeline viewports off the main thread and hands back an ImageBitmap. */
import { drawBarsIndexed, payloadHitIndex } from './timeline_bars.js';

let bars = null;
let types = null;
let index = null;

self.onmessage = ({ data }) => {
    if (data.op === 'bars') {
        bars = data.bars;
        index = payloadHitIndex(bars);
        types = null;
        return;
    }
    if (data.op === 'types') {
        types = data.types;
        return;
    }
    if (data.op === 'paint') {
        const { id, width, height, viewport, view, colors } = data;
        const canvas = new OffscreenCanvas(width, height);
        if (bars && types) {
            const ctx = canvas.getContext('2d');
            const kx = width / viewport.width;
            const ky = height / viewport.height;
            ctx.setTransform(kx, 0, 0, ky, -viewport.x * kx, -viewport.y * ky);
            drawBarsIndexed(ctx, bars, types, view, viewport, kx, name => colors[name], index);
        }
        const bitmap = canvas.transferToImageBitmap();
        self.postMessage({ id, bitmap }, [bitmap]);
    }
};
