// Buy and sell zones drawn as shaded bands, from the candle where the zone formed to the right edge of the chart.
// The bands sit behind the candles. Each zone also gets a dashed line with a label on the price scale.

const FILL = {BUY: 'rgba(21, 152, 121, 0.16)', SELL: 'rgba(221, 82, 101, 0.16)'};
const EDGE = {BUY: 'rgba(21, 152, 121, 0.75)', SELL: 'rgba(221, 82, 101, 0.75)'};
export const ZONE_LINE = {BUY: '#12805f', SELL: '#c43d55'};

class BandRenderer {
  constructor(view) { this.view = view; }
  draw(target) {
    const items = this.view.items;
    target.useBitmapCoordinateSpace(({context, bitmapSize, horizontalPixelRatio, verticalPixelRatio}) => {
      for (const z of items) {
        if (z.top == null || z.bottom == null) continue;
        const left = Math.max(0, Math.round(z.left * horizontalPixelRatio)), right = bitmapSize.width;
        if (left >= right) continue;
        const top = Math.round(Math.min(z.top, z.bottom) * verticalPixelRatio);
        const height = Math.max(1, Math.round(Math.abs(z.bottom - z.top) * verticalPixelRatio));
        const edge = Math.max(1, Math.round(verticalPixelRatio));
        context.fillStyle = z.fill || FILL[z.side];
        context.fillRect(left, top, right - left, height);
        context.fillStyle = z.edge || EDGE[z.side];
        context.fillRect(left, top, right - left, edge);
        context.fillRect(left, top + height - edge, right - left, edge);
        if (z.label) {
          context.font = `600 ${Math.round(10 * verticalPixelRatio)}px 'Segoe UI', sans-serif`;
          context.textBaseline = 'middle';
          context.fillText(z.label, left + 4 * horizontalPixelRatio, top + height / 2);
        }
      }
    });
  }
}

class BandView {
  constructor(source) { this.source = source; this.items = []; }
  update() {
    const {chart, series, zones} = this.source;
    if (!chart || !series) { this.items = []; return; }
    const scale = chart.timeScale();
    this.items = zones.map(z => {
      const x = z.start == null ? null : scale.timeToCoordinate(z.start);
      return {side: z.side, fill: z.fill, edge: z.edge, label: z.label, left: x == null ? 0 : x, top: series.priceToCoordinate(z.high), bottom: series.priceToCoordinate(z.low)};
    });
  }
  renderer() { return new BandRenderer(this); }
  zOrder() { return 'bottom'; }
}

class Bands {
  constructor(zones) { this.zones = zones; this.views = [new BandView(this)]; }
  attached({chart, series}) { this.chart = chart; this.series = series; }
  detached() { this.chart = null; this.series = null; }
  updateAllViews() { this.views.forEach(v => v.update()); }
  paneViews() { return this.views; }
}

// Shaded boxes with their own colours and their name inside: order blocks and fair value gaps (smc_layer.js).
export function drawBoxes(series, boxes) {
  if (!series || !boxes?.length) return;
  try { series.attachPrimitive(new Bands(boxes)); } catch (err) { /* The line of words under the chart still names them. */ }
}

// `fromStart` false draws every band across the whole chart (Renko bricks have no real time axis).
export function drawZones(series, zones, {fromStart = true} = {}) {
  if (!series || !zones?.length) return;
  try {
    series.attachPrimitive(new Bands(zones.map(z => ({...z, start: fromStart ? z.start : null}))));
  } catch (err) { /* The lines below still show the zones. */ }
  for (const z of zones) {
    series.createPriceLine({price: z.side === 'BUY' ? z.high : z.low, color: ZONE_LINE[z.side], lineWidth: 1, lineStyle: 2, axisLabelVisible: true,
      title: (z.side === 'BUY' ? 'Buy zone' : 'Sell zone') + (z.strength === 'Fresh' ? ' · fresh' : '')});
  }
}

export const ZONE_NOTE = 'Measured on daily charts of liquid NSE shares, January 2024 to November 2025 (zones_study.py): at the first return to a zone, price held ' +
  'and moved one ATR away 46% of the time, about the same as at an ordinary price band beside it (48%), and stronger zones did no better. ' +
  'Use the zones to place stops and judge risk, not as a reason to trade on their own.';

export function zoneText(z) {
  const n = v => Number(v).toLocaleString('en-IN', {maximumFractionDigits: 2});
  return `${z.side === 'BUY' ? 'Buy zone' : 'Sell zone'} ${n(z.low)} to ${n(z.high)} · ${z.strength}` +
    (z.inside ? ' · price is inside it now' : ` · ${z.distance_pct > 0 ? '+' : ''}${z.distance_pct}% from the price`);
}
