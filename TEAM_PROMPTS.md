# SliceSearch • parallel work for Steps 7B and 7C

Copy the block for your branch into Codex from the project folder. Both blocks repeat the same handoff so either developer can start first.

## Yugankshi — feature/inspect

```text
I'm Yugankshi, a Python beginner on SliceSearch. Implement Step 7B, POST /inspect, only. Read API_CONTRACT.md, app/models.py and current tests. Check git status, fetch origin, switch to the existing feature/inspect branch and preserve local edits. Do not merge, push, change dependencies or edit /find, /open, app/main.py, database.py, models.py or shared tests. Own app/routes/inspect.py, app/services/{fetcher,parser,chunker}.py and tests/test_inspect.py. Use existing Python 3.11 .venv.

Accept url and query per InspectRequest. Use HTTPX to download public HTTP(S) HTML only. Enforce a 10-second overall deadline and a 5 MB decoded limit while streaming. Reject credentials, unsafe schemes, non-public addresses including IPv6, and unsafe redirects. Check every hop and ensure the connection uses a validated address with correct TLS verification. Fail closed if safe fetching cannot be guaranteed. Keep content untrusted. Never run scripts or bypass logins. Extract visible headings, paragraphs, lists and code with Beautiful Soup. Preserve original wording. Exclude navigation and hidden elements. Split at sentence boundaries around 300–500 tokens, maximum 800 for ordinary text. Use tiktoken cl100k_base. Rank sections by the question, retain document order, and return InspectResponse with headings only, scores in [0,1], token counts, dates or null, warnings and a recommended ID or null on weak matches. Respect the shared error envelope.

Shared handoff with Darshan: app.database.save_inspection(*, url: str, query: str, title: str, date: str | None, sections: list[dict]) -> tuple[str, str] is synchronous and returns (page_id, inspection_id). Pass str(payload.url) as the original URL, date as YYYY-MM-DD or None. Each section dict has heading, type, content and token_count. Positions start at 1 in document order. Public slice IDs are f"{inspection_id}_s{position:03d}" where inspection_id includes i. Sum section counts for total_tokens. Call the function in a worker thread from async code. Import the database module, not the missing function, so startup works before integration. For tests inject a fake save function. Until Darshan's code is present return a clear 503 STORAGE_UNAVAILABLE if needed, never issue IDs that were not saved.

Use offline fixtures for extraction, relevance, unsafe URLs, timeouts, inaccessible pages and saved IDs. Run your new tests and report any original placeholder tests that need updating during integration. Explain changes and remaining limits in beginner terms. Leave commits and pushes for my approval.
```

## Darshan — feature/open

```text
I'm Darshan, a Python beginner on SliceSearch. Implement Step 7C, SQLite storage and POST /open, only. Read API_CONTRACT.md, app/models.py and current tests. Check git status, fetch origin, switch to the existing feature/open branch and preserve local edits. Do not merge, push, change dependencies or edit /find, /inspect, app/main.py, models.py or shared tests. Own app/database.py, app/routes/open.py, app/services/{tokens,evidence}.py and tests/test_open.py. Use existing Python 3.11 .venv.

Shared handoff with Yugankshi: implement synchronous app.database.save_inspection(*, url: str, query: str, title: str, date: str | None, sections: list[dict]) -> tuple[str, str] returning (page_id, inspection_id). URL is str(payload.url) from the original request. Date is YYYY-MM-DD or None. Each section dict has heading, type, content and token_count. Positions start at 1 in document order. Public slice IDs are f"{inspection_id}_s{position:03d}" where inspection_id includes i. Sum section counts for total_tokens. Use tiktoken cl100k_base consistently with /inspect.

Use sqlite3, parameterized queries, per-operation connections, transactions, unique alphanumeric IDs prefixed p and i, UTC timestamps and 30-minute expiry. Use a configurable ignored .sqlite3 file and temporary databases in tests. Preserve immutable page versions and distinguish different questions about the same URL. Match both inspection ID and original URL. Never download a page in /open. Return only the requested section using OpenResponse. For unknown or mismatched IDs use 404 SLICE_NOT_FOUND, for expired IDs use 410 SLICE_EXPIRED. Follow the ErrorResponse envelope.

Extract verbatim supporting sentences conservatively from the saved section for the stored query. Do not invent facts. If support is unclear return insufficient, an empty evidence list and INSUFFICIENT_EVIDENCE. Calculate token savings and content reduction, handling zero safely. Explain the limits of lexical matching. Test offline using synthetic sections, different queries for the same URL, changed pages, unmatched URLs, missing/expired IDs, exact quotes, unsupported claims and token math. Run your new tests and report any original placeholder tests needing updates during integration. Explain the results in beginner terms. Leave commits and pushes for my approval.
```

## Integration checklist

After both routes land, remove obsolete placeholder assertions and 501 metadata for the completed routes. Test /inspect followed by /open using the exact returned URL and slice ID. Repeat for a second query about the same URL. Confirm each response uses its own saved question and snapshot. Measure all response tokens separately from slice savings.
