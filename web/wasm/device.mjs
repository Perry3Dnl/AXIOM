// The browser's side of the AXIOM device interface (core/native/device/INTERFACE.md), for UI apps
// compiled to WebAssembly by axs. Like the Android backend, it only reads the platform and keeps
// what it read: AXIOM has already checked every argument's range, and everything an app computes
// from these answers is AXIOM code. Values are BigInts (i64).
//
// screen   window size, orientation, density, device pixels per logical pixel
// files    numbered files of 64-bit words, kept in the browser's localStorage under one app name
// sensors  devicemotion: 1 accelerometer (with gravity), 2 gyroscope, 7 gravity, 8 linear acceleration
// place    navigator.geolocation; the browser asks the person the first time
import { AxiomExit } from './axiom-wasm.mjs';

const MICRO = 1e6;
const state = (support, availability, permission) => [support, availability, permission];

export function browserDevice({ app = 'axiom', scale = () => 1 } = {}) {
  const now = () => BigInt(Math.floor(performance.now() * 1000));
  const big = (v) => BigInt(Math.round(v));

  // ---------------------------------------------------------------- sensors
  // readings[kind] = { axes: [x, y, z, w] in millionths, count, time }
  const readings = new Map();
  const wanted = new Set();
  const motion = typeof window !== 'undefined' && 'DeviceMotionEvent' in window;
  const kinds = new Set([1, 2, 7, 8]);
  let permission = motion && typeof DeviceMotionEvent.requestPermission === 'function' ? 3 : 1;
  const put = (kind, axes) => {
    const r = readings.get(kind) ?? { axes: [0n, 0n, 0n, 0n], count: 0n, time: 0n };
    r.axes = axes.map((v) => big((v ?? 0) * MICRO)).concat([0n]).slice(0, 4);
    r.time = now();
    r.count += 1n;              // published after the values, as on Android
    readings.set(kind, r);
  };
  // W3C device coordinates match the interface: x right, y up, z out of the screen.
  const onMotion = (e) => {
    const g = e.accelerationIncludingGravity, a = e.acceleration, r = e.rotationRate;
    if (g && g.x !== null && wanted.has(1)) put(1, [g.x, g.y, g.z]);
    if (a && a.x !== null && wanted.has(8)) put(8, [a.x, a.y, a.z]);
    if (g && a && g.x !== null && a.x !== null && wanted.has(7)) put(7, [g.x - a.x, g.y - a.y, g.z - a.z]);
    // rotationRate is degrees per second around z (alpha), x (beta), y (gamma).
    if (r && r.alpha !== null && wanted.has(2)) put(2, [r.beta, r.gamma, r.alpha].map((d) => d * Math.PI / 180));
  };
  let listening = false;
  const listen = () => {
    const on = wanted.size > 0;
    if (on && !listening) addEventListener('devicemotion', onMotion);
    if (!on && listening) removeEventListener('devicemotion', onMotion);
    listening = on;
  };

  // ---------------------------------------------------------------- place
  const geo = typeof navigator !== 'undefined' && 'geolocation' in navigator;
  const place = { lat: 0n, lon: 0n, acc: 0n, time: 0n, fixes: 0n, permission: 0n, asked: false, refused: false };
  let watch = null;
  const placeOn = (on) => {
    if (!geo) return 0n;
    if (on && watch === null) {
      place.asked = true;
      watch = navigator.geolocation.watchPosition((p) => {
        place.lat = big(p.coords.latitude * MICRO); place.lon = big(p.coords.longitude * MICRO);
        place.acc = big(p.coords.accuracy * 1000); place.time = big(p.timestamp);
        place.permission = 1n; place.fixes += 1n;
      }, (err) => { if (err.code === err.PERMISSION_DENIED) { place.permission = 0n; place.refused = true; } },
      { enableHighAccuracy: true });
    }
    if (!on && watch !== null) { navigator.geolocation.clearWatch(watch); watch = null; }
    return 1n;
  };

  // ---------------------------------------------------------------- files
  const key = (f) => `axiom-file:${app}:${f}`;
  let storage = null;
  try { storage = typeof localStorage !== 'undefined' ? localStorage : null; } catch { storage = null; }
  // Files read once are kept decoded (cache), so reading a file word by word costs one decode, not
  // one per word; every write and delete goes through save/remove below and keeps the cache right.
  const cache = new Map();
  const load = (f) => {
    if (cache.has(f)) return cache.get(f);
    const t = storage?.getItem(key(f));
    if (t === null || t === undefined) return null;
    const bytes = Uint8Array.from(atob(t), (ch) => ch.charCodeAt(0));
    const words = new BigInt64Array(bytes.buffer);
    cache.set(f, words);
    return words;
  };
  const save = (f, words) => {
    const bytes = new Uint8Array(words.buffer);
    let s = '';
    for (const b of bytes) s += String.fromCharCode(b);
    try { storage.setItem(key(f), btoa(s)); cache.set(f, words); return true; } catch { cache.delete(f); return false; }
  };
  const remove = (f) => { cache.delete(f); storage.removeItem(key(f)); };
  const files = () => {
    const out = [];
    for (let i = 0; i < (storage?.length ?? 0); i++) {
      const k = storage.key(i);
      if (k.startsWith(`axiom-file:${app}:`)) out.push(Number(k.slice(`axiom-file:${app}:`.length)));
    }
    return out.filter(Number.isInteger).sort((x, y) => x - y);
  };

  // ---------------------------------------------------------------- screen
  const screen = (what) => {
    const dpr = globalThis.devicePixelRatio ?? 1;
    const w = Math.round((globalThis.innerWidth ?? 0) * dpr), h = Math.round((globalThis.innerHeight ?? 0) * dpr);
    return [big(w), big(h), w === 0 || w === h ? 0n : (h > w ? 1n : 2n), big(96 * dpr), big(scale() * dpr)][what];
  };

  return function device(id, a, b, c) {
    const n = Number(a);
    switch (id) {
      case 10: {                                             // device_sensor_on(kind, hz)
        if (!motion || !kinds.has(n)) return 0n;
        if (b === 0n) wanted.delete(n); else wanted.add(n);
        listen();
        return 1n;
      }
      case 11: {                                             // device_sensor(kind, axis)
        const r = readings.get(n);
        if (!r) return 0n;
        return b < 4n ? r.axes[Number(b)] : (b === 4n ? r.count : r.time);
      }
      case 12: {                                             // device_sensor_state(kind, field)
        const has = motion && kinds.has(n);
        return BigInt(state(has ? 1 : 2, has ? (readings.has(n) ? 1 : 2) : 0, has ? (permission === 3 ? 3 : 1) : 0)[Number(b)]);
      }
      case 13: return BigInt(state(1, screen(0) > 0n ? 1 : 2, 1)[n]);   // device_screen_state
      case 14: return BigInt(state(storage ? 1 : 2, storage ? 1 : 0, storage ? 1 : 0)[n]);
      case 15: return BigInt(state(geo ? 1 : 2, geo ? (place.fixes > 0n ? 1 : 2) : 0,
                                   !geo ? 0 : (place.refused ? 4 : (place.fixes > 0n ? 2 : 3)))[n]);
      case 16: return screen(n);                             // device_screen(what)
      case 17: { const w = load(n); return w ? BigInt(w.length) : -1n; }
      case 18: {                                             // device_file_read: a missing word is a fault
        const w = load(n);
        if (!w || Number(b) >= w.length) throw new AxiomExit(1);
        return w[Number(b)];
      }
      case 19: { const next = files().find((f) => f > n); return next === undefined ? -1n : BigInt(next); }
      case 20: {                                             // device_file_write(f, i, v)
        if (!storage) return 0n;
        const old = load(n) ?? new BigInt64Array(0);
        const i = Number(b);
        const w = i < old.length ? old.slice() : new BigInt64Array(i + 1);
        if (i >= old.length) w.set(old);
        w[i] = c;
        return save(n, w) ? 1n : 0n;
      }
      case 21: {                                             // device_file_delete(f)
        if (!load(n)) return 0n;
        remove(n);
        return 1n;
      }
      case 22: return placeOn(n === 1);                      // device_place_on(on)
      case 23: return [place.lat, place.lon, place.acc, place.time, place.fixes, place.permission][n];
      default: return 0n;
    }
  };
}

// iOS asks for motion permission only from a gesture: app.html calls this on the first pointer down.
export async function askMotionPermission() {
  if (typeof DeviceMotionEvent !== 'undefined' && typeof DeviceMotionEvent.requestPermission === 'function') {
    try { await DeviceMotionEvent.requestPermission(); } catch { /* the person said no */ }
  }
}
