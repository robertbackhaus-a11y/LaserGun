// Copyright (C) 2026 Christian Holz
// SPDX-License-Identifier: GPL-3.0-or-later
// Gemeinsame Zeichenfunktionen (Training + Verlauf)
const COL = { target: '#3fb6ff', ring: 'rgba(255,255,255,.35)', last: '#ff2d3b', old: '#ffd23f' };

function drawTarget(ctx, t, W, H, idx) {
  if (!t.points || t.points.length < 2) return;
  ctx.save();
  ctx.lineWidth = 2; ctx.strokeStyle = COL.target;
  ctx.beginPath();
  t.points.forEach(([x, y], i) => i ? ctx.lineTo(x * W, y * H) : ctx.moveTo(x * W, y * H));
  ctx.closePath(); ctx.stroke();
  if (t.ellipse) {
    const sx = W / t.fw, sy = H / t.fh, e = t.ellipse, rot = e.angle * Math.PI / 180;
    ctx.lineWidth = 1; ctx.strokeStyle = COL.ring;
    for (let k = 1; k <= t.rings; k++) {
      const f = k / t.rings;
      ctx.beginPath();
      ctx.ellipse(e.cx * sx, e.cy * sy, Math.max(1, e.a * f * sx), Math.max(1, e.b * f * sy), rot, 0, 2 * Math.PI);
      ctx.stroke();
    }
    ctx.fillStyle = COL.ring;
    ctx.beginPath(); ctx.arc(e.cx * sx, e.cy * sy, 2, 0, 2 * Math.PI); ctx.fill();
  }
  const [lx, ly] = t.points[0];
  ctx.font = '600 13px ui-monospace, Menlo, monospace';
  ctx.fillStyle = COL.target;
  ctx.fillText('Z' + (idx + 1), lx * W + 6, ly * H - 6);
  ctx.restore();
}

function drawHit(ctx, h, W, H, latest) {
  const x = h.x * W, y = h.y * H;
  ctx.save();
  ctx.lineWidth = 2; ctx.strokeStyle = 'rgba(0,0,0,.7)';
  ctx.fillStyle = latest ? COL.last : COL.old;
  ctx.beginPath(); ctx.arc(x, y, latest ? 8 : 5, 0, 2 * Math.PI); ctx.fill(); ctx.stroke();
  if (latest) {
    ctx.strokeStyle = COL.last; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(x, y, 15, 0, 2 * Math.PI); ctx.stroke();
  }
  ctx.restore();
}

async function post(url, body) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  return r.json();
}

function fmtDate(ts) {
  return new Date(ts * 1000).toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'short' });
}
