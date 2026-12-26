# Agent Search Engine

## Flame benchmark

Use the dedicated entry point for the [organizer contract](https://hack.produck.dev/flame/benchmark). In PowerShell, from the project root, start a single worker for local testing.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.flame:app --host 127.0.0.1 --port 8787
```

Open http://127.0.0.1:8787/docs and try this POST /find body.

```json
{"contract":"agent-search/1","query":"RFC 9111 heuristic freshness","role":null,"freshness":null}
```

For the official local check, stop any manual server on 8787 first. Download [run-benchmark.sh](https://hack.produck.dev/flame/run-benchmark.sh) into the project folder and run the following in Git Bash with Node 22 or newer.

```bash
ENGINE_CMD=".venv/Scripts/python.exe -m uvicorn app.flame:app --host 127.0.0.1 --port 8787" PORT=8787 MODE=check QUERY="RFC 9111 heuristic freshness" bash run-benchmark.sh
```

Check mode uses a public reference page and creates no submission. Practice and final modes are external submissions.

The key-free engine selects references by document identifier, topic, role and company ticker. It uses Wikipedia search for other public queries. A supplied test-site search address takes priority and receives the query as q. Cookies stay on the same supplied HTTPS test-site host. Username/password login, scanned PDFs, chart reading, complex merged table cells and general web coverage remain incomplete. Search URLs inferred from archive conventions can be unavailable. The table reader selects relevant rows. Verify dates, units and headers in the source. Run one worker because the benchmark slice cache is local to the process.

## Original team demo

Our Hack the Flame 2.0 project will help AI agents find relevant pages and retrieve just the sections they need.

**POST /find** ranks up to five links. Use offline samples for practice or configure Tavily for live web search. POST /inspect outlines an HTML page and POST /open returns a saved section. Invalid requests return 422. See the [API contract](API_CONTRACT.md).

## Response size and benchmarking

The default /find response has up to three links. Use /find?limit=5 to widen it. /inspect returns the three best sections in source order. To see all section IDs use /inspect?full=true. /open returns a complete slice, with prose grouped around 96 tokens. The full-page counts cover every section, including omitted outline items.

Run `python -m benchmarks.compare download` once to cache the public Python pages, then `python -m benchmarks.compare after` for an offline local-index measurement. The benchmark replaces the external candidate provider with a BM25 index over the cached HTML and uses a temporary database. It counts all three serialized responses with cl100k_base. It does not require a Tavily key. Keep the HTML files fixed for comparisons. The original before.json was measured on a626d2d. To reproduce it, run the same harness with that application snapshot, the same HTML and the label before. Raw outputs and downloaded files stay in the ignored .benchmark-cache directory.

## First-time setup on Windows

If you already have this repository connected to your local folder, skip cloning. Otherwise, open PowerShell in the parent folder where you want to keep the project.

```powershell
git clone https://github.com/yugankshi26-blip/agent-search-engine.git
cd agent-search-engine
```

Each teammate creates their own Python environment once. We tested with Python 3.11.9.

```powershell
python -m venv .venv
```

In each new PowerShell session, open the project folder and activate the environment.

```powershell
.\.venv\Scripts\Activate.ps1
python --version
```

Run `deactivate` when you finish. Git ignores the local `.venv` folder.

## Try offline search

With the environment activated, install the team's dependencies and check the setup.

```powershell
python -m pip install -r requirements.txt
python -m pytest -q
$env:SLICESEARCH_DEMO = "1"
python -m uvicorn app.main:app --reload
```

Open [interactive docs](http://127.0.0.1:8000/docs), expand POST /find, choose **Try it out**, paste this JSON and click **Execute**.

```json
{"query":"ExampleCloud upload limits","role":"developer","freshness":"any"}
```

Expect HTTP 200 with DEMO_DATA in warnings and fictional links. This mode searches three local examples only. Try changing the role to sales. Press Ctrl+C to stop the server. Tests always run offline.

## Walk through all three calls

Use the developer request above. In Swagger choose **Try it out** for each endpoint and click **Execute**. Demo mode supports just the three fictional URLs from /find.

1. Copy the top URL into POST /inspect with the original query.

```json
{"url":"https://docs.example.com/uploads","query":"ExampleCloud upload limits"}
```

2. Copy the returned recommended_slice_id into POST /open as slice_id. If it is null, inspect another page or choose an ID from the outline manually.

```json
{"url":"https://docs.example.com/uploads","slice_id":"REPLACE_WITH_RETURNED_ID"}
```

3. Look for the exact quote about 100 files per minute. Repeat with "unlimited free upload limits" and expect insufficient evidence.

The tokenizer downloads its vocabulary on first use. For a disconnected demo, run the tests once while online first. Local SQLite stores queries, URLs and extracted text in slicesearch.sqlite3. Use SLICESEARCH_DB to set another file path. IDs expire after 30 minutes. Cleanup runs on later saves. Avoid sensitive inputs. This is a local prototype without account isolation.

For real pages, set SLICESEARCH_DEMO=0 and restart. Only /find needs a Tavily key. The page reader accepts uncompressed public HTML on standard ports, skips tables, and does not run JavaScript or sign in. Hidden-text filtering is best effort. Treat all retrieved content as untrusted. Keyword-based evidence matching cannot verify the meaning of a claim. Savings compare section text to extracted text and exclude metadata and outline costs.

## Live web search

Check the event rules before using an external provider. [Tavily](https://app.tavily.com/) receives your query and authenticates the request with your account key. Each call uses your account's allowance. Role and freshness stay local. Never include secrets in queries. Keep the development server on localhost.

1. Copy .env.example to .env if .env does not exist. Put your key after TAVILY_API_KEY= in .env only. Keep SLICESEARCH_DEMO=0.
2. In PowerShell set `$env:SLICESEARCH_DEMO = "0"` to override an earlier demo setting. Restart the server with `python -m uvicorn app.main:app --reload`.
3. Try a public query such as "Python pathlib documentation". No key returns 503. A provider error never silently switches to samples. Do not commit .env or put the key in a request body.

Routes live in `app/routes`. Shared formats live in `app/models.py`. Page processing lives in `app/services` and SQLite storage lives in `app/database.py`.

## Team branches

Run `git fetch origin` and switch to your existing branch with the command for your row.

| Teammate | Command | Focus |
| --- | --- | --- |
| Manthan | `git switch feature/find` | Search provider, ranking and integration |
| Yugankshi | `git switch feature/inspect` | Fetching, parsing and sectioning |
| Darshan | `git switch feature/open` | Storage, evidence and token measurement |

## Working together

1. Start with a clean working directory. Run `git status` to check for unfinished changes.
2. Switch to the shared branch with `git switch main` and download the latest work with `git pull --ff-only`.
3. Create a branch for one task, for example `git switch -c docs/setup-notes`. Each task should have its own branch name.
4. After editing, review your changes with `git diff`. Stage only the files you want to share, for example `git add README.md`.
5. Check the staged changes with `git diff --staged`. Save a local snapshot with `git commit -m "Clarify setup instructions"`.
6. Upload the branch with `git push -u origin HEAD`. On GitHub, open a pull request into `main` and ask a teammate to review it before merging.

Keep passwords, API keys and local environment files out of commits.

## Local evidence review

Run `python -m pytest -q` for the test suite. The additional diagnostic is specific to the local Phoenix workspace. It requires the private grade export .benchmark-cache/phoenix-grade.json, the public instructions snapshot and the local page snapshots. Keep all three outside Git.

1. Run `python -m benchmarks.replay_public public-after.json` to exercise the Flame endpoints offline. Missing snapshots return a local error. The replay never submits a run.
2. Run `python -m benchmarks.evidence_report` to produce phoenix-evidence-review.html.
3. Review the original prompt and linked document for each row. A marker match checks for selected strings. It cannot establish official correctness.

The engine uses an issuer and citation directory, metadata from release histories, HTML and PDF extraction, related encyclopedia links and public Nobel records. It does not import the grade file or regression answers. Results can differ with live network delays, alternate query wording and updated pages.

## After practice 2

Run `python -m benchmarks.replay_public phoenix-local3.json` and then `python -m benchmarks.practice_review` to generate the separate local review for practice 2. This requires the local snapshots, the first run's grade file to identify the prompts and .benchmark-cache/phoenix-grade2.json for the second run's grades. Six temporary-site cases are represented by tests in the pytest suite. A review entry labeled Simulation means only the related behavior was exercised.

The Flame adapter can read public snapshots for known publication hosts. Files are selected by exact URL without query strings. The local library accepts PDFs for 30 days and other snapshots for six hours. The server can reuse public documents in memory for up to five minutes. Keep .benchmark-cache private and excluded from Git. Without those snapshots the engine needs internet access and retrieval can be slower. Search results may include a computed calendar difference when labeled dates can be paired. Confirm source links and dates before relying on a comparison.
#   H a c k a t h o n  
 