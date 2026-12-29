// Orthographic industrial models. The same depth test identifies the surface under the pointer.
const { sin, cos, PI, max, min, abs, sqrt, floor, round } = Math,
  tau = PI * 2;
const times = (n, f) => {
  for (let i = 0; i < n; i++) f(i);
};

const mat = {
  W: 0xeff1f4,
  S: 0xb7bdca,
  B: 0x606b7e,
  D: 0x3c404b,
  K: 0x191b23,
  L: 0x727887,
  A: 0xc69e5b,
  O: 0xb97650,
  R: 0xbb5547,
  T: 0x14e4be,
  F: 0x606472,
};
const { W, S, B, D, K, L, A, O, T, F } = mat;
const raster = (el, scale, originX, originY, axes, detail) => {
  const g = el.getContext("2d"),
    w = el.width,
    h = el.height,
    n = w * h;
  const img = g.createImageData(w, h),
    pixels = new Uint32Array(img.data.buffer),
    depth = new Float32Array(n),
    shadow = new Float32Array(n);
  // Copy IDs along with the static colour and depth buffers before drawing moving parts.
  const ids = detail ? new Uint16Array(n) : null,
    background = detail ? new Uint16Array(n) : null;
  let owner = 0;
  const base = new Uint32Array(n),
    fixed = new Float32Array(n);
  const dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const unit = (a) => {
    let l = sqrt(dot(a, a)) || 1;
    return a.map((v) => v / l);
  };
  const diff = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const sun = unit([-0.38, -0.31, 1]);
  const { cos: C, sin: S, pitch: H } = axes,
    Z = sqrt(1 - H * H);
  const cam = [S * Z, C * Z, H],
    horiz = [C, -S, 0],
    up = cross(horiz, cam),
    half = unit(cam.map((v, i) => v + sun[i]));
  let live = false;
  function project(a) {
    return [(originX + dot(a, horiz)) * scale, (originY - dot(a, up)) * scale, dot(a, cam)];
  }
  const lightview = (a) => [
    (originX + a[0] + a[2] * 0.38) * scale,
    (originY * 0.72 + a[1] + a[2] * 0.31) * scale,
    a[2],
  ];
  function tri(a, b, c, zbuf, color) {
    let x0 = max(0, Math.ceil(min(a[0], b[0], c[0]))),
      x1 = min(w - 1, floor(max(a[0], b[0], c[0]))),
      y0 = max(0, Math.ceil(min(a[1], b[1], c[1]))),
      y1 = min(h - 1, floor(max(a[1], b[1], c[1])));
    if (x0 > x1 || y0 > y1) return;
    const bx = b[0] - a[0],
      by = b[1] - a[1],
      cx = c[0] - a[0],
      cy = c[1] - a[1],
      det = bx * cy - cx * by;
    if (abs(det) < 0.00001) return;
    const dx = cy / det,
      dy = -cx / det,
      ex = -by / det,
      ey = bx / det;
    const bz = b[2] - a[2],
      cz = c[2] - a[2];
    for (let y = y0; y <= y1; y++) {
      let t = (x0 - a[0]) * dx + (y - a[1]) * dy,
        u = (x0 - a[0]) * ex + (y - a[1]) * ey,
        p = y * w + x0;
      for (let x = x0; x <= x1; x++, p++, t += dx, u += ex) {
        if (t < -0.00001 || u < -0.00001 || t + u > 1.00001) continue;
        const z = a[2] + t * bz + u * cz;
        if (z >= zbuf[p]) {
          zbuf[p] = z;
          if (color) {
            pixels[p] = color;
            if (ids) ids[p] = owner;
          }
        }
      }
    }
  }
  const rgb = (r, g, b) => 0xff000000 | min(255, r) | (min(255, g) << 8) | (min(255, b) << 16);
  function face(v, col, normal) {
    const u = normal || unit(cross(diff(v[1], v[0]), diff(v[2], v[0])));
    if (!live) {
      const ps = v.map(lightview);
      for (let j = 2; j < v.length; j++) tri(ps[0], ps[j - 1], ps[j], shadow, 0);
    }
    if (dot(u, cam) < -0.001) return;
    const l = 0.52 + 0.57 * max(0, dot(u, sun)) + 0.22 * max(0, u[1]) + 0.11 * max(0, u[2]) + 0.06 * max(0, -u[0]);
    const shine = col === T ? 0 : (col === S ? 70 : 18) * Math.pow(max(0, dot(u, half)), 28);
    const a = col === T || col === 0xffbf50 ? 1.26 : l;
    const color = rgb((col >> 16) * a + shine, ((col >> 8) & 255) * a + shine, (col & 255) * a + shine + 3);
    const ps = v.map(project);
    for (let j = 2; j < v.length; j++) tri(ps[0], ps[j - 1], ps[j], depth, color);
  }
  function box(x, y, z, dx, dy, dz, c) {
    let a = x - dx / 2,
      b = x + dx / 2,
      j = y - dy / 2,
      k = y + dy / 2,
      t = z + dz;
    face(
      [
        [a, j, t],
        [b, j, t],
        [b, k, t],
        [a, k, t],
      ],
      c,
      [0, 0, 1],
    );
    face(
      [
        [a, k, z],
        [a, k, t],
        [b, k, t],
        [b, k, z],
      ],
      c,
      [0, 1, 0],
    );
    face(
      [
        [b, j, z],
        [b, k, z],
        [b, k, t],
        [b, j, t],
      ],
      c,
      [1, 0, 0],
    );
  }
  function rod(a, b, r, c, segments = 8, r2 = r, capped = true) {
    const axis = unit(diff(b, a)),
      u = unit(cross(axis, abs(axis[2]) > 0.94 ? [0, 1, 0] : [0, 0, 1])),
      v = cross(axis, u);
    let p = [],
      s = [];
    for (let i = 0; i < segments; i++) {
      const t = (i * tau) / segments,
        m = cos(t),
        n = sin(t),
        q = [u[0] * m + v[0] * n, u[1] * m + v[1] * n, u[2] * m + v[2] * n];
      p.push([a[0] + r * q[0], a[1] + r * q[1], a[2] + r * q[2]]);
      s.push([b[0] + r2 * q[0], b[1] + r2 * q[1], b[2] + r2 * q[2]]);
    }
    for (let i = 0; i < segments; i++) {
      const j = (i + 1) % segments;
      face([p[i], p[j], s[j], s[i]], c);
    }
    if (capped) face(dot(axis, cam) > 0 ? s : p, c, dot(axis, cam) > 0 ? axis : axis.map((v) => -v));
  }
  function bake() {
    const ring = Array.from({ length: 14 }, (_, j) => {
      const a = 2.4 * j,
        d = scale * (0.9 + j * 0.44);
      return [round(cos(a) * d) + w * round(sin(a) * d), d / scale];
    });
    const samples = [0, 1, -1, w, -w, w + 1, -w - 1, w - 1, 1 - w];
    for (let i = 0; i < n; i++) {
      if (depth[i] < -500) continue;
      const x = i % w,
        y = floor(i / w),
        dx = x / scale - originX,
        dy = originY - y / scale,
        z = depth[i];
      const X = horiz[0] * dx + up[0] * dy + cam[0] * z,
        Y = horiz[1] * dx + up[1] * dy + cam[1] * z,
        Z = up[2] * dy + cam[2] * z;
      const s = round((originX + X + 0.38 * Z) * scale) + w * round((originY * 0.72 + Y + 0.31 * Z) * scale);
      let count = 0,
        occ = 0;
      for (let j = 0; j < 9; j++) if (shadow[s + samples[j]] > Z + 1.6) count++;
      for (let j = 0; j < 14; j++) {
        const [offset, dist] = ring[j],
          delta = depth[i + offset] - z;
        if (delta > dist * 1.6 && delta < 23) occ += min(1, (delta - dist) * 0.33);
      }
      const val = pixels[i],
        noise = Math.sin(i * 12.23) * 0.014,
        f = max(0.32, 1 - count * 0.034 - occ * 0.044 + noise);
      pixels[i] = rgb((val & 255) * f, ((val >> 8) & 255) * f, ((val >> 16) & 255) * f);
    }
    base.set(pixels);
    fixed.set(depth);
    if (ids) background.set(ids);
    live = true;
  }
  depth.fill(-999);
  shadow.fill(-999);
  return {
    face,
    box,
    rod,
    project,
    bake,
    tag(slot) {
      owner = slot + 1;
    },
    pick(x, y) {
      if (!ids || x < 0 || y < 0 || x >= w || y >= h) return -1;
      const index = floor(y) * w + floor(x);
      if (ids[index]) return ids[index] - 1;
      // Give the thin rails of the lattice towers a small touch tolerance.
      for (let d = 1; d <= scale * 4; d++)
        for (const p of [index + d, index - d, index + w * d, index - w * d]) if (ids[p]) return ids[p] - 1;
      return -1;
    },
    start() {
      pixels.set(base);
      depth.set(fixed);
      if (ids) ids.set(background);
    },
    show(highlight) {
      if (ids && highlight?.length) {
        const mask = new Set(highlight.map((slot) => slot + 1));
        for (let p = 0; p < n; p++)
          if (ids[p] && mask.has(ids[p])) {
            const val = pixels[p],
              edge =
                ids[p] !== ids[p - 2] ||
                ids[p] !== ids[p + 2] ||
                ids[p] !== ids[p - w * 2] ||
                ids[p] !== ids[p + w * 2];
            pixels[p] = edge
              ? 0xff94dfff
              : rgb((val & 255) * 0.7 + 80, ((val >> 8) & 255) * 0.68 + 62, ((val >> 16) & 255) * 0.55 + 18);
          }
      }
      g.putImageData(img, 0, 0);
    },
  };
};

const geometry = [
  [395, 248, 152],
  [470, 318, 174],
  [401, 241, 141],
  [400, 246, 142],
  [330, 230, 136],
  [406, 301, 174],
  [375, 240, 136],
  [336, 298, 199],
  [302, 202, 128],
  [277, 292, 211],
];

export const mapAxes = { cos: 0.8, sin: 0.6, pitch: 0.513 },
  detailAxes = { cos: 0.9363291776, sin: 0.3511234416, pitch: 0.57236 };

const dims = [
  [0, 0],
  [344, 292],
  [366, 160],
  [327, 176],
  [300, 143],
  [330, 253],
  [320, 214],
  [268, 174],
  [270, 116],
  [243, 153],
];

const vcanvas = (w, h) => {
  const a = document.createElement("canvas");
  a.width = round(w);
  a.height = round(h);
  return a;
};
export function model(station, detail, section) {
  const i = station.kind,
    axes = detail ? detailAxes : mapAxes;
  const slots = new Set(station.rows.flatMap((row) => row.slots));
  const powered = new Set(station.rows.filter((row) => row.running).flatMap((row) => row.slots));
  const extra = [...slots].filter((n) => n >= 10);
  const [baseW, baseD] = dims[i],
    cols = max(1, floor(baseW / 48));
  const depth = i === 0 ? 0 : Math.ceil(extra.length / cols) * 53;
  const deck = [baseW, baseD + depth];
  const [cw, ch, cy] = geometry[i],
    width = cw + Math.ceil(depth * axes.sin),
    height = ch + Math.ceil(depth * axes.pitch);
  const oy = cy + (height - ch) / 2;
  const scale = detail ? min(3.2, 1100 / width) : 1.6;
  const el = vcanvas(width * scale, height * scale);
  const dx = i === 8 ? 39 : 0;
  const {
    face,
    box: b,
    rod: r,
    bake,
    start,
    show,
    project: P,
    tag,
    pick,
  } = raster(
    el,
    scale,
    width / 2 + axes.cos * dx + (axes.sin * depth) / 2,
    oy + axes.pitch * (dx * axes.sin - (axes.cos * depth) / 2),
    axes,
    detail,
  );
  const tube = (x, y, z, rad, h, c, n = 18) => r([x, y, z], [x, y, z + h], rad, c, n);
  const axis = (x, y, z, rad, l, c, n = 24) => r([x - l / 2, y, z], [x + l / 2, y, z], rad, c, n);
  const on = (a) => powered.has(a),
    c = (a) => (on(a) ? T : L);
  const lights = [],
    dyn = [];
  let t = 0,
    current = -1;
  function use(slot) {
    current = slot;
    tag(slot);
    return slots.has(slot);
  }
  function animate(draw) {
    dyn.push({ slot: current, draw });
  }
  const lamp = (x, y, z, col = T, size = 2, wave = 0) => lights.push([x, y, z, col, size, wave]);
  const flat = (x, y, w, d) => {
    b(x, y, 0, w, d, 1.3, D);
    b(x, y, 1.3, w - 1, d - 1, 0.8, F);
  };
  function cabinet(x, y, w, d, h, a, col = W) {
    b(x, y, 1, w, d, 3, K);
    b(x, y, 4, w, d, h - 4, col);
    const fy = y + d / 2;
    b(x, fy + 0.12, 5, w - 2, 0.4, h - 7, S);
    b(x + w * 0.29, fy + 0.55, h * 0.44, 1, 0.65, 6, K);
    times(5, (j) => b(x - w * 0.1, fy + 0.5, 8 + j * 1.35, w * 0.52, 0.5, 0.5, D));
    b(x, fy + 0.6, h - 6, w * 0.44, 0.6, 2, c(a));
  }
  function screen(x, y, z, a) {
    b(x, y, 1, 11, 9, 2, D);
    b(x, y, 2, 2, 2, z, S);
    b(x, y, z, 14, 2, 10, K);
    b(x, y + 1.2, z + 1, 12, 0.3, 8, 0x235267);
    times(3, (j) => b(x - 2, y + 1.5, z + 2 + j * 2, 5 + j, 0.3, 0.8, j === 2 ? c(a) : S));
    b(x, y + 2, z - 2, 15, 7, 1, L);
  }
  function rail(x1, x2, y, z) {
    const n = Math.ceil((x2 - x1) / 15);
    times(n + 1, (j) => b(x1 + ((x2 - x1) * j) / n, y, z, 1, 1, 12, A));
    for (let h of [6, 12]) b((x1 + x2) / 2, y, z + h, x2 - x1, 1, 1, A);
  }
  function bed(x, y, l, d, z) {
    for (const a of [-1, 1]) {
      b(x, y + a * d * 0.5, z - 5, l, 2.4, 6, B);
      for (const j of [-0.44, 0, 0.44]) b(x + j * l, y + a * d * 0.45, 0, 3, 3, z - 3, L);
    }
    times(floor(l / 4), (j) => {
      const p = x - l / 2 + 2 + 4 * j;
      r([p, y - d / 2, z], [p, y + d / 2, z], 1.55, S, 8);
    });
  }
  function carriage(x, y, z, w = 23) {
    b(x, y, z, w + 2, 20, 2, K);
    b(x, y, z + 2, w, 18, 8, S);
    times(3, (j) => b(x - w * 0.37 + j * w * 0.37, y, z + 10, 1.6, 18, 0.8, L));
    b(x, y + 9.2, z + 4, 7, 0.6, 3, W);
  }
  function tower(x, y, z, a) {
    tube(x, y, z, 0.95, 11, K, 7);
    [mat.R, A, 0x1eaa8e].forEach((col, j) => tube(x, y, z + 11 + j * 2.7, 1.95, 2.5, on(a) && j === 2 ? T : col, 8));
    if (on(a)) lamp(x, y, z + 17, T, 2.6);
  }
  const zone = (x, y, w, d) => {
    for (const a of [-1, 1]) {
      b(x, y + (a * d) / 2, 0.08, w, 1.05, 0.15, 0x93824c);
      b(x + (a * w) / 2, y, 0.08, 1.05, d, 0.15, 0x93824c);
    }
  };
  function girder(x, y, z, h, col) {
    b(x, y, z, 5, 7, h, col);
    for (let dx of [-3, 3]) b(x + dx, y, z, 1.2, 9, h, col);
  }
  function pad(x, y, w, d, a) {
    flat(x, y, w, d);
    b(x, y, 2, w - 5, d - 5, 0.65, 0x484c57);
    for (const s of [-1, 1]) {
      b(x, y + d * 0.5 * s, 1.3, w, 1.8, 1.8, on(a) ? T : L);
      b(x + w * 0.5 * s, y, 1.3, 1.8, d, 1.8, on(a) ? T : L);
      b(x + s * (w / 2 - 7), y + d / 2, 1.5, 9, 2, 1.7, on(a) ? T : S);
      if (on(a)) lamp(x + s * w * 0.39, y + d / 2, 2, T, 2.1);
    }
  }
  function cable(x, y, X, Y, a) {
    r([x, y, 0.9], [X, Y, 0.9], 2.65, D, 6);
    r([x, y, 2], [X, Y, 2], 1.15, c(a), 6);
    if (on(a))
      animate(() => {
        const u = (t * 0.77) % 1;
        lamp(x + (X - x) * u, y + (Y - y) * u, 3, T, 1.8);
      });
  }
  function judge(x, y, a) {
    pad(x, y, 68, 61, a);
    tube(x, y, 3, 22, 6, K, 30);
    tube(x, y, 9, 21, 2.5, S, 30);
    tube(x, y, 11.5, 19, 1, D, 32);
    tube(x, y, 12.5, 13, 6, S, 24);
    tube(x, y, 18.5, 8, 2, B);
    tube(x, y, 20.5, 5, 1.5, K);
    if (i === 5) {
      tube(x, y, 18, 13, 14, S, 28);
      tube(x, y, 32, 13.4, 1, W, 28);
      tube(x, y, 33, 11.8, 0.4, D, 28);
      for (let z of [22, 28]) tube(x, y, z, 13.3, 1, W, 28);
    }
    for (let h of [-26, 26]) {
      girder(x + h, y, 3, 49, W);
      b(x + h, y + 4, 6, 2, 2, 42, L);
      b(x + h, y, 3, 9, 26, 6, L);
      b(x + h, y, 46, 9, 13, 5, B);
    }
    b(x, y, 51, 61, 13, 8, W);
    b(x, y + 6.6, 53, 43, 1, 3, K);
    b(x, y + 7, 54, 34, 1, 1, c(a));
    tower(x - 24, y, 59, a);
    animate(() => {
      const d = on(a) ? 15 * sin(t * 2) : 0;
      b(x + d, y, 46, 12, 16, 5, B);
      tube(x + d, y, 40, 4.7, 6, K);
      tube(x + d, y, 39, 3, 1, c(a));
      if (on(a)) {
        const z = i === 5 && abs(d) < 13 ? 34 : abs(d) < 6 ? 22.5 : abs(d) < 13 ? 19 : 13;
        for (let j of [-9, 9]) r([x + d, y, 39], [x + d, y + j, z], 0.45, T, 5);
        b(x + d, y, z, 1, 20, 1, T);
        lamp(x + d, y + 5, z + 1, T, 3.8);
      }
    });
  }
  function display(x, y, a) {
    pad(x, y, 60, 35, a);
    for (let d of [-18, 18]) b(x + d, y, 2, 3, 6, 31, S);
    b(x, y, 16, 59, 5, 41, D);
    b(x, y + 2.7, 18, 55, 1, 37, 0x133756);
    for (let m of [-1, 1])
      for (let n of [-1, 1]) {
        let u = x + m * 15,
          z = 36 + n * 10;
        b(u, y + 3.4, z - 5, 17, 0.6, 10, 0x6ab7dc);
        b(u, y + 3.8, z - 4, 15, 0.5, 8, 0x1a5270);
        b(u - 2, y + 4.4, z + 1, 8, 0.35, 1, W);
        b(u - 3, y + 4.4, z - 2, 6, 0.35, 1, S);
        b(u, y + 3.5, 31, 1, 0.6, 10, W);
      }
    b(x, y + 3.5, 45, 14, 0.6, 1, W);
    b(x, y + 3.5, 25, 14, 0.6, 1, W);
    b(x, y + 7, 15, 37, 12, 2, K);
    times(4, (m) => b(x, y + 4 + 2 * m, 17, 29, 0.9, 0.4, L));
    if (on(a))
      animate(() => {
        let f = t * 1.25;
        lamp(x + 15 * max(-1, min(1, 1.6 * cos(f))), y + 4, 36 + 10 * max(-1, min(1, 1.6 * sin(f))), T, 3.2);
      });
  }
  function scan(x, y, a) {
    pad(x, y, 53, 47, a);
    bed(x, y, 48, 25, 12);
    for (let d of [-15, 15]) {
      b(x, y + d, 2, 6, 5, 39, B);
      b(x, y + d, 15, 8, 6, 4, S);
    }
    b(x, y, 39, 8, 36, 5, S);
    b(x, y, 35, 9, 14, 4, K);
    b(x, y, 34, 6, 12, 1, c(a));
    animate(() => {
      carriage(x + (on(a) ? 11 * sin(t * 1.7) : 0), y, 14, 19);
      if (on(a)) {
        b(x, y, 25, 1, 21, 1, T);
        lamp(x, y + 3, 26, T, 3);
      }
    });
  }
  if (i === 0) {
    use(1);
    tube(0, 0, -12, 71, 7, 0x15161b, 64);
    tube(0, 0, -5, 74, 3, 0x485059, 64);
    tube(0, 0, -2, 74, 2, T, 64);
    tube(0, 0, 0, 72, 5, 0x1d2126, 64);
    tube(0, 0, 5, 63, 2, 0x3f454a, 64);
    tube(0, 0, 7, 62, 4, 0x25282e, 64);
    tube(0, 0, 11, 45, 2, 0x197e78, 64);
    tube(0, 0, 13, 44, 1, K, 64);
    for (let m = 0; m < 48; m++) {
      let f = (tau * m) / 48;
      r([53 * cos(f), 53 * sin(f), 11.5], [58 * cos(f), 58 * sin(f), 11.5], 0.7, m % 4 ? L : T, 4);
    }
    if (!detail) {
      const nodes = [...slots].filter((slot) => slot !== 1);
      nodes.forEach((slot, n) => {
        use(slot);
        const angle = ((n + 0.5) * PI) / nodes.length - 0.58;
        const x = 75 * cos(angle),
          y = 75 * sin(angle);
        pad(x, y, 15, 14, slot);
        cabinet(x, y, 11, 10, 12, slot);
        tube(x, y, 12, 1.4, 6, c(slot), 6);
        if (on(slot)) animate(() => lamp(x, y, 18, T, 3 + sin(t * 3)));
      });
    } else {
      if (use(0)) {
        pad(-128, -35, 50, 45, 0);
        cabinet(-128, -35, 31, 28, 40, 0);
        for (let d of [-1, 1]) {
          tube(-128 + d * 9, -35, 40, 1.3, 25 + d * 6, L);
          tube(-128 + d * 9, -35, 64 + d * 6, 1.6, 4, c(0));
        }
      }
      if (use(2)) scan(-106, 58, 2);
      if (use(3)) {
        pad(105, 60, 55, 61, 3);
        bed(105, 60, 54, 30, 13);
        for (let d of [-20, 20]) b(105, d + 60, 2, 9, 7, 45, S);
        b(105, 60, 46, 16, 47, 6, D);
        animate(() => {
          let z = on(3) ? 26 + 5 * (1 + sin(t * 2.7)) : 35;
          carriage(105, 60, 15, 26);
          b(105, 60, z, 31, 24, 4, W);
          tube(105, 60, z + 4, 4, 43 - z, S);
        });
      }
      if (use(4)) {
        pad(122, -41, 45, 45, 4);
        cabinet(122, -41, 26, 20, 43, 4, B);
        tower(125, -41, 43, 4);
        screen(138, -21, 19, 4);
      }
      for (let [a, x, y] of [
        [0, -120, -35],
        [2, -106, 58],
        [3, 105, 60],
        [4, 122, -41],
      ])
        if (use(a)) cable(0, 0, x, y, a);
    }
  }
  if (i === 1) {
    for (let j = 0; j < 3; j++) {
      const X = (j - 1) * 110,
        y = -95,
        a = [0, 2, 3][j];
      if (!use(a)) continue;
      pad(X, y, 94, 58, a);
      for (let m = 0; m < 4; m++) {
        const x = X - 30 + m * 20;
        b(x, y, 3, 19.5, 34, 51, 0x8e99a7);
        b(x, y, 54, 19.5, 34, 1.5, F);
        for (let d of [-9, 9]) b(x + d, y + 17.3, 4, 1, 1, 49, L);
        times(11, (p) => {
          b(x, y + 17.3, 5 + p * 4, 16.5, 0.7, 3.4, 0x202731);
          b(x - 3, y + 18, 6 + p * 4, 7, 0.4, 0.7, D);
          if ((m + p + j) % 4 === 0) b(x + 5, y + 18, 6 + p * 4, 1.6, 0.6, 1, 0x49778b);
        });
        b(x, y + 18, 51, 16, 1, 1.4, on(a) ? T : 0x70869b);
        for (let dx of [-7, 6]) r([x + dx, y, 55], [x + dx + 2, y, 63], 1, dx === 6 ? B : L, 6);
        if (on(a))
          animate(() => {
            times(11, (p) => {
              const u = (p + 2 * m - t * 7 + 140000) % 14;
              if (u < 3.6) {
                b(x + 5, y + 18, 6 + 4 * p, 2.4, 1, 1.8, T);
                lamp(x + 5, y + 18, 7 + 4 * p, T, 3.45 - 0.75 * u);
              }
              if (sin(p * 107 + m * 71 + floor(t * 5) * 3) > 0.55) b(x - 5, y + 18, 6 + 4 * p, 2, 1, 1.6, 0x8be6ff);
            });
            lamp(x, y, 65, 0x6dbbff, 1.1 + 1.1 * sin(t * 4 - m));
          });
      }
      for (let d of [-6, 6]) b(X, y + d, 63, 82, 1.5, 3, S);
      times(14, (m) => b(X - 39 + m * 6, y, 63, 1, 12, 1, L));
      for (let d of [-3, 0, 3]) b(X, y + d, 64, 82, 2, 1.4, d === 0 ? [0x63b4da, 0xc39739, 0x77aca1][j] : B);
      cable(X, y + 29, X, -25, a);
      if (slots.has(4)) {
        cable(X, -25, 0, -25, a);
        cable(0, -25, 0, 66, a);
      }
    }

    if (use(1)) judge(-110, 33, 1);
    if (use(6)) display(0, 0, 6);
    if (use(8)) {
      pad(-110, -27, 76, 43, 8);
      for (let j = 0; j < 3; j++) {
        const x = -132 + 22 * j;
        cabinet(x, -27, 20, 27, 32, 8, S);
        for (let n = 0; n < 4; n++) {
          b(x, -13, 7 + n * 6, 16, 1.3, 4, K);
          b(x - 4, -12, 9 + n * 6, 5, 0.9, 1.2, c(8));
        }
        if (on(8)) animate(() => lamp(x - 4, -12, 9 + 6 * floor((t * 3 + j) % 4), T, 2.4));
      }
    }

    for (let d of [-20, 20]) if (use(d < 0 ? 5 : 9)) pad(110 + d, 0, 33, 45, d < 0 ? 5 : 9);
    for (let d of [-20, 20]) {
      if (!use(d < 0 ? 5 : 9)) continue;
      cabinet(110 + d, 0, 24, 30, 40, d < 0 ? 5 : 9, B);
      for (let h = 12; h < 36; h += 4) b(110 + d, 16, h, 15, 1, 2, K);
    }
    for (let d of [-20, 20])
      if (use(d < 0 ? 5 : 9) && on(d < 0 ? 5 : 9))
        animate(() => lamp(110 + d, 17, 13 + 4 * floor(3 + 2.95 * sin(t * 3 + d)), T, 3.2));

    if (use(1)) {
      cable(-74, 33, -42, 33, 1);
      cable(-42, 33, -42, 97, 1);
      cable(-42, 97, -33, 97, 1);
    }
    if (use(4)) {
      pad(0, 97, 74, 67, 4);
      tube(0, 97, 3, 29, 6, K, 36);
      for (let m = 0; m < 4; m++) {
        tube(0, 97, 9 + 8 * m, 25, 5.8, S, 36);
        tube(0, 97, 15 + 8 * m, 23, 2, D, 32);
      }
      tube(0, 97, 41, 20, 3, B, 34);
      tube(0, 97, 44, 12, 2, K);
      animate(() => {
        for (let j = 0; j < 4; j++) {
          const f = j * PI * 0.5 + (on(4) ? t * 1.7 : 0);
          tube(16 * cos(f), 97 + 16 * sin(f), 44, 2.6, 3, c(4));
          if (on(4)) lamp(16 * cos(f), 97 + 16 * sin(f), 47, T, 2.6);
        }
      });
    }
    if (use(7)) {
      cable(36, 97, 66, 97, 7);
      pad(110, 97, 94, 76, 7);
      for (let d of [-1, 0, 1]) {
        for (let h of [-6, 6]) r([92, 97 + h, 7], [147, 97 + h + d * 27, 7], 1.65, S, 8);
        b(147, 97 + d * 27, 3, 6, 17, 5, B);
      }
      tube(88, 97, 3, 12, 6, L);
      tube(88, 97, 9, 7, 3, A);
      animate(() => {
        const d = on(7) ? max(-1, min(1, 1.4 * sin(t * 1.6))) : 0;
        r([88, 97, 12], [143, 97 + 26 * d, 12], 3.7, on(7) ? T : O, 8);
        if (on(7)) lamp(144, 97 + 26 * d, 13, T, 3.6);
      });
      screen(76, 72, 24, 7);
    }
  }
  if (i === 2) {
    use(0);
    const x = -19;
    pad(x, 0, 162, 136, 0);
    for (let u of [-66, 66]) for (let v of [-52, 52]) b(x + u, v, 2, 9, 10, 19, L);
    b(x, 0, 19, 152, 125, 7, S);
    b(x, 0, 26, 145, 116, 2, 0x285983);
    for (let m = -7; m <= 7; m++) b(x + 10 * m, 0, 28, 0.5, 110, 0.3, 0x4487c5);
    for (let m = -5; m <= 5; m++) b(x, 10 * m, 28, 140, 0.5, 0.3, 0x4487c5);
    for (let v of [-56, 56]) b(x, v, 28, 141, 1, 0.6, 0x98cff0);
    for (let u of [-70, 70]) b(x + u, 0, 28, 1, 112, 0.6, 0x98cff0);
    for (let v of [-61, 61]) {
      b(x, v, 26, 152, 4, 4, K);
      b(x, v, 30, 151, 1.5, 2, S);
      times(31, (m) => b(x - 75 + m * 5, v, 32, 0.7, 2, 0.7, W));
    }
    const lines = [
      [-60, -12],
      [-60, 12],
      [-34, 12],
      [-34, -12],
      [-60, -12],
      [-60, 0],
      [-13, 0],
      [-13, -34],
      [10, -34],
      [10, -46],
      [57, -46],
      [57, -23],
      [10, -23],
      [10, -34],
      [-13, -34],
      [-13, 0],
      [10, 0],
      [10, -11],
      [57, -11],
      [57, 11],
      [10, 11],
      [10, 0],
      [-13, 0],
      [-13, 34],
      [10, 34],
      [10, 23],
      [57, 23],
      [57, 46],
      [10, 46],
      [10, 34],
    ];
    const line = (u, v, U, V, col, w, z) =>
      b(x + (u + U) / 2, (v + V) / 2, z, abs(u - U) + w, abs(v - V) + w, 0.35, col);
    let length = 0,
      path = [];
    for (let j = 1; j < lines.length; j++) {
      const [u, v] = lines[j - 1],
        [U, V] = lines[j],
        l = abs(u - U) + abs(v - V);
      line(u, v, U, V, 0x93d2fa, 1.25, 28.5);
      path.push([u, v, U, V, length, l]);
      length += l;
    }
    for (const [u, v] of [
      [-54, -4],
      [17, -38],
      [17, -4],
      [17, 30],
    ]) {
      for (let j = 0; j < 3; j++)
        b(x + u + (u < 0 ? 6 : 14) - j, v + j * 4, 28.7, (u < 0 ? 13 : 28) - 2 * j, 1.4, 0.4, j ? 0x9acaee : W);
    }
    animate(() => {
      const d = on(0) ? (t * 83) % length : length;
      let X = x + 63,
        Y = -48;
      if (on(0))
        for (let [u, v, U, V, start, l] of path) {
          if (start > d) break;
          const f = min(1, (d - start) / l);
          X = x + u + (U - u) * f;
          Y = v + (V - v) * f;
          line(u, v, X - x, Y, W, 2, 29);
        }
      for (let v of [-61, 61]) {
        b(X, v, 31, 17, 9, 8, B);
        b(X, v, 39, 12, 9, 6, S);
      }
      b(X, 0, 44, 5, 129, 5, S);
      b(X - 2, 0, 49, 1, 126, 1, K);
      b(X, Y, 38, 12, 13, 16, B);
      b(X, Y, 54, 10, 11, 3, W);
      tube(X, Y, 30, 2, 9, K);
      if (on(0)) lamp(X, Y + 1, 31, T, 3.8);
    });

    if (use(1)) {
      display(-143, -25, 1);
      cable(-112, -25, -100, -25, 1);
    }
    if (use(2)) {
      cable(62, 8, 90, 8, 2);
      judge(124, 8, 2);
      cabinet(126, -46, 45, 20, 28, 2, W);
    }
  }
  if (i === 3) {
    use(0);
    for (let j = 0; j < 2; j++) {
      const X = j ? 20 : -91;
      pad(X, 0, 101, 150, 0);
      for (let p = 0; p < 3; p++) {
        let y = (p - 1) * 49;
        for (let d of [-30, 30]) {
          b(X + d, y, 3, 8, 21, 3, D);
          b(X + d, y, 6, 3, 4, 15, S);
          r([X + d, y - 9, 6], [X + d, y, 21], 1, L);
        }
        axis(X, y, 22, 2, 90, S);
        const panel = () => {
          const f = on(0) ? 0.45 + 0.23 * sin(t * 0.94 + p * 0.39) : 0.48;
          const P = (u, v, z) => [X + u, y + v * cos(f) + z * sin(f), 23 - v * sin(f) + z * cos(f)];
          for (let m = 0; m < 3; m++) {
            const l = -47 + 32 * m,
              h = l + 30;
            face([P(l, -20, 0), P(h, -20, 0), P(h, 20, 0), P(l, 20, 0)], 0x8795a7);
            face(
              [P(l + 1, -19, 0.3), P(h - 1, -19, 0.3), P(h - 1, 19, 0.3), P(l + 1, 19, 0.3)],
              p % 2 ? 0x50627b : 0x5e7188,
            );
            for (let d = -18; d < 20; d += 6) r(P(l, d, 0.5), P(h, d, 0.5), 0.38, S, 4);
            for (let d = 0; d <= 30; d += 6) r(P(l + d, -20, 0.5), P(l + d, 20, 0.5), 0.34, S, 4);
            for (let v of [-20, 20]) r(P(l, v, 0), P(h, v, 0), 1.1, W, 5);
            if (on(0)) r(P(l, 19, 0.8), P(h, 19, 0.8), 0.9, T, 5);
          }
          if (on(0)) lamp(...P(40 * sin(t + p), 19, 1), T, 3.8);
        };
        if (on(0)) animate(panel);
        else panel();
      }
    }
    if (use(1)) judge(118, -36, 1);
    if (use(3)) {
      cabinet(118, 40, 38, 33, 49, 3);
      tower(129, 40, 49, 3);
      screen(98, 66, 23, 3);
    }
  }
  if (i === 4) {
    if (use(0)) display(-105, -8, 0);
    if (use(1)) judge(110, -10, 1);
    use(2);
    pad(0, 0, 124, 122, 2);
    for (let j = 0; j < 3; j++) {
      let x = (j - 1) * 39;
      cabinet(x, -24, 36, 45, 46, 2, W);
      times(8, (m) => b(x - 15 + m * 4, 1, 7, 2, 6, 36, S));
      for (let d of [-11, 0, 11]) {
        tube(x + d, -24, 46, 3, 23, K, 9);
        times(7, (m) => tube(x + d, -24, 48 + 3 * m, 4.4, 1.4, S, 8));
        tube(x + d, -24, 69, 2, 4, c(2));
      }
      for (let d of [-7, 7]) {
        tube(x + d, 30, 3, 6, 4, L);
        tube(x + d, 30, 7, 5, 28, W);
        times(8, (m) => tube(x + d, 30, 8 + m * 3.4, 6, 1, B, 8));
        tube(x + d, 30, 35, 3.8, 5, S);
      }
      if (on(2))
        animate(() => {
          const f = (t * 1.1 + j / 3) % 1;
          lamp(x, -24, 75, T, 2 + 1.6 * sin(f * tau));
          if (f < 0.6) lamp(x + 7, 30, 40, T, 3.5);
          b(x, 3, 6 + f * 35, 34, 2, 1.3, T);
        });
    }
    for (let d of [-11, 0, 11]) axis(d, -24, 74, 1.1, 81, S, 6);
  }
  if (i === 5) {
    use(0);
    const cut = detail && section,
      ox = -16,
      oy = -25,
      live = on(0);
    const polar = (radius, z, a) => [ox + radius * cos(a), oy + radius * sin(a), z];
    function shell(z, Z, r0, r1, color, open = cut) {
      const start = open ? 2.36 : 0,
        end = open ? 6.32 : tau;
      const n = 64;
      times(n, (j) => {
        const a = start + ((end - start) * j) / n,
          h = start + ((end - start) * (j + 1)) / n;
        const quad = (w) => [polar(r0 - w, z, a), polar(r0 - w, z, h), polar(r1 - w, Z, h), polar(r1 - w, Z, a)];
        const p = quad(0);
        face(p, color);
        if (open) {
          const u = quad(min(2.4, r1 * 0.4, r0 * 0.4));
          face([...u].reverse(), 0x48576a);
          if (!j) face([u[0], p[0], p[3], u[3]], W);
          if (j === n - 1) face([p[1], u[1], u[2], p[2]], W);
        }
      });
    }
    function line(points, a, tint, rad = 2.7) {
      let len = 0;
      const path = [];
      for (let j = 1; j < points.length; j++) {
        const u = points[j - 1],
          v = points[j],
          d = Math.hypot(...u.map((p, n) => p - v[n]));
        r(u, v, rad, tint, 12);
        path.push([u, v, len, d]);
        len += d;
        if (j > 1) tube(u[0], u[1], u[2] - rad, rad, rad * 2, tint, 12);
      }
      if (on(a))
        animate(() => {
          for (let j = 0; j < 2; j++) {
            let f = ((t * 0.46 + j / 2) % 1) * len;
            for (const [u, v, start, d] of path)
              if (f >= start && f < start + d) {
                const p = u.map((x, q) => x + ((v[q] - x) * (f - start)) / d);
                lamp(...p, T, 2.7);
              }
          }
        });
    }
    cabinet(-119, -45, 42, 30, 44, 0);
    tower(-120, -45, 44, 0);
    pad(-116, 15, 68, 51, 0);
    for (let m of [-1, 1]) {
      const x = -116 + m * 15;
      tube(x, 15, 3, 12, 6, D);
      tube(x, 15, 9, 10, 3, S);
      tube(x, 15, 12, 9, 17, B);
      times(12, (j) => tube(x + 9 * cos((tau * j) / 12), 15 + 9 * sin((tau * j) / 12), 13, 0.72, 14, S, 5));
      tube(x, 15, 29, 10, 2, L);
      tube(x, 15, 31, 9, 1, K);
      animate(() => {
        for (let j = 0; j < 5; j++) {
          const a = (tau * j) / 5 + (on(0) ? t * 3 : 0);
          r([x, 15, 32], [x + 7 * cos(a), 15 + 7 * sin(a), 32], 1.2, c(0), 5, 2);
        }
        tube(x, 15, 32, 2.4, 1.9, S);
      });
      line(
        [
          [x, 16, 10],
          [x, 31, 10],
          [x, 31, 18],
          [x + 6, 31, 18],
          [x + 6, 31, 4],
        ],
        0,
        S,
        2,
      );
    }
    line(
      [
        [-101, 15, 10],
        [-78, 15, 10],
        [-78, -25, 10],
        [-55, -25, 10],
      ],
      0,
      B,
      3.8,
    );

    tube(ox, oy, 0, 57, 4, D, 64);
    tube(ox, oy, 4, 55, 2, live ? T : L, 64);
    tube(ox, oy, 6, 52, 5, F, 64);
    tube(ox, oy, 11, 48, 3, K, 64);
    tube(ox, oy, 14, 45, 2, 0x546779, 64);
    tube(20, -4, 15, 4, 3, L, 14);
    tube(20, -4, 18, 3, 0.6, S, 12);
    if (cut) {
      tube(ox, oy, 16, 32, 6, D, 52);
      tube(ox, oy, 22, 29, 3, S, 48);
      tube(ox, oy, 25, 24, 3, live ? T : B, 48);
      tube(ox, oy, 28, 21, 5, K, 48);
      for (let j = 0; j < 18; j++) {
        const a = (tau * j) / 18,
          p = polar(18, 33, a);
        tube(...p, 2.45, 34, j % 2 ? S : B, 9);
        tube(p[0], p[1], 37, 2.62, 22, live ? 0x2296b0 : 0x365877, 9);
      }
      tube(ox, oy, 67, 23, 3, S, 48);
      tube(ox, oy, 70, 23, 2, live ? T : B, 48);
      tube(ox, oy, 72, 21, 3, D, 48);
      tube(ox, oy, 75, 18, 3, S, 40);
      for (let j = -2; j <= 2; j++) {
        tube(ox + j * 6, oy, 78, 2, 11 - abs(j), B);
        tube(ox + j * 6, oy, 87 - abs(j), 2.6, 2, A);
      }
      for (let s of [-1, 1]) {
        line(
          [
            [ox + s * 15, oy, 61],
            [ox + s * 30, oy, 61],
            [ox + s * 35, oy, 56],
            [ox + s * 35, oy, 30],
            [ox + s * 42, oy, 30],
          ],
          0,
          S,
          3.6,
        );
        tube(ox + s * 35, oy, 43, 4.7, 2.5, D);
      }
      if (live)
        animate(() => {
          for (let j = 0; j < 7; j++) {
            const a = (tau * j) / 18,
              z = 38 + 20 * ((t * 0.58 + j * 0.12) % 1);
            const p = polar(19, z, a);
            tube(...p, 2.5, 3, T, 8);
            lamp(...p, 0x68f7ff, 2.8);
          }
        });
    }
    shell(16, 71, 45, 45, 0xc0cbd3);
    for (let z of [18, 32, 46, 60]) shell(z, z + 1, 45.34, 45.34, 0x8e9da8);
    shell(65, 70, 45.4, 45.4, B);
    shell(70, 73, 46, 46, D);
    shell(73, 75.2, 46, 46, live ? T : L);
    for (let m = 0; m < 16; m++) {
      const a = (m * PI) / 32,
        h = ((m + 1) * PI) / 32;
      shell(75.2 + 32 * sin(a), 75.2 + 32 * sin(h), 45 * cos(a), 45 * cos(h), W);
    }
    tube(ox, oy, 107, 6, 1.7, F);
    for (let j = 0; j < 32; j++) {
      const a = (tau * j) / 32,
        h = (tau * (j + 1)) / 32;
      if (cut && a < 2.36) continue;
      r(polar(45.2, 18, a), polar(45.2, 64, a), 0.42, 0x889aad, 5);
      r(polar(45, 63, a), polar(49, 63, a), 1, L, 5);
      r(polar(48, 63, a), polar(48, 63, h), 1.6, L, 5);
      r(polar(49, 63, a), polar(49, 70, a), 0.65, A, 5);
      r(polar(49, 70, a), polar(49, 70, h), 0.65, A, 5);
      if (j % 4 === 0)
        for (let m = 0; m < 8; m++) {
          const p = (m * PI) / 16,
            q = ((m + 1) * PI) / 16;
          r(polar(45.2 * cos(p), 75.4 + 32 * sin(p), a), polar(45.2 * cos(q), 75.4 + 32 * sin(q), a), 0.43, S, 5);
        }
    }
    if (!cut) {
      b(ox + 2, oy + 45, 16, 20, 6, 23, D);
      b(ox + 2, oy + 48, 16, 15, 1, 18, L);
      times(6, (j) => b(ox + 2, oy + 49, 18 + 2.5 * j, 14, 0.8, 0.6, S));
      b(ox + 2, oy + 49, 36, 13, 1.5, 1.8, c(0));
      for (let m = 0; m < 5; m++) b(ox + 2, oy + 51 + 3 * m, 12 - 2.4 * m, 20, 3.2, 2.4, S);
      if (live)
        animate(() => {
          for (let j = 0; j < 3; j++) lamp(...polar(46, 74, 2.56 - 2.68 * ((t * 0.35 + j / 3) % 1)), T, 2.85);
        });
    }

    const tx = 97,
      ty = -70;
    tube(tx, ty, 1, 40, 4, L, 48);
    tube(tx, ty, 5, 36, 3, K, 48);
    times(22, (j) => {
      const f = (tau * j) / 22;
      for (let d of [-1, 1])
        r(
          [tx + 35 * cos(f), ty + 35 * sin(f), 5],
          [tx + 32 * cos(f + d * 0.15), ty + 32 * sin(f + d * 0.15), 18],
          1.14,
          S,
          6,
        );
    });
    const radius = (u) => 20 + (14 * (u - 0.74) ** 2) / 0.55;
    for (let j = 0; j < 24; j++)
      r(
        [tx, ty, 17 + j * 4],
        [tx, ty, 21 + j * 4],
        radius(j / 24),
        j === 21 ? 0xa75042 : 0xb6bfc6,
        48,
        radius((j + 1) / 24),
        false,
      );
    tube(tx, ty, 112, 22.5, 2.2, W, 48);
    tube(tx, ty, 114.2, 20, 0.25, D, 48);
    tube(tx, ty, 114.45, 17.4, 0.15, K, 48);
    pad(95, 8, 79, 54, 0);
    for (let j = 0; j < 2; j++) {
      const x = 77 + 36 * j;
      tube(x, 8, 3, 15, 6, D);
      tube(x, 8, 9, 12.6, 44, S, 30);
      for (let z of [13, 24, 36, 48]) tube(x, 8, z, 13.4, 1.8, z === 48 ? c(0) : B, 28);
      r([x, 8, 53], [x, 8, 60], 12.6, W, 24, 6);
      tube(x, 8, 60, 4, 6, L);
      line(
        [
          [x, 8, 66],
          [x, -12, 66],
          [x, -12, 18],
          [x, -44, 18],
        ],
        0,
        S,
        2.8,
      );
      line(
        [
          [x, 8, 16],
          [x, 26, 16],
          [49, 26, 16],
          [49, -4, 16],
          [20, -4, 16],
          [20, -4, 8],
        ],
        0,
        B,
        2.7,
      );
      if (on(0)) animate(() => lamp(x, 21, 17 + 33 * ((t * 0.55 + 0.5 * j) % 1), T, 3));
    }
    if (use(1)) scan(-92, 83, 1);
    if (use(2)) judge(75, 84, 2);
    rail(-44, -27, 38, 1);
    rail(0, 34, 38, 1);
    for (let j = 0; j < 6; j++) b(-30 + j * 12, 43, 0.5, 8, 1, 0.6, 0xc0ad75);
  }
  if (i === 6) {
    if (use(0)) display(-113, -45, 0);
    if (use(1)) {
      pad(-117, 18, 44, 47, 1);
      tube(-117, 18, 3, 17, 8, B);
      tube(-117, 18, 11, 8, 16, L);
      animate(() => {
        const a = on(1) ? t * 1.45 : 0;
        r([-117 - 14 * cos(a), 18 - 14 * sin(a), 29], [-117 + 14 * cos(a), 18 + 14 * sin(a), 29], 4, S, 8);
        if (on(1)) lamp(-117 + 14 * cos(a), 18 + 14 * sin(a), 29, T, 3);
      });
    }
    if (use(2)) scan(-52, 72, 2);
    if (use(3)) {
      pad(-11, 0, 142, 87, 3);
      b(-11, 0, 2, 132, 76, 15, W);
      b(-11, 0, 17, 136, 82, 8, K);
      for (let y of [-36, 36]) b(-11, y, 25, 129, 4, 2, S);
      for (let j = 0; j < 6; j++) for (let m = 0; m < 3; m++) tube(-60 + 20 * j, -18 + m * 18, 25, 0.85, 0.3, S, 6);
      b(-11, 0, 25, 61, 23, 4, B);
      for (let x of [-27, 5]) tube(x, 0, 29, 10, 4, S);
      animate(() => {
        const x = on(3) ? -11 + 30 * sin(t * 0.82) : 21,
          y = on(3) ? 14 * cos(1.3 * t) : 0,
          z = on(3) ? 35 + 6 * (1 + sin(t * 2.7)) : 50;
        if (on(3)) lamp(x, y, 83, T, 3);
        for (let v of [-36, 36]) {
          b(x, v, 26, 22, 10, 8, S);
          b(x, v, 34, 11, 8, 34, W);
          b(x, v, 67, 13, 12, 3, L);
        }
        b(x, 0, 68, 14, 86, 10, W);
        b(x + 6, 0, 70, 3, 85, 6, K);
        times(28, (j) => b(x + 8, -39 + 2.9 * j, 70, 1, 0.6, 6, L));
        b(x, y, 64, 18, 14, 19, D);
        b(x + 9, y, 69, 1, 12, 1, c(3));
        b(x, y, z + 8, 6, 6, 77 - z, S);
        tube(x, y, z, 1.1, 10, K);
      });
    }
    if (use(4)) {
      pad(102, -24, 59, 61, 4);
      for (let m = 0; m < 3; m++) {
        let x = 84 + m * 18;
        tube(x, -24, 3, 8, 40 + 6 * m, S);
        tube(x, -24, 43 + 6 * m, 7, 3, B);
        for (let h of [12, 26, 36]) tube(x, -24, h, 8.5, 2, c(4));
        if (on(4)) animate(() => lamp(x, -16, 11 + 30 * ((t * 0.7 + m * 0.3) % 1), T, 3));
      }
    }
    if (use(5)) display(101, 58, 5);
    if (use(6)) {
      // Paired sample beds and a shared scanning carriage.
      pad(16, 73, 70, 42, 6);
      for (const x of [1, 31]) {
        b(x, 73, 3, 26, 34, 7, B);
        b(x, 73, 10, 21, 28, 1, W);
        for (let j = 0; j < 5; j++) b(x, 65 + j * 4, 11, 15, 1, 0.6, L);
      }
      for (const x of [-15, 47]) b(x, 73, 4, 2, 35, 7, S);
      animate(() => {
        const y = on(6) ? 73 + 13 * sin(t * 2) : 59;
        for (const x of [-15, 47]) b(x, y, 11, 4, 6, 12, B);
        b(16, y, 23, 66, 5, 5, S);
        b(16, y + 2, 23, 56, 1, 2, c(6));
        if (on(6)) for (const x of [1, 31]) b(x, y, 12, 20, 2, 1, T);
      });
    }
  }
  if (i === 7) {
    const stations = [
      [-68, -47],
      [95, -47],
      [-98, 41],
      [65, 41],
    ];
    const boxes = [
      [15, -35],
      [-15, 54],
    ];
    for (const row of station.rows) {
      const [n, cab] = row.slots;
      if (!row.running || cab >= 10) continue;
      use(n);
      const [u, v] = boxes[cab - 4],
        [x, y] = stations[n];
      cable(u, v, u, 0, n);
      cable(u, 0, x, 0, n);
      cable(x, 0, x, y, n);
    }
    stations.forEach(([x, y], j) => {
      if (!use(j)) return;
      pad(x, y, 44, 44, j);
      const v = (u, s, z) => [x + u * (16 - z * 0.103), y + s * (16 - z * 0.103), z];
      for (let d of [-1, 1])
        for (let f of [-1, 1]) {
          b(x + 15 * d, y + 15 * f, 3, 6, 6, 6, L);
          r(v(d, f, 6), v(d, f, 117), 1.28, W, 5);
          for (let m = 0; m < 6; m++) {
            let z = 6 + 17 * m;
            r(v(d, f, z), v(-d, f, z + 17), 0.82, S, 5);
            r(v(d, f, z), v(d, -f, z + 17), 0.82, W, 5);
            if (d === 1) r(v(d, f, z), v(-d, f, z), 0.8, S, 4);
          }
          r(v(d, f, 117), [x, y, 131], 0.93, W, 5);
        }
      for (let z of [77, 99, 116]) {
        b(x, y, z, 53, 2.4, 2.5, S);
        for (let d of [-1, 1]) {
          r([x + 26 * d, y, z], [x, y, z + 12], 1, W, 5);
          tube(x + 24 * d, y, z - 8, 1.6, 8, B, 8);
          times(4, (m) => tube(x + 24 * d, y, z - 8 + m * 2, 2.3, 0.7, c(j), 6));
        }
      }
      if (on(j)) {
        animate(() => {
          lamp(x, y, 131, T, 4.7 + sin(t * 3));
          for (const z of [77, 99, 116]) for (const d of [-1, 1]) lamp(x + 24 * d, y, z - 6, T, 2.2);
          const z = 8 + 107 * ((t * 0.68 + 0.41) % 1);
          for (const d of [-1, 1]) lamp(...v(d, 1, z), T, 3.4);
        });
      }
    });
    use(-1);
    for (let j of [0, 2]) {
      if (!slots.has(j) || !slots.has(j + 1)) continue;
      const [x, y] = stations[j];
      for (let z of [69, 91, 108])
        for (let d of [-1, 1]) {
          let arc = (u) => [x + 24 * d + 163 * u, y, z - 14 * 4 * u * (1 - u)];
          times(12, (n) => r(arc(n / 12), arc((n + 1) / 12), 0.55, L, 4));
        }
    }
    for (let j of [4, 5]) {
      if (!use(j)) continue;
      const [x, y] = boxes[j - 4];
      pad(x, y, 55, 48, j);
      cabinet(x, y, 42, 32, 35, j, W);
      times(10, (m) => b(x - 18 + m * 4, y + 17, 6, 1.7, 5, 25, on(j) && m % 3 === 0 ? T : S));
      if (on(j))
        animate(() => {
          for (let n of [-1, 1]) lamp(x + 17 * n, y + 19, 19, T, 5 + sin(t * 4));
        });
      for (let d of [-13, 0, 13]) {
        tube(x + d, y, 35, 2.6, 16, B);
        times(6, (m) => tube(x + d, y, 36 + 2.4 * m, 4, 1, m === 5 ? c(j) : S, 8));
        if (on(j)) animate(() => lamp(x + d, y, 51, T, 2.8 + 1.4 * sin(t * 4 + d * 0.1)));
      }
    }
  }
  if (i === 8) {
    use(0);
    pad(-38, -6, 79, 63, 0);
    b(-38, -6, 3, 75, 60, 27, S);
    b(-38, -6, 30, 75, 60, 21, 0x224557);
    for (let j = 0; j < 5; j++) b(-75 + 18.5 * j, 24, 30, 1.5, 2, 21, L);
    for (let j = 0; j < 4; j++) b(-0.5, -35 + j * 19, 30, 2, 2, 21, L);
    b(-38, -6, 51, 80, 65, 4, W);
    b(-57, -5, 55, 17, 25, 4, F);
    tube(-57, -5, 59, 7, 0.6, K);
    for (let j = 0; j < 4; j++) b(-57, -10 + j * 3, 60, 12, 0.9, 0.4, S);
    tower(-6, 19, 55, 0);
    if (slots.has(2)) use(2);
    bed(48, -6, 59, 28, 12);
    b(48, -24, 0, 5, 6, 31, A);
    b(48, 11, 0, 5, 6, 31, A);
    b(48, -6, 30, 5, 43, 4, K);
    times(5, (j) => b(48, -23 + j * 8, 30, 5.2, 4, 4.2, A));
    if (on(2)) lamp(48, 10, 36, 0xffbb4e, 3);
    use(0);
    cabinet(-119, 0, 33, 44, 32, -1);
    screen(-116, 34, 25, -1);
  }
  if (i === 9) {
    use(0);
    zone(0, 0, 210, 113);
    flat(-43, -9, 45, 63);
    flat(19, 0, 72, 78);
    for (let x of [-59, -29]) for (let y of [-26, 4]) girder(x, y, 2, 175, D);
    for (let j = 0; j < 7; j++) {
      let z = 4 + j * 24;
      b(-44, -11, z, 36, 36, 3, S);
      for (let y of [-26, 4]) {
        r([-58, y, z + 2], [-29, y, z + 24], 1.2, F, 6);
        r([-29, y, z + 2], [-58, y, z + 24], 1.2, F, 6);
      }
      for (let x of [-59, -29]) r([x, -26, z + 2], [x, 4, z + 24], 1.4, L, 6);
      if (j % 2 === 0) rail(-61, -27, 8, z + 2);
    }
    b(-44, -11, 175, 40, 41, 4, S);
    rail(-63, -25, 8, 179);
    tube(-57, -20, 179, 1.3, 25, L);
    for (let z of [46, 101, 156]) {
      b(-14, -12, z, 41, 8, 4, L);
      b(-14, -12, z + 8, 41, 8, 2, S);
      times(5, (j) => r([-32 + 8 * j, -9, z + 4], [-24 + 8 * j, -9, z + 8], 1, A, 5));
    }
    for (let x of [-5, 43])
      for (let y of [-20, 20]) {
        b(x, y, 2, 10, 10, 16, D);
        r([x, y, 4], [x + 10, y, 17], 1.7, S);
      }
    b(19, 0, 17, 66, 56, 5, D);
    b(19, 0, 22, 66, 55, 2, S);
    for (let d of [-1, 0, 1]) {
      const x = 19 + d * 21,
        z = d ? 109 : 175,
        rad = d ? 7 : 13;
      r([x, 0, 24], [x, 0, 32], rad * 0.82, D, 28, rad * 0.44);
      tube(x, 0, 32, rad, 6, K, 30);
      tube(x, 0, 38, rad, z - 38, W, 44);
      for (let h of [39, 51, z - 7, z - 5]) tube(x, 0, h, rad + 0.24, 1, S, 36);
      tube(x, 0, z - 2, rad + 0.12, 2, K, 36);
      if (d) {
        r([x, 0, z], [x, 0, z + 17], rad, W, 28, 0.6);
        tube(x, 0, 43, rad + 0.23, 4, B);
        b(x, rad, 54, 0.9, 0.75, 45, S);
      } else {
        tube(x, 0, 116, 13.3, 13, K, 42);
        tube(x, 0, 115, 13.4, 1.3, S, 42);
        tube(x, 0, 132, 13.18, 2, S, 42);
        tube(x, 0, 158, 13.25, 4, B, 42);
        for (let m = 0; m < 6; m++) b(x, 13.1, 83 + 4 * m, 3, 0.5, 2.1, B);
        b(x + 8, 10.6, 48, 1, 1, 65, S);
        r([x, 0, z], [x, 0, z + 7], 13, W, 44, 15);
        tube(x, 0, z + 7, 15, 12, W, 44);
        r([x, 0, z + 19], [x, 0, z + 29], 15, W, 44, 12.5);
        r([x, 0, z + 29], [x, 0, z + 40], 12.5, W, 44, 6);
        r([x, 0, z + 40], [x, 0, z + 45], 6, W, 44, 0.5);
      }
    }
    for (let x of [70, 91]) {
      tube(x, -14, 0, 10, 36, S, 28);
      tube(x, -14, 36, 9, 2, W);
      tube(x, -14, 38, 4, 3, L);
      for (let z of [8, 28]) tube(x, -14, z, 10.3, 1.5, B, 28);
    }
    for (let y of [14, 19]) {
      r([51, y, 5], [90, y, 5], 1.5, S);
      r([90, y, 5], [90, -14, 5], 1.5, S);
    }
    rail(-70, 62, 40, 0);
    screen(-82, 27, 24, 0);
    animate(() => {
      if (on(0) && sin(t * 3) > 0.12) lamp(-57, -20, 204, T, 2.7);
      if (on(0)) for (let v of [-10, 47]) lamp(v, 27, 23, T, 2 + 0.4 * sin(t * 2));
    });
  }
  // Extend the front service bay for settings without a dedicated model.
  if (i !== 0 || detail)
    extra.forEach((slot, n) => {
      use(slot);
      const x =
        i === 0
          ? 0
          : ((n % cols) - (min(cols, extra.length - floor(n / cols) * cols) - 1) * 0.5) * 48 - (i === 8 ? 39 : 0);
      const y = i === 0 ? 95 : baseD / 2 + 27 + 53 * floor(n / cols);
      pad(x, y, 41, 43, slot);
      cabinet(x, y, 32, 28, 30, slot);
      for (const d of [-9, 0, 9]) tube(x + d, y, 30, 3, 7, c(slot), 10);
      if (on(slot)) animate(() => lamp(x + 9 * sin(t * 4), y, 38, T, 3));
    });
  bake();
  const original = lights.length;
  return {
    i,
    el,
    width,
    height,
    oy,
    deck,
    depth,
    lights,
    P,
    pick,
    scale,
    update(now, highlight) {
      start();
      lights.length = original;
      t = now;
      for (const { slot, draw } of dyn) {
        tag(slot);
        draw();
      }

      show(highlight);
    },
  };
}
