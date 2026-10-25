# Discovery Selection Service — Architecture

> Purpose of this document: give an AI assistant (or a new developer) enough context about this
> repository to safely design and implement new functionality. It describes what the service does,
> how every part works, the data that flows between parts, conventions to follow, and known pitfalls.

---

## 1. What the service does (business view)

The service belongs to a travel agency (public site: `dscv.ru`). A client writes a free-form request
in Russian, e.g. *"Хотим в Турцию в июле, двое взрослых и ребёнок 5 лет, из Москвы, 7–10 ночей"*.
The service:

1. Uses OpenAI (GPT) to extract structured search parameters from the text.
2. Converts those parameters into the internal IDs of **Tourvisor** (a Russian tour-search aggregator
   used by travel agents).
3. Searches for tours through the Tourvisor API.
4. Builds a human-readable Russian text with up to 4 hotel offers.
5. Creates a shareable **Tourvisor "selection" link** (a cart of tours shown on `dscv.ru/#tvcartid=…`).

The main consumer is an **external system** (a CRM / chatbot platform) that calls the HTTP API.
A **Telegram bot** path also exists in code but is currently not active (see §10).

All user-facing text is in **Russian**; code, logs and identifiers are in English.

---

## 2. Glossary

| Term | Meaning |
|---|---|
| **Selection / подборка** | The final result: a text with up to 4 tours plus a link to a Tourvisor cart. |
| **Tourvisor** | Third-party tour-search provider. Has a search API (XML/JSON over HTTP), a private cart API, and a web UI at `pro.tourvisor.ru`. |
| **api_params** | Search parameters converted to Tourvisor numeric IDs (used for the API search). |
| **web_params** | Same parameters as human-readable Russian names (used by the Selenium browser automation and returned to callers). |
| **Services** | Hotel amenities (e.g. "детское меню", "водные горки для детей"), extracted by a separate GPT prompt. |
| **Departure / country / region / subregion** | City of departure, destination country, resort region (e.g. "Анталья"), and smaller resort/beach area (e.g. "Авсаллар"). |
| **Clicker** | Nickname for the Selenium browser automation that builds the selection link through the Tourvisor web UI (fallback path). |
| **Job** | One asynchronous selection-building task, identified by `job_id`. |

---

## 3. Tech stack

- **Python 3.10+** (uses `X | Y` type unions).
- **FastAPI 0.95 + uvicorn** — HTTP server (port 8000).
- **aiohttp** — async HTTP client for Tourvisor API (one shared `ClientSession`).
- **openai 1.x (`AsyncOpenAI`)** — model `gpt-4o-mini`, JSON response format, `max_tokens=300`.
- **aiogram 2.25** — Telegram bot framework (webhook mode, custom API server via `WORKER_URL`).
- **Selenium 4 + headless Chrome** — browser automation fallback for link creation.
- **PyYAML** — config. **pydantic 1.x** (via FastAPI).
- No database. All state is in memory. No tests in repo (`test*` is git-ignored).
- Deployment: Linux server, `start.sh` activates `/root/discovery/venv` and runs `python main.py`.

---

## 4. Repository layout

```
discovery/
├── main.py                         # FastAPI app, startup/shutdown (lifespan)
├── start.sh                        # production start script
├── requirements.txt
├── api/
│   ├── router.py                   # ALL HTTP endpoints
│   ├── core/
│   │   ├── dependencies.py         # config loading + global singletons + error classes
│   │   ├── config.yaml             # secrets & texts (git-ignored, NOT in repo)
│   │   └── dicts.json              # name → Tourvisor ID dictionaries
│   └── services/
│       ├── selection_service.py    # main pipeline: text → selection
│       ├── params_service.py       # text → extracted params only
│       ├── services_service.py     # text → extracted hotel services only
│       ├── user_queues.py          # in-memory job queue + result store + dispatcher
│       └── telegram_bot_service.py # Telegram message handlers (currently not wired in)
├── chatgpt/chatgpt_manager.py      # OpenAI wrapper
├── telegram/telegram_manager.py    # aiogram Bot/Dispatcher wrapper
├── tourvisor/tourvisor_manager.py  # Tourvisor logic: param mapping, search, formatting, links
└── utils/
    ├── config_reader.py            # loads YAML relative to project root
    ├── date_helper.py              # fixes past/invalid dates (dd.mm.yyyy)
    ├── logging_configurator.py     # root logger → stdout + logs/info.log (rotating 50MB×10)
    └── session_manager.py          # holds the shared aiohttp ClientSession
```

Git-ignored runtime folders: `logs/` (log files), `selenium/` (Chrome user profile — keeps the
Tourvisor web login cookies between runs), `api/core/config.yaml`.

---

## 5. Startup and global objects

`api/core/dependencies.py` runs **at import time** and creates module-level singletons that every
other module imports:

| Object | Class | Purpose |
|---|---|---|
| `config` | dict | Parsed `api/core/config.yaml` |
| `logger` | `logging.Logger` | Root logger |
| `tg_manager` | `TelegramManager` | aiogram `Bot` + `Dispatcher` |
| `chatgpt_manager` | `ChatGPTManager` | OpenAI client + two system prompts |
| `tourvisor_manager` | `TourvisorManager` | All Tourvisor operations; loads `dicts.json` on init |
| `session_manager` | `SessionManager` | Shared aiohttp session (opened in lifespan) |
| `InternalServerError`, `UnprocessableEntityError` | Exception | Service-level errors |

`main.py` lifespan:
1. Ensures the Telegram webhook is set to `WEBHOOK_URL_TG` (with `WEBHOOK_SECRET`).
2. Opens the aiohttp session.
3. Starts the background `job_dispatcher()` task.
4. On shutdown: cancels dispatcher, closes bot and aiohttp sessions.

### Config keys (`config.yaml`, values are secret — never commit)

| Key | Used for |
|---|---|
| `INSTRUCTIONS` | Main GPT system prompt (~9k chars). Contains `DATE_PLACEHOLDER`, replaced with today's date **once at startup**. |
| `INSTRUCTIONS_SERVICES` | GPT system prompt for extracting hotel services. |
| `ORG_KEY_CHATGPT`, `API_KEY_CHATGPT` | OpenAI credentials. |
| `TOKEN_TELEGRAM`, `WEBHOOK_URL_TG`, `WEBHOOK_SECRET`, `WORKER_URL`, `VERIFY_TOKEN_TELEGRAM` | Telegram bot (last one unused). |
| `REPLY_START_MESSAGE`, `REPLY_WRONG_TYPE`, `REPLY_UNKNOWN_ERROR`, `REPLY_SEARCH_ERROR`, `REPLY_NOT_ENOUGH_PARAMS` (has `{params}`), `REPLY_NO_HOTELS_FOUND` | Telegram reply texts. |
| `LOG_REL_PATH` | Log folder (relative to project root). |
| `TOURVISOR_SEARCH_URL`, `TOURVISOR_RESULT_URL`, `TOURVISOR_LOGIN`, `TOURVISOR_PASSWORD` | Tourvisor search API. |
| `TOURVISOR_WEB_SEARCH_URL`, `TOURVISOR_WEB_LOGIN`, `TOURVISOR_WEB_PASSWORD` | Tourvisor web UI (Selenium). |
| `TOURVISOR_CART_URL` (default `https://tourvisor.ru/xml/cart2.php`), `TOURVISOR_MANAGER_ID`, `TOURVISOR_SELECTION_REFERRER` (default `https://dscv.ru/`) | Tourvisor cart API for link creation. |
| `TOURVISOR_DICT_REL_PATH` | Path to `dicts.json`. |

New config values should be added to `config.yaml`, read in `dependencies.py`, and passed into the
relevant manager's constructor (prefer `config.get(KEY, default)` for optional ones).

---

## 6. HTTP API (`api/router.py`)

All endpoints are `POST` with a JSON body. Non-JSON bodies → `422 "Unprocessable Entity"`.

### 6.1 `POST /build_selection` — asynchronous selection (main endpoint)

The `type` field selects the operation. Building a selection takes from tens of seconds to a few
minutes, so the caller submits a job and then polls.

**a) Submit** — `{"type": "get_selection", "text": "<client message in Russian>"}`
→ `200 {"status": "accepted", "job_id": "<hex>"}`

**b) Poll status** — `{"type": "status_update", "job_id": "..."}`

| Response | Meaning |
|---|---|
| `202 "Processing"` | status `accepted` or `processing` |
| `200 "Done"` | result ready |
| `500 "Couldn't find tours due to an error on server side"` | job failed |
| `422 "No job_id field is provided"` / `"No such job_id"` / `"Unknown job_id"` | bad input or job expired |

**c) Get result** — `{"type": "result", "job_id": "..."}`

- `202 "Result not ready"` — no result yet (note: also returned forever for a **failed** job, since failed jobs have no `result`).
- `200` with a selection:
  ```json
  {
    "selection": "<Russian text: intro + link + up to 4 tours>",
    "params_processed": {"api_params": {...}, "web_params": {...}},
    "hotels": ["HOTEL NAME 1", "HOTEL NAME 2", "..."]
  }
  ```
- `200` with no tours: `{"selection": null, "reason": "NO_TOURS_FROM_DEPARTURE" | "NO_TOURS_FOUND", "params_processed": {...}}`

Any other `type` → `422 "Invalid request type field"`.

### 6.2 `POST /get_params` — synchronous parameter extraction
Body `{"text": "..."}`. Runs both GPT prompts, maps them, and returns only the allowed keys of
`web_params`: `departure, country, regions, subregions, date_from, date_to, nights_from, nights_to,
adults, adults_more_than_n, child, child_age_1..3, services`. Missing values → `null`.
Errors → `500` with message.

### 6.3 `POST /get_services` — synchronous services extraction
Body `{"text": "..."}`. Returns the raw GPT JSON from the services prompt (keys are Russian service
names). Errors → `500`.

### 6.4 `POST /webhook` — Telegram updates
Parses a Telegram `Update` and hands it to the aiogram dispatcher in a background task; always
returns `200 "ok"`.

---

## 7. Job queue (`api/services/user_queues.py`)

- `job_queue`: `asyncio.Queue` of `(job_id, payload)`.
- `result_store`: `dict[job_id] → {"status", "result"?, "error"?, "_ts"}`. Entries older than
  1 hour are evicted whenever a new job is enqueued.
- `enqueue_job` (run as a FastAPI background task) stores status `accepted` and puts the job on the queue.
- `job_dispatcher` (single long-running task) owns a `ProcessPoolExecutor(max_workers=1)` and handles
  jobs **one at a time**: sets `processing` → calls `process_webhook_selection(payload, pool)` →
  stores `done` + result, or `failed` + error string.

Consequences: jobs are sequential; a restart loses all jobs; the app must run as **one** uvicorn
process (multiple workers would each have their own `result_store`).

---

## 8. The selection pipeline in detail

`process_webhook_selection(payload, pool)` in `api/services/selection_service.py`:

### Step 1 — GPT extraction (`chatgpt/chatgpt_manager.py`)
`build_messages([{"role": "user", "text": text}], "main" | "services")` prepends the matching system
prompt (role `developer`). `send_request` calls `gpt-4o-mini` with `response_format=json_object`
and returns the parsed dict. Both prompts run in parallel via `asyncio.gather`.

- Main prompt output (keys, values usually strings, `"NULL"` when unknown): `departure, country,
  regions, subregions, date_from, date_to` (dd.mm.yyyy), `nights_from, nights_to, adults,
  adults_more_than_n, child, child_age_1..3, stars, meal, min_budget, max_budget, cheapest`.
- Services prompt output: a dict whose **keys** are Russian service names (values are ignored).

The prompts themselves live in `config.yaml`, so changing *what GPT extracts* usually means editing
the prompt there **and** handling the new key in `get_request_params`.

### Step 2 — Mapping (`TourvisorManager.get_request_params(params, services=None)`)
Returns `{"api_params": {...}, "web_params": {...}}`. Rules:

- **Children 16+ become adults** (`promote_minors_16_plus`).
- **departure**: ID from `departures` dict (lower-cased lookup). Web name is normalized to
  Tourvisor's spelling (e.g. `спб/питер → С.Петербург`, `нижний новгород → Н.Новгород`,
  `минеральные воды → Мин.Воды`, etc.). Missing → `None`.
- **country**: ID from `countries` dict.
- **regions**: ID from `regions` dict. If not found: api = `None` (later flagged as "not found"),
  web = `0`. If GPT gave none/`0`: both `0` (= whole country).
- **subregions**: ID from `subregions`; if it's actually a region name and no region was set, it is
  used as the region instead.
- **dates**: past dates rolled forward by a year (`utils/date_helper.py`); if only one side is given
  the other is ±5 days.
- **nights, adults, stars**: passed through. **child / child_age_N**: int, default 0.
- **meal**: api code from `meals`, web code (BB/HB/FB/…) from `meals_web`.
- **min_budget / max_budget / cheapest**: int, default 0.
- **services**: api = comma-joined IDs from `services` dict; web = list of capitalized names.

### Step 3 — Validation
For `None`/`"NULL"` values in `api_params`:
- `departure` missing → return `{"selection": None, "reason": "NO_TOURS_FROM_DEPARTURE", ...}`.
- Any of `country, date_from, date_to, nights_from, nights_to, adults` missing → raise
  `UnprocessableEntityError` (job becomes `failed`).
- `regions`/`subregions` missing → recorded in `params_not_found`; search continues country-wide and
  the final text says so.

### Step 4 — Tour search (`TourvisorManager.search_tours`)
1. GET `TOURVISOR_SEARCH_URL` with credentials and params. Always adds `rating=4` (hotel rating ≥ 4)
   and `hideregular=1`. `priceto = max_budget × 1.15`. Returns a `requestid`. HTTP 204 = no tours.
2. Poll `TOURVISOR_RESULT_URL` (`type=status`) every 5 s until `progress == 100`.
3. If `hotelsfound == 0` → no tours. Otherwise GET `type=result` with `onpage=hotelsfound`.
4. Up to 5 attempts on network errors/timeouts (10 s per request).
5. Returns `(selection_text, hotel_names, tour_ids)` or `(None, None, None)`.

If nothing is found, the dates are widened by 4 days each way (never before today) and the search
repeats once (`extended_dates = 1`). Still nothing → `reason: "NO_TOURS_FOUND"`.

### Step 5 — Formatting (`TourvisorManager.create_selection`)
- Uses the first (cheapest) tour of each hotel.
- Order: as returned if `cheapest` is set, otherwise reversed (more expensive first).
- Takes at most **4** hotels; when a budget is set, at most 2 tours at or above the budget are allowed.
- Each entry: курорт, ночей, дата вылета, отель, звёзды, питание, стоимость.
- Adds a note if only 1–3 hotels were found.
- `KeyError` anywhere here = unexpected Tourvisor response → `InternalServerError`.

### Step 6 — Selection link
1. **Primary: cart API** (`get_selection_link_api`) — for each `tour_id`, GET `TOURVISOR_CART_URL`
   with `action=add, managerid, tourid, cartid, referrer`; the first call creates a cart, later calls
   add to it. Returns `info.share.link` or `{referrer}#tvcartid={cartid}`. Requires
   `TOURVISOR_MANAGER_ID > 0`.
2. **Fallback: Selenium clicker** (`get_selection_link`) — only if the cart API raised. Runs in the
   process pool with a 180 s timeout. Opens headless Chrome with the persistent profile in
   `selenium/`, logs into `pro.tourvisor.ru` if needed, sets every filter in the UI (departure,
   country, calendar dates, nights, tourists/child ages, stars, meal, rating 4, services, region),
   ticks the hotels from the search result, sets budget, searches, adds each result to the cart,
   reads the cart ID, resets the cart, and returns `https://dscv.ru/#tvcartid=<id>`. It is fragile and
   depends on Tourvisor's CSS class names (`TV...`); most "fix on clicker" commits are about this.

### Step 7 — Final text (`process_webhook_selection_link`)
Prepends Russian notes (region broadened / dates widened), then
*"Вот подборка туров … {link}\nСсылка не откроется с VPN…\nНиже для удобства дублирую текстом:"*
followed by the tour list. If link creation failed: *"К сожалению, не удалось сформировать ссылку…"*
plus the text. Returns `{"selection", "params_processed", "hotels"}`.

### Diagram

```
Client/CRM ──POST /build_selection {get_selection}──► router ──► enqueue_job ──► job_queue
                                                                                   │
                                     job_dispatcher (one at a time) ◄──────────────┘
                                                │
                       ┌────────────────────────┴───────────────────────┐
                       ▼                                                ▼
          GPT "main" prompt                                   GPT "services" prompt
                       └──────────────► get_request_params ◄────────────┘
                                         (dicts.json lookup)
                                                │
                                         validation
                                                │
                              Tourvisor search API (poll until 100%)
                                   │ none → widen dates ±4, retry once
                                                │
                                        create_selection (≤4 hotels)
                                                │
                         cart API link ──fail──► Selenium clicker (process pool)
                                                │
                                   result_store[job_id] = done
Client/CRM ──POST {status_update}/{result}──► router reads result_store
```

---

## 9. Telegram bot path (`api/services/telegram_bot_service.py`)

aiogram handlers registered on `tg_manager.dp`:
- `/start`, `/help` → `REPLY_START_MESSAGE`.
- Text message → same pipeline as above (main prompt only, no services, no job queue), replies with
  the selection or one of the `REPLY_*` texts.
- Any non-text content → `REPLY_WRONG_TYPE`.

The bot uses a custom Telegram API server (`WORKER_URL`, e.g. a proxy) and webhook mode.

---

## 10. Known issues and pitfalls

1. **Telegram handlers are not active**: `telegram_bot_service` is never imported, so its decorators
   never register. To enable, import it in `main.py` (e.g. `import api.services.telegram_bot_service  # noqa: F401`).
2. **Webhook secret not verified**: `/webhook` does not check the `X-Telegram-Bot-Api-Secret-Token`
   header against `WEBHOOK_SECRET`.
3. **Stale "today" in GPT prompt**: `DATE_PLACEHOLDER` is filled once at startup, so relative
   dates drift on a long-running server.
4. **Selenium timeout doesn't kill the worker**: `asyncio.wait_for` stops waiting, but the single
   pool worker keeps running and blocks later fallbacks.
5. **In-memory, single-process state**: restarts lose jobs; don't run multiple uvicorn workers.
6. **Failed jobs**: `result` returns `202 "Result not ready"` forever; only `status_update` reports failure. The error message is stored but never returned.
7. `/get_params` and `/get_services` return 500 (not 422) for a missing `text`.
8. `get_selection_link` hardcodes `https://dscv.ru/` instead of `selection_referrer`.
9. Logic is duplicated between `selection_service.py` and `telegram_bot_service.py`; changes to the
   pipeline usually need to be made in both (or refactored into a shared function).

---

## 11. Conventions for new code

- **Async first**: network I/O uses `aiohttp` via `session_manager.session` (never create new sessions per request). Blocking work (Selenium) goes into the process pool.
- **Where code goes**:
  - New endpoint → `api/router.py`; keep the handler thin and put logic in a new `api/services/<name>_service.py`.
  - Tourvisor-related logic → method on `TourvisorManager`.
  - GPT-related logic → `ChatGPTManager` (new prompt = new config key + new `request_type` in `build_messages`).
  - New lookup tables → a new top-level key in `dicts.json`, loaded in `TourvisorManager.populate_dicts`. Keys are **lower-case Russian**; values are Tourvisor IDs as strings.
  - New settings/secrets → `config.yaml` + `dependencies.py`.
- **Errors**: services raise `InternalServerError` (→ 500) or `UnprocessableEntityError` (→ 422 / failed job); the router turns them into `PlainTextResponse`. Log with `logger` (`info` for requests, `warning` for degraded results, `error` with `exc_info=True` for failures).
- **Endpoint style**: the existing endpoints parse JSON manually with the same `JSONDecodeError` fallback block and return `JSONResponse` / `PlainTextResponse`; follow that pattern for consistency.
- **Dates** are strings `dd.mm.yyyy` everywhere; use `TourvisorManager.add_days/subtract_days` and `utils/date_helper.py`.
- **Missing values** from GPT come as `"NULL"` strings or `None`; always handle both.
- **Style**: type hints on all functions, double quotes, f-strings, Black-like formatting, few comments.
- **Secrets**: never print or commit `config.yaml` values.

---

## 12. Running locally

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
# create api/core/config.yaml with all keys from §5
python main.py            # serves on http://0.0.0.0:8000
```

Requirements: Chrome + chromedriver available for the Selenium fallback; outbound access to
OpenAI, Tourvisor and the Telegram worker URL. On startup the app calls Telegram to set the webhook,
so a valid bot token is needed even if you only use the HTTP API.

Example:
```bash
curl -X POST localhost:8000/build_selection -H 'Content-Type: application/json' \
  -d '{"type":"get_selection","text":"Турция, июль, 2 взрослых, из Москвы, 7-10 ночей"}'
curl -X POST localhost:8000/build_selection -H 'Content-Type: application/json' \
  -d '{"type":"result","job_id":"<job_id>"}'
```
