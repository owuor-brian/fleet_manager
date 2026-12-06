// gps-go.com adapter: placeholder.
//
// gps-go.com (Shenzhen Chaowei Liankong Technology) publishes no API or
// webhook documentation. Before this can be written, the vendor or reseller
// must supply:
//   1. API base URL and authentication method.
//   2. Whether positions can be pushed to a URL (webhook), and how it is signed.
//   3. Position fields, time format and units, and the coordinate system
//      (WGS-84 expected outside China; confirm by parking at a known spot).
//   4. Rate limits and the fastest allowed polling interval.
//   5. A test account or a sample response.
//
// If gps-go.com can push to a URL, point it at the gps-ingest webhook in the
// standard format (see webhook.ts) or add a parser here. If it is pull-only,
// add a gpsgoLatest() like protrackLatest() and call it from gps-ingest.

export const GPSGO_CONFIGURED = false;
