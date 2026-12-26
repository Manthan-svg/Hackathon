# SliceSearch API v1.0

This document describes app.main:app. Its search results may include warnings, version_detected or freshness_status when a signal is available. A recent inspection can flag login walls or stripped instructions for a matching URL. Flags expire after 30 minutes and are local to one process.

For the [official contract](https://hack.produck.dev/flame/benchmark), use app.flame:app on port 8787. Each request includes contract set to agent-search/1. Send query, nullable role and nullable freshness to /find. If present, freshness contains a positive max_age_days. Each result contains url, title, date, trust and why. Send url and query to /inspect. Choose a slice_id from outline, then send it with the same url to /open to retrieve kind, content, date and warnings. Supply the same authorized account when opening protected slices. See README.md for the local check.

**Current behavior** — POST JSON with Content-Type `application/json`. /find uses Tavily or explicit offline demo mode. /inspect produces an outline and /open reads an immutable saved section. Demo mode restricts inspection to the three sample URLs. Invalid bodies return 422. The examples use fictional data. See [interactive docs](http://127.0.0.1:8000/docs) and [OpenAPI](http://127.0.0.1:8000/openapi.json) after starting the server.

Send only the documented fields. Queries are trimmed and must contain 1–500 characters. URLs must be HTTP or HTTPS. Live retrieval checks public destinations including redirects. URL syntax alone cannot guarantee public access.

## POST /find · Manthan

```json
{"query":"ExampleCloud upload limits","role":"developer","freshness":"year"}
```

Only query is required. Role defaults to general and accepts general, developer, security or sales. Freshness defaults to any and accepts any, day, week, month or year (1, 7, 30 or 365 days). Treat it as a preference. Return three ranked links by default. Use /find?limit=5 to request five (range 1-5). Previews are limited to 100 characters plus an optional ellipsis after scoring. An empty search returns an empty list, total_results 0 and NO_RESULTS.

```json
{
  "success":true,"query":"ExampleCloud upload limits","total_results":1,
  "results":[{"rank":1,"title":"ExampleCloud docs","url":"https://docs.example.com/api",
    "snippet":"Upload limits","date":null,"trust_score":90,"relevance_score":0.95,
    "reason":"First-party upload documentation"}],
  "warnings":["DATE_UNKNOWN"],"processing_time_ms":420
}
```

Tavily Basic supplies up to ten candidates. Rank by relevance (60%), trust (25%), freshness (10%) and role (5%). Omit unused preferences and rescale. Relevance combines 75% provider score with 25% query term coverage in the title, path and snippet. A recognized role keyword earns the role bonus. A date within the requested UTC calendar window earns the freshness bonus. Publication dates are provider estimates, YYYY-MM-DD or null. Missing or future dates yield DATE_UNKNOWN. Trust starts at 50/100 and adds 15 for a documentation hostname and 10 for a domain query match. Neither checks ownership or accuracy. Duplicate URLs differing by fragment share one rank. PARTIAL_RESULTS means malformed entries were dropped. DEMO_DATA identifies local samples.

## POST /inspect · Yugankshi

Use a selected URL and the original question.

```json
{"url":"https://docs.example.com/api","query":"ExampleCloud upload limits"}
```

Return at most three high-scoring sections in document order, without page text. OUTLINE_SHORTENED means additional sections exist. total_slices and total_tokens always describe the entire extraction. Use /inspect?full=true for the entire outline. IDs belong to one inspection, so use the new IDs if you repeat it. If no strong match exists, set recommended_slice_id to null and warn LOW_RELEVANCE.

```json
{
  "success":true,"url":"https://docs.example.com/api","title":"ExampleCloud docs",
  "page_id":"p7f2a","date":null,"total_tokens":100,"total_slices":2,
  "recommended_slice_id":"i83bc_s002",
  "slices":[
    {"slice_id":"i83bc_s001","heading":"Overview","type":"text","token_count":90,"relevance_score":0.1},
    {"slice_id":"i83bc_s002","heading":"Uploads","type":"text","token_count":10,"relevance_score":0.98}
  ],
  "warnings":["DATE_UNKNOWN"],"processing_time_ms":350
}
```

Supported types are text, list and code. Table and chart are reserved. Target 96 tokens for prose and 500 for code or lists. Longer intact sentences can run up to 800 tokens. /open returns the entire selected slice and chooses the shortest matching evidence sentence. Other warnings include PARTIAL_CONTENT, OUTDATED_CONTENT and UNSUPPORTED_CONTENT.

## POST /open · Darshan

Copy the URL and an inspection-specific slice ID exactly. Do not send a query.

```json
{"url":"https://docs.example.com/api","slice_id":"i83bc_s002"}
```

```json
{
  "success":true,"url":"https://docs.example.com/api","page_id":"p7f2a",
  "slice_id":"i83bc_s002","heading":"Uploads","type":"text",
  "content":"Users can upload 100 files per minute.",
  "evidence_status":"found",
  "evidence":[{"quote":"Users can upload 100 files per minute.",
    "source_url":"https://docs.example.com/api","section":"Uploads"}],
  "metrics":{"original_tokens":100,"slice_tokens":10,"tokens_saved":90,"content_reduction_percent":90.0},
  "warnings":[],"processing_time_ms":15
}
```

Return only the selected section. Quote exact supporting sentences. If uncertain, return HTTP 200 with evidence_status insufficient, an empty evidence list and INSUFFICIENT_EVIDENCE. Count savings against extracted page text using one tokenizer. Separately measure all JSON tokens across the three calls for the 70% reduction goal.

## Local storage and limits

SQLite pages hold snapshots keyed by page_id, with URL, title, source date, token count and UTC fetch and expiry times. Each page stores ordered slices as JSON with heading, content, type and token count. Inspections link an ID to the query, page and UTC creation and expiry times.

The public ID i83bc_s002 means inspection i83bc, section 002. Resolve the inspection first and verify the URL. Never substitute a newer page or a different query. Cache pages for 30 minutes and keep snapshots for every active 30-minute inspection. Limit downloads to 5 MB and 10 seconds.

## Errors

```json
{"success":false,"error":{"code":"SLICE_NOT_FOUND","message":"No matching saved section.","suggestion":"Inspect the page again and use its returned slice_id."}}
```

| HTTP | Codes |
| --- | --- |
| 403 | URL_NOT_ALLOWED, ACCESS_DENIED |
| 404 | PAGE_NOT_FOUND, SLICE_NOT_FOUND |
| 410 | SLICE_EXPIRED |
| 413 | PAGE_TOO_LARGE |
| 415 | UNSUPPORTED_CONTENT_TYPE |
| 422 | VALIDATION_ERROR, NO_CONTENT |
| 429 | RATE_LIMITED |
| 502 | UPSTREAM_ERROR |
| 503 | PROVIDER_NOT_CONFIGURED, PROVIDER_ACCESS_DENIED, STORAGE_UNAVAILABLE |
| 504 | TIMEOUT |

Expired inspections return 410 until their identifier is purged on a later save after a day. Purged or unknown IDs return 404. Evidence uses lexical matching, so review the quoted sentence for actual support.
