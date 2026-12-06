// Drives a fake tracker through the signed webhook so the whole pipeline can
// be checked on a real Supabase project: live marker, geofence breach, owner
// alert, client SMS, badge. The vehicle must exist with the same provider and
// device ID.
//
//   GPS_INGEST_URL=https://<ref>.supabase.co/functions/v1/gps-ingest \
//   GPS_WEBHOOK_SECRET=... node scripts/simulate-gps.mjs --device SIM-001 [--provider protrack] [--interval 5]
//
// Route: central Nairobi, north out past the boundary, wait, then back.
import { createHmac } from 'node:crypto';

const args = Object.fromEntries(
  process.argv.slice(2).reduce((acc, a, i, all) => (a.startsWith('--') ? [...acc, [a.slice(2), all[i + 1]]] : acc), []),
);
const url = process.env.GPS_INGEST_URL;
const secret = process.env.GPS_WEBHOOK_SECRET;
const device = args.device ?? 'SIM-001';
const provider = args.provider ?? 'protrack';
const intervalS = Number(args.interval ?? 5);
if (!url || !secret) {
  console.error('Set GPS_INGEST_URL and GPS_WEBHOOK_SECRET.');
  process.exit(1);
}

// [lat, lon]. CBD -> Thika Road -> beyond Ruiru (outside a typical Nairobi boundary) -> back.
const out = [
  [-1.2864, 36.8172], [-1.2600, 36.8400], [-1.2300, 36.8700], [-1.2100, 36.8900],
  [-1.1800, 36.9200], [-1.1500, 36.9500], [-1.1200, 36.9700], [-1.0900, 36.9900], [-1.0700, 37.0000],
];
const route = [...out, ...Array(6).fill(out[out.length - 1]), ...[...out].reverse()];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

for (const [i, [lat, lon]] of route.entries()) {
  const body = JSON.stringify({
    positions: [{
      provider, device_id: device,
      lat: lat + (Math.random() - 0.5) * 0.0002,
      lon: lon + (Math.random() - 0.5) * 0.0002,
      recorded_at: new Date().toISOString(),
      speed_kph: Math.round(30 + Math.random() * 40), ignition: true,
    }],
  });
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'x-signature': createHmac('sha256', secret).update(body).digest('hex') },
    body,
  });
  const text = await res.text();
  console.log(`${String(i + 1).padStart(2)}/${route.length} ${lat.toFixed(4)},${lon.toFixed(4)} -> ${res.status} ${text}`);
  await sleep(intervalS * 1000);
}
