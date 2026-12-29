import { renderDashboard } from "./factory-dashboard.js";
import { model, mapAxes, detailAxes } from "./factory-machines.js";
const { sin, cos, min, max, abs, round, floor } = Math,
  tau = 2 * Math.PI;
const vcanvas = (w, h) => {
  const a = document.createElement("canvas");
  a.width = round(w);
  a.height = round(h);
  return a;
};
const cfg = { light: 65, grid: true, aura: 85 };
const footprintsByKind = [
  [0, 0],
  [8, 6],
  [8, 4],
  [8, 4],
  [8, 4],
  [8, 6],
  [8, 6],
  [8, 6],
  [8, 4],
  [8, 6],
];
function node(tag, cls, label) {
  const el = document.createElement(tag);
  el.className = cls;
  if (label != null) el.textContent = label;
  if (tag === "button") el.type = "button";
  return el;
}
export function mountFactoryMap(root, project, openSettings, previous = {}) {
  root.classList.add("df-map");
  // All project labels below are assigned as text, never inserted into this static template.
  root.innerHTML = `<div class="mapwrap"><div class="mapbar" role="group" aria-label="Управление картой">
<div class="arrange">
<button type="button" class="map-control" data-action="keep-plan" aria-label="Сохранить расстановку и вид карты"><svg viewBox="0 0 24 24"><path d="M5 3h11l5 5v11q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM7 3v6h9V3M7 21v-8h10v8"/></svg><span>Сохранить</span></button>
<button type="button" class="map-control" data-action="my-plan" disabled>Моя схема</button>
<button type="button" class="map-control" data-action="restore-map" aria-label="Вернуть исходную схему">Исходная</button>
</div>
<div class="map-actions">
<button type="button" class="map-control" data-action="metrics" title="Показатели на карте" aria-label="Показатели на карте" aria-pressed="true"><svg viewBox="0 0 24 24"><path d="M4 20V12M10 20V4M16 20V8M22 20V15"/></svg></button>
<button type="button" class="map-control" data-action="dashboard" aria-pressed="true">Дашборды</button>
<div class="maplens">
<button type="button" class="map-control" data-action="lens-minus" aria-label="Отдалить карту">−</button>
<output data-action="lens-level" aria-label="Масштаб карты">100%</output>
<button type="button" class="map-control" data-action="lens-plus" aria-label="Приблизить карту">+</button>
<button type="button" class="map-control" data-action="lens-fit" aria-label="Показать всю карту"><svg viewBox="0 0 24 24"><path d="M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5M8 9h8v6H8z"/></svg></button>
</div>
<button type="button" class="map-control" data-action="expand" aria-label="На всё окно" title="На всё окно" aria-pressed="false"><svg viewBox="0 0 24 24"><path d="M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6"/></svg></button>
</div></div></div>
 <div class="detailtools" hidden><button type="button" class="back">← Общая карта</button><strong></strong><button type="button" class="cutaway">В разрезе</button><button type="button" class="settings">Настройки фазы</button></div>
<div class="df-layout">
 <div class="scene"><div class="hall"><canvas aria-label="Карта фабрики"></canvas><div class="hits"></div>
 <div class="df-hud"><div class="df-kpis"></div><div class="df-summaries"></div></div>
 <div class="notification" role="status"></div></div><div class="operations" hidden></div></div>
 <div class="phase-strip"></div><aside class="df-side" aria-label="Оперативная сводка"></aside>
 <section class="df-dashboard"></section></div>`;
  const q = (selector) =>
    root.querySelector(selector.startsWith("#") ? '[data-action="' + selector.slice(1) + '"]' : selector);
  const amber = getComputedStyle(root).getPropertyValue("--graphite-amber").trim();
  const cnv = q("canvas"),
    ctx = cnv.getContext("2d", { alpha: false });
  let stations = [],
    k = -1,
    section = true,
    time = 0,
    prev = 0,
    highlight = [],
    hovered = [],
    visible = true,
    disposed = false;
  let footprints = [],
    heights = [],
    scales = [],
    signature = "",
    lastFrame = "";
  let ratio = 1,
    w,
    h,
    panels = [],
    routes = [],
    compact = 0,
    timer,
    floorCanvas;
  const modelCache = new Map();
  function getModel(station, detail) {
    const key = station.id + ":" + detail;
    const signature = JSON.stringify([station.rows.map((r) => [r.slots, r.running]), detail && section]);
    const cached = modelCache.get(key);
    if (cached?.signature === signature) return cached.mesh;
    // Only the opened machine needs a full resolution picking buffer.
    if (detail) for (const id of modelCache.keys()) if (id.endsWith(":true")) modelCache.delete(id);
    const mesh = model(station, detail, section);
    modelCache.set(key, { signature, mesh });
    return mesh;
  }
  function axes() {
    const { cos: C, sin: S, pitch: H } = k < 0 ? mapAxes : detailAxes;
    return k < 0 ? [-C, S * H, S, C * H] : [C, S * H, -S, C * H];
  }
  const tile = 36;
  let origin = [0, 0];
  function floorPoint(u, v) {
    const [a, b, c, d] = axes();
    return [origin[0] + tile * (a * u + c * v), origin[1] + tile * (b * u + d * v)];
  }

  const bays = [
    [0, 1],
    [0, 2],
    [0, 3],
    [1, 3],
    [1, 2],
    [1, 1],
    [1, 0],
    [2, 0],
    [2, 1],
    [2, 2],
  ];
  let cells = [],
    layouts = { wide: null, slim: null };
  const layoutMode = () => (compact === 2 ? "slim" : "wide");
  const initialCells = () =>
    bays
      .slice(-stations.length)
      .map(([u, v], i) => (compact === 2 ? [12 * floor(i / 2), 16 * Math.ceil(i / 2)] : [-12 * u, 10 * v]));
  function bounds(xy) {
    const x0 = min(
      ...xy.map(
        ([x], i) => x - (footprints[i][0] ? footprints[i][0] * tile * 0.4 + footprints[i][1] * tile * 0.3 : 95),
      ),
    );
    const x1 = max(
      ...xy.map(
        ([x], i) => x + (footprints[i][0] ? footprints[i][0] * tile * 0.4 + footprints[i][1] * tile * 0.3 : 95),
      ),
    );
    const y0 = min(...xy.map(([, y], i) => y - heights[i]));
    const y1 = max(...xy.map(([, y], i) => y + labelOffset(i)));
    return [x0, y0, x1, y1];
  }
  function frame(xy) {
    const [x0, y0, x1, y1] = bounds(xy);
    const top = q(".df-kpis").offsetHeight;
    const bottom = q(".df-summaries").offsetHeight;
    const gap = (compact === 2 ? 32 : 46) + bottom;
    const W = x1 - x0 + 76,
      H = y1 - y0 + 32;
    const scale = max(W / hall.clientWidth, H / max(1, hall.clientHeight - gap - top));
    return { scale, cx: (x1 + x0) / 2, cy: (y1 + y0 + (gap - top) * scale) / 2 };
  }
  function grid() {
    const base = initialCells();
    cells = (layouts[layoutMode()] || base).map((p) => p.slice());
    origin = [0, 0];
    const { scale, cx, cy } = frame(base.map((p) => floorPoint(...p)));
    const W = hall.clientWidth * scale,
      H = hall.clientHeight * scale;
    origin = [W / 2 - cx, H / 2 - cy];
    return [W, H, cells.map((p) => floorPoint(...p))];
  }
  function fit() {
    const { scale, cx, cy } = frame(cells.map((p) => floorPoint(...p)));
    const z = min(1, w / hall.clientWidth / scale);
    setView({ z, x: 0.5 - (z * cx) / w, y: 0.5 - (z * cy) / h });
  }
  function labelOffset(i) {
    const [u, v] = footprints[i],
      a = mapAxes;
    return u ? tile * a.pitch * (a.sin * u + a.cos * v) * 0.5 + 13 * scales[i] + 9 : 52;
  }

  function platform(p) {
    const { m, x, y, s, index } = p,
      i = m.i;
    if (!i) return;
    const [W, D] = k < 0 ? footprints[index].map((u) => (u * tile) / s) : m.deck,
      hot = stations[index].running;
    const light = (cfg.aura / 100) * (0.92 + 0.08 * sin(time * 2.35)),
      tint = "#00ffce";
    const point = (u, v) => {
      const a = m.P([u + (i === 8 ? -39 : 0), v + m.depth / 2, 0]);
      return [x + (a[0] / m.scale - m.width / 2) * s * (k < 0 ? -1 : 1), y + (a[1] / m.scale - m.oy) * s];
    };
    const corners = (delta) =>
      [
        [-1, -1],
        [1, -1],
        [1, 1],
        [-1, 1],
      ].map(([u, v]) => point((W * 0.5 + delta) * u, (D * 0.5 + delta) * v));
    const poly = (a, c, z = 0) => {
      ctx.beginPath();
      for (let [x, y] of a) ctx.lineTo(x, y + z);
      ctx.closePath();
      ctx.fillStyle = c;
      ctx.fill();
    };
    const edge = corners(0),
      d = s * 13;
    ctx.save();
    ctx.shadowColor = "#090a0b";
    ctx.shadowBlur = 14 * ratio;
    ctx.shadowOffsetY = 6 * ratio;
    poly(edge, "#101112", d + 3 * s);
    ctx.shadowBlur = 0;
    ctx.shadowOffsetY = 0;
    for (let j of [1, 2]) {
      const a = edge[j],
        b = edge[(j + 1) % 4];
      poly([a, b, [b[0], b[1] + d], [a[0], a[1] + d]], j === 1 ? "#151617" : "#242628");
    }
    if (hot) {
      ctx.shadowColor = tint;
      ctx.shadowBlur = 27 * ratio * s * light;
      ctx.globalAlpha = light;
      poly(edge, tint, 6 * s);
      poly(edge, tint, 3 * s);
      ctx.shadowBlur = 0;
      ctx.globalAlpha = 1;
    } else poly(edge, "#55585a", 1.8 * s);
    // A steady amber rim distinguishes waiting from an executing station's pulsing glow.
    poly(edge, hot ? tint : stations[index].waiting ? amber : "#686b6d");
    poly(corners(-1.7), hot ? "#134441" : "#323436");
    const g = ctx.createRadialGradient(x, y, 0, x, y, W * s * 0.55);
    g.addColorStop(0, hot ? "#192b30" : "#4b4e50");
    g.addColorStop(0.64, hot ? "#194541" : "#3e4143");
    g.addColorStop(1, hot ? "#128e7d" : "#313335");
    poly(corners(-3.4), g);
    if (hot) {
      ctx.save();
      ctx.clip();
      ctx.fillStyle = tint;
      ctx.globalAlpha = light * 0.44;
      for (let u = -W * 0.5; u < W * 0.5; u += 8)
        for (let v = -D * 0.5; v < D * 0.5; v += 8) {
          const [X, Y] = point(u, v);
          ctx.fillRect(X, Y, 1.1 * s, 1.1 * s);
        }
      ctx.globalAlpha = light;
      ctx.lineWidth = 6 * s;
      ctx.strokeStyle = tint;
      ctx.shadowColor = tint;
      ctx.shadowBlur = 19 * ratio;
      ctx.stroke();
      ctx.restore();
    }
    ctx.restore();
  }
  function source(p) {
    const { m, x, y, s } = p;
    const a = m.P([0, 0, 0]),
      X = x + (a[0] / m.scale - m.width / 2) * s,
      Y = y + (a[1] / m.scale - m.oy) * s;
    const cy = Y - s * 78,
      radius = 51 * s;
    ctx.save();
    ctx.translate(X, cy);
    ctx.scale(radius, radius);
    if (k >= 0 && !stations[k].running) ctx.globalAlpha = 0.7;
    const g = ctx.createRadialGradient(-0.36, -0.45, 0.14, 0, 0, 1.12);
    g.addColorStop(0, "#2fffda");
    g.addColorStop(0.78, k >= 0 && highlight.includes(1) ? "#ffbf54" : "#00e9c2");
    g.addColorStop(1, "#00ae98");
    ctx.shadowColor = "#00ffd5";
    ctx.shadowBlur = (ratio * 21 * s * cfg.aura) / 100;
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(0, 0, 1, 0, tau);
    ctx.fill();
    ctx.shadowColor = "#eeffff";
    ctx.shadowBlur = ratio * 6 * s;
    ctx.fillStyle = "#f9ffff";
    ctx.beginPath();
    for (const [u, v] of [
      [0.11, -0.58],
      [-0.36, 0.1],
      [-0.07, 0.1],
      [-0.13, 0.58],
      [0.37, -0.13],
      [0.08, -0.13],
    ])
      ctx.lineTo(u, v);
    ctx.closePath();
    ctx.strokeStyle = "#fbffff";
    ctx.lineWidth = 0.055;
    ctx.lineJoin = "round";
    ctx.stroke();
    ctx.fill();
    ctx.restore();
    ctx.save();
    ctx.translate(X, Y);
    ctx.scale(s, s * 0.52);
    const glow = ctx.createRadialGradient(0, 0, 8, 0, 0, 100);
    glow.addColorStop(0, "#01fdd648");
    glow.addColorStop(1, "#00f6c200");
    ctx.fillStyle = glow;
    ctx.fillRect(-105, -105, 210, 210);
    let u = stations[p.index].running ? (time * 0.49) % 1 : 1;
    ctx.beginPath();
    ctx.arc(0, 0, 74 + u * 24, 0, tau);
    ctx.lineWidth = 1.6;
    ctx.strokeStyle = "#18ffce";
    ctx.globalAlpha = (1 - u) * 0.74;
    ctx.stroke();
    ctx.restore();
  }

  function setSize(Wd, Hd) {
    w = Wd;
    h = Hd;
    ratio = min(2.5, (hall.clientWidth / w) * 2, 4608 / max(w, h));
    cnv.width = round(w * ratio);
    cnv.height = round(h * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  }
  const dirs = [
    [1, 0],
    [0, 1],
    [-1, 0],
    [0, -1],
  ];
  const halfSize = (i) => (footprints[i][0] ? [footprints[i][0] / 2, footprints[i][1] / 2] : [2, 2]);
  function routesOnFloor() {
    const blocked = new Set(),
      used = new Set();
    // Compress empty stretches so routing costs depend on the machines, not their distance.
    const axes = [0, 1].map((axis) => {
      const values = new Set();
      cells.forEach((p, i) => {
        const reach = halfSize(i)[axis] + 2;
        for (let d = -reach; d <= reach; d++) values.add(p[axis] + d);
      });
      return [...values].sort((a, b) => a - b);
    });
    const [xs, ys] = axes;
    const points = cells.map(([u, v]) => [xs.indexOf(u), ys.indexOf(v)]);
    points.forEach(([u, v], i) => {
      const [a, b] = halfSize(i);
      for (let x = u - a; x <= u + a; x++) for (let y = v - b; y <= v + b; y++) blocked.add(x + "," + y);
    });
    const ports = (i) =>
      dirs.map(([du, dv], dir) => {
        const [x, y] = points[i],
          r = halfSize(i)[dir % 2];
        return { x: x + du * (r + 1), y: y + dv * (r + 1), dir };
      });
    function routeTo(i) {
      const ends = ports(i + 1),
        cost = new Map(),
        buckets = [];
      let best = Infinity,
        finish = null;
      function add(x, y, d, g, parent) {
        if (x < 0 || y < 0 || x >= xs.length || y >= ys.length) return;
        const key = x + "," + y + "," + d;
        if (g >= (cost.get(key) ?? Infinity) || blocked.has(x + "," + y)) return;
        const f = g + min(...ends.map((p) => abs(p.x - x) + abs(p.y - y)));
        if (f >= best) return;
        cost.set(key, g);
        (buckets[f] ??= []).push({ x, y, d, g, parent });
      }
      for (const p of ports(i)) add(p.x, p.y, p.dir, 0, null);
      for (let f = 0; f < buckets.length && f < best; f++) {
        const queue = buckets[f];
        while (queue?.length) {
          const a = queue.pop(),
            { x, y, d, g } = a;
          if (g > cost.get(x + "," + y + "," + d)) continue;
          for (const to of ends)
            if (x === to.x && y === to.y) {
              const score = g + ((d + 2) % 4 === to.dir ? 0 : 4);
              if (score < best) {
                best = score;
                finish = a;
              }
            }
          dirs.forEach(([du, dv], j) => {
            if ((d + 2) % 4 === j) return;
            const u = x + du,
              v = y + dv;
            add(u, v, j, g + 1 + (j === d ? 0 : 4) + (used.has(u + "," + v) ? 5 : 0), a);
          });
        }
      }
      const pts = [];
      for (let a = finish; a; a = a.parent) {
        used.add(a.x + "," + a.y);
        pts.push([xs[a.x], ys[a.y]]);
      }
      if (!pts.length) return null;
      const extend = (idx, p) => {
        const [u, v] = cells[idx],
          du = Math.sign(u - p[0]),
          dv = Math.sign(v - p[1]);
        return [p[0] + du * 1.35, p[1] + dv * 1.35];
      };
      pts.unshift(extend(i + 1, pts[0]));
      pts.push(extend(i, pts.at(-1)));
      const corners = pts
        .filter(
          (_, j) => !j || j === pts.length - 1 || (pts[j - 1][0] !== pts[j + 1][0] && pts[j - 1][1] !== pts[j + 1][1]),
        )
        .map((p) => floorPoint(...p));
      const route = new Path2D(),
        dist = [0];
      route.moveTo(...corners[0]);
      for (let n = 1; n < corners.length; n++) {
        const [x, y] = corners[n],
          [u, v] = corners[n - 1];
        dist.push(dist.at(-1) + Math.hypot(x - u, y - v));
        if (n === corners.length - 1) route.lineTo(x, y);
        else {
          const [a, b] = corners[n + 1],
            e = min(0.4, 14 / Math.hypot(u - x, v - y)),
            f = min(0.4, 14 / Math.hypot(a - x, b - y));
          route.lineTo(x + (u - x) * e, y + (v - y) * e);
          route.quadraticCurveTo(x, y, x + (a - x) * f, y + (b - y) * f);
        }
      }
      const length = dist.at(-1),
        point = (t) => {
          const d = (1 - t) * length;
          let j = 1;
          while (j < dist.length - 1 && dist[j] < d) j++;
          const r = (d - dist[j - 1]) / (dist[j] - dist[j - 1]);
          return corners[j].map((x, z) => corners[j - 1][z] * (1 - r) + x * r);
        };
      return { route, length, point };
    }
    return cells.slice(1).map((_, i) => routeTo(i));
  }
  function trackLayer(a, reuse) {
    if (!reuse) routes = routesOnFloor();

    a.save();
    a.lineJoin = "round";
    a.lineCap = "round";
    routes.forEach((road) => {
      if (!road) return;
      for (const [color, width, dash] of [
        ["#151617", 11],
        ["#919497", 6],
        ["#5f6366", 4],
      ]) {
        a.lineWidth = width;
        a.strokeStyle = color;
        a.setLineDash(dash || []);
        a.stroke(road.route);
      }
    });
    a.restore();
  }
  function floorLayer(reuse = false) {
    if (!floorCanvas || floorCanvas.width !== cnv.width || floorCanvas.height !== cnv.height)
      floorCanvas = vcanvas(w * ratio, h * ratio);
    const a = floorCanvas.getContext("2d");
    a.setTransform(ratio, 0, 0, ratio, 0, 0);
    const grad = a.createRadialGradient(w * 0.48, h * 0.5, 0, w * 0.5, h * 0.5, max(w, h) * 0.69);
    grad.addColorStop(0, "#36383a");
    grad.addColorStop(1, "#292b2d");
    a.fillStyle = grad;
    a.fillRect(0, 0, w + 1, h + 1);
    if (k < 0) viewMatrix(a);
    if (cfg.grid) {
      const [A, B, C, D] = axes();
      const [x0, y0] = k < 0 ? origin : [panels[0].x, panels[0].y];
      a.save();
      a.transform(A, B, C, D, x0, y0);
      // Only draw the portion of the floor under the camera.
      const inv = a.getTransform().inverse();
      const corners = [0, cnv.width].flatMap((x) => [0, cnv.height].map((y) => inv.transformPoint({ x, y })));
      const stride = k < 0 ? 2 ** max(0, Math.ceil(Math.log2(0.45 / lens().z))) : 1;
      const step = tile * (k < 0 ? stride : panels[0].s);
      for (const axis of ["x", "y"]) {
        const values = corners.map((p) => p[axis]);
        const across = corners.map((p) => (axis === "x" ? p.y : p.x));
        const start = min(...across),
          length = max(...across) - start;
        const line = (at, size) =>
          axis === "x" ? a.fillRect(at, start, size, length) : a.fillRect(start, at, length, size);
        const last = Math.ceil(max(...values) / step);
        for (let n = floor(min(...values) / step); n <= last; n++) {
          const major = n % 2 === 0,
            off = n * step;
          a.fillStyle = major ? "#202224db" : "#20222466";
          line(off - 0.8 * stride, 1.6 * stride);
          a.fillStyle = major ? "#ffffff0d" : "#ffffff05";
          line(off + 0.8 * stride, stride);
        }
      }
      a.restore();
    }
    for (let { x, y, s, m } of panels) {
      a.save();
      a.translate(x + s * 5, y + 5 * s);
      a.scale(s, s);
      a.transform(...axes(), 0, 0);
      let u = m.width * 0.46;
      const shadow = a.createRadialGradient(0, 0, 8, 0, 0, u * 1.35);
      shadow.addColorStop(0, "#070809c9");
      shadow.addColorStop(0.64, "#07080977");
      shadow.addColorStop(1, "#07080900");
      a.scale(1, 0.88);
      a.fillStyle = shadow;
      a.fillRect(-1.5 * u, -1.5 * u, 3 * u, 3 * u);
      a.restore();
    }
    if (k < 0) trackLayer(a, reuse);
    else routes = [];
  }
  function drawLights(p) {
    const { m, x, y, s } = p;
    for (let [u, v, z, col, r] of m.lights) {
      const pt = m.P([u, v, z]),
        X = x + (pt[0] / m.scale - m.width / 2) * s,
        Y = y + (pt[1] / m.scale - m.oy) * s,
        R = max(0.83, r * s * (k < 0 ? 1.7 : 1));
      const c = "#" + col.toString(16).padStart(6, "0");
      const g = ctx.createRadialGradient(X, Y, 0, X, Y, R * 3.4);
      g.addColorStop(0, c);
      g.addColorStop(0.35, c + "69");
      g.addColorStop(1, c + "00");
      ctx.globalAlpha = min(1, cfg.light / 68);
      ctx.fillStyle = g;
      ctx.fillRect(X - R * 3.5, Y - R * 3.5, R * 7, R * 7);
      ctx.globalAlpha = 1;
      ctx.fillStyle = c;
      ctx.fillRect(X - R * 0.5, Y - R * 0.5, R, R);
    }
  }
  function loads() {
    routes.forEach((road, slot) => {
      if (!road || !stations[slot + 1].running) return;
      const { length, route } = road;
      const glow = min(72, length * 0.51),
        pulse = 0.5 + 0.5 * sin(time * 3.1);
      ctx.save();
      ctx.lineCap = "round";
      ctx.shadowColor = "#00ffd5";
      ctx.shadowBlur = 14 * ratio;
      for (const [len, width, color] of [
        [glow, 10, "#00edc242"],
        [glow * 0.91, 7, "#01e9c2"],
        [glow * 0.72, 3, "#9bffed"],
      ]) {
        ctx.setLineDash([len, 100000]);
        ctx.lineWidth = width;
        ctx.strokeStyle = color;
        ctx.globalAlpha = 0.83 + 0.17 * pulse;
        ctx.stroke(route);
      }
      ctx.restore();
      if (stations[slot + 1].arrived != null && time - stations[slot + 1].arrived < 2) {
        const f = min(1, (time - stations[slot + 1].arrived) / 2);
        const [x, y] = road.point(f),
          c = "#38f8cf";
        ctx.save();
        ctx.translate(x, y);
        ctx.scale(panels[0].s, panels[0].s);
        ctx.globalAlpha = min(1, f * 10, (1 - f) * 10);
        ctx.shadowColor = c;
        ctx.shadowBlur = 9;
        ctx.fillStyle = c;
        ctx.beginPath();
        ctx.ellipse(0, -2, 15, 4, 0, 0, tau);
        ctx.fill();
        ctx.shadowBlur = 0;
        const face = (pts, col) => {
          ctx.beginPath();
          for (let [x, y] of pts) ctx.lineTo(x, y);
          ctx.closePath();
          ctx.fillStyle = col;
          ctx.fill();
        };
        face(
          [
            [-13, -5],
            [6, -1],
            [13, -6],
            [13, -13],
            [-6, -17],
            [-13, -12],
          ],
          "#566271",
        );
        face(
          [
            [-13, -5],
            [6, -1],
            [6, -8],
            [-13, -12],
          ],
          "#34404a",
        );
        face(
          [
            [-13, -12],
            [6, -8],
            [13, -13],
            [-6, -17],
          ],
          "#c5ced5",
        );
        face(
          [
            [-13, -8],
            [6, -4],
            [6, -6],
            [-13, -10],
          ],
          c,
        );
        face(
          [
            [-7, -11],
            [-3, -10],
            [4, -15],
            [0, -16],
          ],
          "#566271",
        );
        ctx.restore();
      }
    });
  }
  function mist(p) {
    const { m, x, y, s } = p;
    if (m.i !== 5 || !stations[p.index].rows.some((r) => r.key === "implementation" && r.running)) return;
    const [u, v] = m.P([97, -70, 116]);
    const X = x + (u / m.scale - m.width / 2) * s,
      Y = y + (v / m.scale - m.oy) * s;
    ctx.save();
    ctx.translate(X, Y);
    ctx.scale(s, s * 0.78);
    for (let j = 0; j < 20; j++) {
      const f = (time * 0.31 + j * 0.05) % 1,
        r = 8 + 14 * f;
      const dx = sin(j * 217) * 9 + 20 * f * f,
        dy = -f * 46 + cos(j * 18) * 3;
      const a = ctx.createRadialGradient(dx, dy, 0, dx, dy, r);
      a.addColorStop(0, "#e1f4ff");
      a.addColorStop(1, "#e1f4ff00");
      ctx.globalAlpha = 0.12 * Math.pow(1 - f, 0.72);
      ctx.fillStyle = a;
      ctx.fillRect(dx - r, dy - r, r * 2, r * 2);
    }
    ctx.restore();
  }
  function paint(reuse = false) {
    ctx.drawImage(floorCanvas, 0, 0, w, h);

    ctx.save();
    if (k < 0) {
      viewMatrix(ctx);
      loads();
    }
    for (const p of [...panels].sort((a, b) => a.y - b.y)) {
      const { m, x, y, s } = p;
      if (!reuse && (!p.painted || stations[p.index].running || k >= 0)) {
        m.update(time, highlight);
        p.painted = true;
      }
      platform(p);
      ctx.save();
      if (k < 0) {
        ctx.translate(2 * x, 0);
        ctx.scale(-1, 1);
      }
      ctx.drawImage(m.el, x - (m.width * s) / 2, y - m.oy * s, m.width * s, m.height * s);
      drawLights(p);
      mist(p);
      ctx.restore();
      if (m.i === 0) source(p);
    }
    ctx.restore();
  }

  const hall = q(".hall");
  let drag = null,
    skipClick = false;
  const neutral = () => ({ z: 1, x: 0, y: 0 });
  const views = { wide: neutral(), slim: neutral() },
    savedPlans = { wide: null, slim: null };
  // Save the world point under the centre so changing the aspect ratio
  // (including opening the dashboard) does not move a panned camera.
  function projectView(view) {
    const { z, cx, cy } = view;
    if (cx == null) return view;
    return { ...view, x: 0.5 - ((origin[0] + cx) * z) / w, y: 0.5 - ((origin[1] + cy) * z) / h };
  }
  const lens = () => projectView(views[layoutMode()]);
  let pendingFrame = 0,
    noteTimer = 0;
  function storageKey() {
    return "composer:factory-map:v1:" + JSON.stringify([project, stations.map((s) => s.id)]);
  }
  function restore() {
    let data;
    try {
      data = JSON.parse(localStorage.getItem(storageKey()));
    } catch {}
    for (const mode of ["wide", "slim"]) {
      const item = data?.[mode];
      const valid = isPlan(item?.cells);
      const view = validView(item?.view);
      savedPlans[mode] = valid ? { cells: item.cells, view } : null;
      layouts[mode] = valid ? item.cells : null;
      views[mode] = view;
    }
  }
  function notifyMap(message) {
    clearTimeout(noteTimer);
    q(".notification").textContent = message;
    noteTimer = setTimeout(() => (q(".notification").textContent = ""), 2400);
  }
  const clamp = (v, l, r) => min(r, max(l, v));
  function validView(v) {
    if (!v || ![v.z, v.x, v.y].every(Number.isFinite)) return neutral();
    if (max(abs(v.x), abs(v.y)) > 1e9) return neutral();
    const view = { z: clamp(v.z, minZoom, 3.2), x: v.x, y: v.y };
    if ([v.cx, v.cy].every((n) => Number.isFinite(n) && abs(n) < 1e11)) Object.assign(view, { cx: v.cx, cy: v.cy });
    return view;
  }
  const minZoom = 0.04;
  const isPlan = (a) =>
    Array.isArray(a) &&
    a.length === stations.length &&
    a.every((p) => Array.isArray(p) && p.length === 2 && p.every((n) => Number.isSafeInteger(n) && abs(n) < 1e9));
  function updateBar() {
    const key = layoutMode(),
      saved = savedPlans[key],
      v = lens();
    const changed = JSON.stringify(cells) !== JSON.stringify(saved?.cells ?? initialCells());
    const moved = ["z", "x", "y"].some((a) => abs(projectView(saved?.view ?? neutral())[a] - v[a]) > 0.0001);
    q("#keep-plan").dataset.dirty = String(changed || moved);
    q("#my-plan").disabled = !saved;
    q("#restore-map").disabled = !layouts[key] && v.z === 1 && v.x === 0 && v.y === 0;
    q("#lens-level").textContent = round(v.z * 100) + "%";
    q("#lens-minus").disabled = v.z <= minZoom;
    q("#lens-plus").disabled = v.z >= 3.2;
  }
  function viewMatrix(context) {
    const { z, x, y } = lens();
    context.transform(z, 0, 0, z, w * x, h * y);
  }
  function positionHits() {
    const { z, x, y } = lens(),
      hits = q(".hits");
    hits.style.transform = "translate(" + 100 * x + "%," + 100 * y + "%) scale(" + z + ")";
    hits.style.setProperty("--labelscale", min(1.65, clamp(z, 0.85, 1.18) / z));
    hall.classList.toggle("far", z < 0.92);
    updateBar();
  }
  function repaintView() {
    pendingFrame = 0;
    if (k >= 0) return;
    positionHits();
    floorLayer(true);
    paint(true);
  }
  function setView(view) {
    const { z, x, y } = validView(view);
    views[layoutMode()] =
      z === 1 && !x && !y
        ? neutral()
        : { z, x, y, cx: ((0.5 - x) * w) / z - origin[0], cy: ((0.5 - y) * h) / z - origin[1] };
    if (!pendingFrame) pendingFrame = requestAnimationFrame(repaintView);
  }
  function zoomAt(z, u = 0.5, v = 0.5) {
    const a = lens(),
      zoom = clamp(z, minZoom, 3.2),
      r = zoom / a.z;
    if (abs(zoom - a.z) < 0.00001) return;
    setView({ z: zoom, x: u - (u - a.x) * r, y: v - (v - a.y) * r });
  }
  function viewportPoint(e) {
    const b = cnv.getBoundingClientRect();
    return [(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height];
  }
  function localXY(e) {
    const [u, v] = viewportPoint(e),
      a = lens();
    return [((u - a.x) * w) / a.z, ((v - a.y) * h) / a.z];
  }
  hall.addEventListener(
    "wheel",
    (e) => {
      if (k >= 0 || drag || !e.deltaY || e.ctrlKey || e.metaKey) return;
      const dy = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? hall.clientHeight : 1);
      const z = clamp(lens().z * Math.exp(-clamp(dy, -200, 200) * 0.0019), minZoom, 3.2);
      if (z === lens().z) return;
      e.preventDefault();
      zoomAt(z, ...viewportPoint(e));
    },
    { passive: false },
  );
  function pinPlan() {
    const mode = layoutMode(),
      item = { cells: cells.map((p) => p.slice()), view: { ...lens() } };
    savedPlans[mode] = item;
    updateBar();
    try {
      localStorage.setItem(storageKey(), JSON.stringify(savedPlans));
      notifyMap("Схема и вид карты сохранены");
    } catch {
      notifyMap("Хранилище браузера недоступно. Схема сохранена до закрытия карты.");
    }
  }
  function applyPlan(item) {
    const mode = layoutMode();
    layouts[mode] =
      item && JSON.stringify(item.cells) !== JSON.stringify(initialCells()) ? item.cells.map((p) => p.slice()) : null;
    views[mode] = item ? { ...item.view } : neutral();
    render();
    notifyMap(item ? "Восстановлена моя схема" : "Восстановлена исходная схема");
  }
  const dashboard = q(".df-dashboard"),
    side = q(".df-side"),
    hud = q(".df-hud");
  const dashboards = { embedded: true, expanded: false, compact: false };
  const expanded = () => root.matches(":popover-open");
  const compactDashboard = () => dashboard.classList.contains("df-rail") && root.clientWidth < 740;
  const dashboardMode = () => expanded() ? "expanded" : compactDashboard() ? "compact" : "embedded";
  function syncDashboard() {
    const show = dashboards[dashboardMode()];
    dashboard.classList.toggle("compact", compactDashboard());
    side.hidden = dashboard.hidden = k >= 0 || !show;
    hud.hidden = k >= 0 || q("#metrics").getAttribute("aria-pressed") !== "true";
    q("#dashboard").setAttribute("aria-pressed", String(show));
  }
  function expand(on) {
    if (on) {
      root.setAttribute("popover", "manual");
      root.showPopover();
    } else {
      root.hidePopover();
      root.removeAttribute("popover");
    }
    q("#expand").setAttribute("aria-pressed", String(on));
    const label = on ? "Свернуть" : "На всё окно";
    q("#expand").setAttribute("aria-label", label);
    q("#expand").title = label;
    q("#expand").querySelector("path").setAttribute("d", on
      ? "M9 3v6H3m12-6v6h6M3 15h6v6m6 0v-6h6"
      : "M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6");
    syncDashboard();
    q("#expand").focus({ preventScroll: true });
  }
  function escape(event) {
    if (event.key !== "Escape") return;
    if (!dashboard.hidden && compactDashboard() && root.contains(event.target)) {
      event.preventDefault();
      event.stopPropagation();
      dashboards[dashboardMode()] = false;
      syncDashboard();
      q("#dashboard").focus({ preventScroll: true });
      return;
    }
    if (!expanded()) return;
    event.preventDefault();
    event.stopPropagation();
    if (drag) endDrag(true);
    else if (k >= 0) inspect(-1);
    else expand(false);
  }
  document.addEventListener("keydown", escape, true);
  q(".mapbar").addEventListener("click", (e) => {
    const id = e.target.closest("button")?.dataset.action;
    if (!id || drag || k >= 0) return;
    if (id === "keep-plan") pinPlan();
    if (id === "my-plan" && savedPlans[layoutMode()]) applyPlan(savedPlans[layoutMode()]);
    if (id === "restore-map") applyPlan(null);
    if (id === "lens-minus" || id === "lens-plus") zoomAt(lens().z * (id === "lens-plus" ? 1.2 : 1 / 1.2));
    if (id === "lens-fit") fit();
    if (id === "expand") expand(!expanded());
    if (id === "metrics") {
      q("#metrics").setAttribute("aria-pressed", String(hud.hidden));
      render();
    }
    if (id === "dashboard") {
      const mode = dashboardMode();
      dashboards[mode] = !dashboards[mode];
      syncDashboard();
      if (!dashboard.hidden && compactDashboard()) dashboard.focus({ preventScroll: true });
    }
  });
  function startPan(e) {
    e.preventDefault();
    drag = { pan: true, id: e.pointerId, el: hall, cx: e.clientX, cy: e.clientY, view: { ...lens() }, moved: false };
    hall.setPointerCapture(e.pointerId);
    hall.classList.add("panning");
  }
  function panTo(e, d) {
    const rect = cnv.getBoundingClientRect();
    setView({
      z: d.view.z,
      x: d.view.x + (e.clientX - d.cx) / rect.width,
      y: d.view.y + (e.clientY - d.cy) / rect.height,
    });
  }

  function floorDelta(x, y) {
    const [a, b, c, d] = axes(),
      det = (a * d - b * c) * tile;
    return [(d * x - c * y) / det, (a * y - b * x) / det];
  }
  function freeCell(idx, u, v, plan = cells) {
    const [x, y] = floorPoint(u, v),
      [a, b] = halfSize(idx);
    return plan.every(([otherU, otherV], j) => {
      if (j === idx) return true;
      const [m, n] = halfSize(j);
      if (abs(u - otherU) < a + m + 2 && abs(v - otherV) < b + n + 2) return false;
      const [X, Y] = floorPoint(otherU, otherV);
      const sep = abs(x - X);
      if (sep < 140 && abs(y + labelOffset(idx) - Y - labelOffset(j)) < (46 * w) / hall.clientWidth) return false;
      if (sep < 115 && abs(y - Y) < (y > Y ? heights[idx] + labelOffset(j) : heights[j] + labelOffset(idx)) + 18)
        return false;
      return true;
    });
  }
  function aim(i, u, v, plan) {
    const [x, y] = floorPoint(u, v);
    let best = Infinity,
      cell = null;
    for (let a = round(u) - 5; a <= round(u) + 5; a++)
      for (let b = round(v) - 5; b <= round(v) + 5; b++) {
        const [X, Y] = floorPoint(a, b),
          score = (x - X) ** 2 + (y - Y) ** 2;
        if (score < best && freeCell(i, a, b, plan)) {
          best = score;
          cell = [a, b];
        }
      }
    return cell;
  }
  function showPlan(plan) {
    const changed = plan.flatMap(([u, v], i) => (u !== cells[i][0] || v !== cells[i][1] ? [i] : []));
    if (!changed.length) return;
    const before = cells;
    cells = plan;
    const next = routesOnFloor();
    if (next.some((r) => !r)) {
      cells = before;
      return;
    }
    routes = next;
    for (const i of changed) {
      const [x, y] = floorPoint(...cells[i]),
        p = panels[i],
        el = q('.room[data-room="' + i + '"]');
      el.style.left = (x / w) * 100 + "%";
      el.style.top = parseFloat(el.style.top) + ((y - p.y) / h) * 100 + "%";
      p.x = x;
      p.y = y;
    }
    floorLayer(true);
    paint(true);
  }
  function dragPlan(d, u, v) {
    const copy = d.plan.slice(),
      [x, y] = floorPoint(u, v);
    const j = copy.findIndex(([a, b], n) => {
      const [X, Y] = floorPoint(a, b);
      return n !== d.i && ((x - X) / 98) ** 2 + ((y - Y) / 61) ** 2 < 1;
    });
    if (j >= 0) {
      const proposal = copy.slice();
      proposal[d.i] = copy[j];
      proposal[j] = copy[d.i];
      if ([d.i, j].every((n) => freeCell(n, ...proposal[n], proposal))) {
        hall.classList.add("exchange");
        showPlan(proposal);
        return;
      }
    }
    hall.classList.remove("exchange");
    const cell = aim(d.i, u, v, copy);
    if (cell) {
      copy[d.i] = cell;
      showPlan(copy);
    }
  }
  function remember() {
    const mode = layoutMode();
    layouts[mode] = JSON.stringify(cells) === JSON.stringify(initialCells()) ? null : cells.map((p) => p.slice());
    updateBar();
  }
  let edgeFrame = 0;
  function followEdge() {
    edgeFrame = 0;
    if (!drag || drag.pan || !drag.pointer) return;
    const rect = hall.getBoundingClientRect();
    const { clientX, clientY } = drag.pointer;
    const shift = (p, lo, hi) => clamp((lo + 36 - p) / 36, 0, 1) - clamp((p - hi + 36) / 36, 0, 1);
    const dx = shift(clientX, rect.left, rect.right),
      dy = shift(clientY, rect.top, rect.bottom);
    if (!dx && !dy) return;
    const a = lens();
    setView({ z: a.z, x: a.x + (dx * 7) / rect.width, y: a.y + (dy * 7) / rect.height });
    moveStation(drag, drag.pointer);
    edgeFrame = requestAnimationFrame(followEdge);
  }
  function moveStation(d, e) {
    const [x, y] = localXY(e),
      [u, v] = floorDelta(x - d.x, y - d.y);
    dragPlan(d, d.from[0] + u, d.from[1] + v);
  }
  function endDrag(cancel) {
    cancelAnimationFrame(edgeFrame);
    edgeFrame = 0;
    if (!drag) return;
    const { el, id, moved, plan, pan, view } = drag;
    drag = null;
    if (deferred) {
      const latest = deferred;
      deferred = null;
      queueMicrotask(() => {
        if (!disposed) update(latest);
      });
    }
    if (pan) {
      hall.classList.remove("panning");
      if (el.hasPointerCapture(id)) el.releasePointerCapture(id);
      if (cancel) setView(view);
      skipClick = true;

      return;
    }
    if (el.hasPointerCapture(id)) el.releasePointerCapture(id);
    hall.classList.remove("moving", "exchange");
    el.classList.remove("held");
    if (!moved) return;
    skipClick = true;
    if (cancel) {
      showPlan(plan);
      setView(view);
    } else remember();
  }
  hall.addEventListener("pointerdown", (e) => {
    skipClick = false;
    if (k >= 0 || !e.isPrimary || ![0, 1].includes(e.button) || drag || e.target.closest(".df-hud button")) return;
    if (e.button === 1 || e.shiftKey) {
      startPan(e);
      return;
    }
    const [x, y] = localXY(e);
    let el = e.target.closest(".room");
    if (!el) {
      const found = panels.find(({ x: X, y: Y, index }) => {
        const [u, v] = floorDelta(x - X, y - Y),
          [a, b] = halfSize(index);
        return abs(u) <= a && abs(v) <= b;
      });
      if (!found) {
        startPan(e);
        return;
      }
      el = q('.room[data-room="' + found.index + '"]');
    }
    const i = +el.dataset.room;
    drag = {
      i,
      el,
      id: e.pointerId,
      x,
      y,
      cx: e.clientX,
      cy: e.clientY,
      view: { ...lens() },
      from: cells[i],
      plan: cells.slice(),
      moved: false,
    };
    el.setPointerCapture(e.pointerId);
  });
  hall.addEventListener("pointermove", (e) => {
    if (!drag || drag.id !== e.pointerId) return;
    const d = drag;
    if (!d.moved) {
      if (Math.hypot(e.clientX - d.cx, e.clientY - d.cy) < 5) return;
      d.moved = true;
      if (!d.pan) {
        hall.classList.add("moving");
        d.el.classList.add("held");
      }
    }
    if (d.pan) {
      panTo(e, d);
      return;
    }
    d.pointer = e;
    moveStation(d, e);
    if (!edgeFrame) edgeFrame = requestAnimationFrame(followEdge);
  });
  for (const name of ["pointerup", "pointercancel", "lostpointercapture"])
    hall.addEventListener(name, (e) => {
      if (drag?.id === e.pointerId) endDrag(name !== "pointerup");
    });
  hall.addEventListener(
    "click",
    (e) => {
      if (skipClick && e.detail) {
        skipClick = false;
        e.stopPropagation();
        e.preventDefault();
      }
    },
    true,
  );
  hall.addEventListener("keydown", (e) => {
    if (k >= 0) return;
    if (e.key === "Escape") {
      endDrag(true);
      return;
    }
    const el = e.target.closest(".room"),
      d = { ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] }[e.key];
    if (!el || !d || drag) return;
    e.preventDefault();
    const i = +el.dataset.room,
      [a, b] = cells[i],
      u = a + d[0],
      v = b + d[1];
    if (freeCell(i, u, v)) {
      const plan = cells.slice();
      plan[i] = [u, v];
      showPlan(plan);
      remember();
    }
  });

  function overview() {
    compact = hall.clientWidth < 580 ? 2 : 0;
    const meshes = stations.map((st) => getModel(st, false));
    footprints = stations.map((st) => footprintsByKind[st.kind]);
    heights = stations.map((st) => [134, 114, 97, 96, 98, 126, 108, 155, 90, 207][st.kind]);
    scales = meshes.map((m, i) =>
      m.i === 0 ? 0.98 : min(1.11, ...m.deck.map((size, j) => (footprints[i][j] * tile) / size)),
    );
    const [W, H, locations] = grid();
    setSize(W, H);
    q(".hits").replaceChildren();
    locations.forEach(([x, y], i) => {
      const m = meshes[i],
        s = scales[i],
        st = stations[i];
      panels.push({ x, y, m, s, index: i });
      const bottom = y + labelOffset(i),
        top = y - (m.i === 0 ? 122 : m.i === 9 ? 185 : m.i === 7 ? 146 : 100) * s;
      const bounds = m.i === 0 ? 172 : 235;
      const shift =
        compact === 2 ? (i % 2 && i < stations.length - 1 ? 53 : 0) : [0, -20, -20, 0, -8, 8, -49, -20, -30, -24][m.i];
      const room = node("button", "room");
      room.dataset.room = i;
      room.dataset.station = st.id;
      Object.assign(room.style, {
        left: (x / w) * 100 + "%",
        top: ((top + bottom) / 2 / h) * 100 + "%",
        width: (bounds * 100) / w + "%",
        height: ((bottom - top) * 100) / h + "%",
      });
      room.style.setProperty("--dx", (shift / bounds) * 100 + "%");
      const sign = node("span", "sign");
      sign.append(node("strong", "", st.title));
      room.dataset.status = st.running ? "running" : st.waiting ? "waiting" : "idle";
      const active = st.rows.filter((row) => row.running).map((row) => row.activity || row.label);
      const status = st.running ? active.join(" · ") || "В работе" : st.waiting ? "Ожидает решения" : "";
      if (status) sign.append(node("small", "", status));
      room.setAttribute("aria-label", [st.title, status].filter(Boolean).join(" · "));
      room.append(sign);
      room.addEventListener("click", () => inspect(i));
      q(".hits").append(room);
    });
    positionHits();
  }
  function inspect(index) {
    clearTimeout(noteTimer);
    q(".notification").textContent = "";
    k = index;
    render();
    if (k >= 0) q(".back").focus({ preventScroll: true });
  }
  function mark(indices, slots) {
    if (highlight.join() === slots.join() && hovered.join() === indices.join()) return;
    highlight = slots;
    hovered = indices;
    q(".operations")
      .querySelectorAll(".operation")
      .forEach((button, j) => button.classList.toggle("inspecting", indices.includes(j)));
    paint();
  }
  function clearMark() {
    if (k >= 0) mark([], []);
  }
  function componentAt(event) {
    const [u, v] = viewportPoint(event),
      { x, y, s, m } = panels[0];
    const a = (u * w - x) / s,
      b = (v * h - y) / s;
    if (m.i === 0 && Math.hypot(a, b + 78) < 51) return 1;
    return m.pick((a + m.width / 2) * m.scale, (b + m.oy) * m.scale);
  }
  function inspectMachine(event) {
    if (k < 0) return;
    const slot = componentAt(event),
      rows = stations[k].rows;
    const matches = rows.flatMap((row, index) => (row.slots.includes(slot) ? [index] : []));
    if (!matches.length) {
      clearMark();
      return;
    }
    // Review shares equipment. Hovering a row always identifies its complete pair.
    mark(matches, matches.length === 1 ? rows[matches[0]].slots : [slot]);
  }
  cnv.addEventListener("pointermove", inspectMachine);
  cnv.addEventListener("pointerleave", clearMark);
  cnv.addEventListener("click", inspectMachine);
  function details() {
    const station = stations[k],
      m = getModel(station, true);
    setSize(820, 520);
    const s = min(3.12, 730 / m.width, 462 / m.height);
    panels = [{ x: 410, y: 252 + s * (m.oy - m.height / 2), m, s, index: k }];
    q(".hits").replaceChildren();
    q(".hits").style.transform = "";
    q(".detailtools strong").textContent = [station.title, ...station.tasks.map((n) => "#" + n)].join(" · ");
    q(".settings").hidden = station.id === "commit";
    q(".cutaway").hidden = station.id !== "build";
    q(".cutaway").setAttribute("aria-pressed", String(section));
    const side = q(".operations");
    side.dataset.stationId = station.id;
    side.replaceChildren(node("h4", "", "Этапы " + station.title));
    if (!station.rows.length) side.append(node("p", "", "Нет включённых этапов"));
    station.rows.forEach((row, j) => {
      const b = node("button", "operation", row.label);
      b.dataset.operation = row.key;
      if (row.detail) b.title = row.detail;
      if (row.running || row.waiting) {
        b.dataset.status = row.running ? "running" : "waiting";
        b.append(node("small", "", row.running ? row.activity || "В работе" : "Ожидание"));
      }
      const focus = () => mark([j], row.slots);
      for (const name of ["pointerenter", "focus", "click"]) b.addEventListener(name, focus);
      for (const name of ["pointerleave", "blur"]) b.addEventListener(name, clearMark);
      side.append(b);
    });
  }
  q(".back").onclick = () => inspect(-1);
  q(".settings").onclick = () => {
    if (expanded()) expand(false);
    openSettings(stations[k].id);
  };
  q(".cutaway").onclick = () => {
    section = !section;
    render();
  };
  root.addEventListener("keydown", (event) => {
    if (k >= 0 && event.key === "Escape") {
      event.preventDefault();
      inspect(-1);
    }
  });
  function tick(now) {
    if (!visible || root.hidden || !root.isConnected) return;
    if (now - prev >= (k < 0 ? 65 : 46)) {
      time += min(0.14, (now - prev) / 1000);
      paint();
      prev = now;
    }
    timer = requestAnimationFrame(tick);
  }
  let deferred = null;
  function render() {
    cancelAnimationFrame(timer);
    cancelAnimationFrame(pendingFrame);
    pendingFrame = 0;
    if (disposed || root.hidden || !root.isConnected || !root.clientWidth || !stations.length) return;
    if (drag) return;
    panels = [];
    highlight = [];
    hovered = [];
    q(".operations").hidden = q(".detailtools").hidden = k < 0;
    q(".mapwrap").hidden = k >= 0;
    q(".scene").classList.toggle("detail", k >= 0);
    q(".phase-strip").replaceChildren(
      ...stations.map((st, i) => {
        const b = node("button", "", st.title);
        b.setAttribute("aria-pressed", String(k === i));
        b.onclick = () => inspect(i);
        return b;
      }),
    );
    q(".phase-strip").hidden = k < 0;
    syncDashboard();
    if (k < 0) overview();
    else details();
    floorLayer();
    paint();
    prev = performance.now();
    if (
      visible &&
      !window.matchMedia("(prefers-reduced-motion: reduce)").matches &&
      (k < 0 ? stations.some((s) => s.running) : stations[k].running)
    )
      timer = requestAnimationFrame(tick);
  }
  function update(next, data) {
    if (data) {
      root.dataset.intake = data.board?.runtime.status ?? "";
      dashboard.classList.toggle("df-rail", !data.board);
      dashboard.setAttribute("aria-label", data.board ? "Дашборды фабрики" : "Дашборды задачи");
      dashboard.tabIndex = data.board ? -1 : 0;
      renderDashboard({ dashboard, side, hud }, next, data, inspect);
    }
    if (drag) {
      deferred = next;
      return;
    }
    const frame = JSON.stringify(next);
    if (frame === lastFrame) return;
    const activeId = lastFrame ? stations[k]?.id : previous.phase;
    const key = next.map((s) => s.id).join(",");
    next.forEach((station, i) => {
      const prior = stations.find((s) => s.id === station.id);
      if (station.running && prior?.running) station.arrived = prior.arrived;
      const from = stations.find((s) => s.id === next[i - 1]?.id);
      if (from && station.activeRuns.some((id) => from.activeRuns.includes(id))) station.arrived = time;
    });
    stations = next;
    lastFrame = frame;
    k = stations.findIndex((s) => s.id === activeId);
    if (key !== signature) {
      signature = key;
      modelCache.clear();
      restore();
      if (previous.signature === key) {
        Object.assign(layouts, previous.layouts);
        Object.assign(views, previous.views);
        section = previous.section;
      }
      delete previous.signature;
    }
    render();
  }
  let oldSize = "";
  const resize = new ResizeObserver(() => {
    const size = [hall.clientWidth, hall.clientHeight].join(":");
    if (hall.clientWidth && size !== oldSize && !drag) {
      oldSize = size;
      render();
    }
  });
  resize.observe(hall);
  const observer = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    if (visible) render();
    else cancelAnimationFrame(timer);
  });
  observer.observe(root);
  return {
    update,
    destroy() {
      Object.assign(previous, { phase: stations[k]?.id, signature, layouts, views, section });
      disposed = true;
      cancelAnimationFrame(edgeFrame);
      document.removeEventListener("keydown", escape, true);
      if (expanded()) expand(false);
      cancelAnimationFrame(timer);
      cancelAnimationFrame(pendingFrame);
      clearTimeout(noteTimer);
      resize.disconnect();
      observer.disconnect();
      modelCache.clear();
      root.replaceChildren();
    },
  };
}
