// A debug panel for AXIOM apps in the browser: bold text over the top-left of the canvas, dark green
// when a number is fine and red when it is not, refreshed four times a second. It only shows what
// the host measured; the app is not involved. Hidden unless the page is opened with ?stats=1.
//   const panel = statsPanel(canvas);  ...  panel.tick({ cpuMs, gpu, slot15, W, H, why })  once per display frame (why: the reason the card is not used, if it is not)
const GOOD = '#0b5d1e', BAD = '#c4100c';

export function statsPanel(canvas) {
  if (new URLSearchParams(location.search).get('stats') !== '1') return { tick() {} };
  const box = document.createElement('div');
  box.style.cssText = 'position:absolute;left:8px;top:8px;z-index:5;pointer-events:none;font:700 13px/1.35 ui-monospace,Menlo,Consolas,monospace;' +
    'background:rgba(255,255,255,0.82);padding:6px 9px;border-radius:6px;white-space:pre;text-align:left';
  const host = canvas.parentElement;
  if (getComputedStyle(host).position === 'static') host.style.position = 'relative';
  host.appendChild(box);

  let frames = 0, since = performance.now(), last = since, worst = 0, cpuSum = 0, drawnAt = 0, fps = 0, drawnPerS = 0;
  let copiesAt = 0, copiesPerS = 0;
  let cpuAvg = 0, worstShown = 0, count = 0;
  const esc = (t) => String(t).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]);
  const line = (label, value, ok) => `<span style="color:${ok ? GOOD : BAD}">${esc(label)} ${esc(value)}</span>`;
  return {
    // cpuMs: the app's own time this display frame (ui_frame); gpu: gpuHost's stats or null; slot15:
    // what the app reports in state slot 15 (its draw time in ms, when it has one).
    tick({ cpuMs, gpu, slot15, W, H, why }) {
      const now = performance.now();
      worst = Math.max(worst, now - last); last = now;
      frames++; count++; cpuSum += cpuMs;
      if (now - since < 250) return;
      const dt = (now - since) / 1000;
      fps = frames / dt; cpuAvg = cpuSum / frames; worstShown = worst;
      drawnPerS = gpu ? (gpu.drawn - drawnAt) / dt : 0; drawnAt = gpu ? gpu.drawn : 0;
      copiesPerS = gpu ? (gpu.overlays - copiesAt) / dt : 0; copiesAt = gpu ? gpu.overlays : 0;
      frames = 0; cpuSum = 0; worst = 0; since = now;
      const rows = [
        line('FPS', fps.toFixed(1), fps >= 30),
        line('frame', String(count), true),
        line('slowest frame', worstShown.toFixed(1) + ' ms', worstShown <= 34),
        line('CPU app', cpuAvg.toFixed(2) + ' ms (draw ' + slot15 + ' ms)', cpuAvg <= 12),
      ];
      if (gpu) {
        rows.push(line('GPU', gpu.renderer, true));
        rows.push(line('size', `${gpu.width}x${gpu.height} of ${W}x${H}, dpr ${devicePixelRatio.toFixed(1)}`, true));
        rows.push(line('drawn', drawnPerS.toFixed(1) + '/s, ' + gpu.faces + ' faces, ' + gpu.words + ' words', true));
        rows.push(line('hand-over', gpu.hostMs.toFixed(2) + ' ms', gpu.hostMs <= 6));
        rows.push(line('overlay copies', copiesPerS.toFixed(1) + '/s', copiesPerS <= 2));
        rows.push(gpu.gpuMs < 0 ? line('GPU time', 'not measurable here', false) : line('GPU time', gpu.gpuMs.toFixed(2) + ' ms', gpu.gpuMs <= 30));
      } else {
        rows.push(line('mode', 'CPU (' + (why || 'no WebGL2') + ')', false));
      }
      box.innerHTML = rows.join('\n');
    },
  };
}
