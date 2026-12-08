# Backend API

Django + Django REST framework. Every endpoint is under `/api/`, takes and returns JSON,
and needs no login.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health/` | Uptime check; calls no provider. |
| GET | `/api/geocode/?q=<text>` | Up to 5 US places for the autocomplete, with their time zones. |
| POST | `/api/trips/analyze/` | Routes, weather risk at each checkpoint's ETA, ranking and the 0–48 h corridor heatmap. |

### POST /api/trips/analyze/

Request (places come from `/api/geocode/`):

```json
{
  "origin": {"label": "Chicago, IL", "lat": 41.8781, "lon": -87.6298},
  "destination": {"label": "Denver, CO", "lat": 39.7392, "lon": -104.9903},
  "departure_time": "2026-12-08T08:00:00-06:00",
  "load_weight_lb": 35000,
  "checkpoint_interval_miles": 25
}
```

The request is rejected with 400 when:

* a place is outside the US;
* the two places are less than 1 mile apart;
* `departure_time` has no UTC offset, or an offset that doesn't match the origin's time zone;
* the departure is more than 15 minutes in the past or more than 7 days ahead;
* `load_weight_lb` is 0 or less, or above 200,000;
* `checkpoint_interval_miles` is not 10, 25 or 50.

**Response contract.** The 200 response is defined by the JSON Schema in
[`trips/api/schema/analyze_response.schema.json`](trips/api/schema/analyze_response.schema.json).
The frontend's TypeScript types are generated from this file, and the API tests check
every response against it. If you change the response, update the schema in the same
change.

Things to know about the response:

* Coordinates are `[lon, lat]`.
* `null` means unknown and is never zero. A risk is `"Unknown"` when there is no forecast for it.
* `routes` are listed in the provider's order. `rank` 1 is the recommended route.
* If the routing provider returns fewer than 3 routes, the backend asks it again through a via-point beside the fastest route, once on each side. A new route is added only if all of these hold:
  * it is at most 1.5× the length of the fastest route;
  * less than 80% of it runs along a route already shown;
  * it stays in the US.

  Added routes have `source: "via_point_alternative"`. If fewer than 3 routes remain, a `fewer_routes` warning says "Only N route options available".
* `geometry` is simplified for the map (at most 1,500 points). All calculations use the full route.
* Each checkpoint's `forecast_hours` names the UTC hours its weather was read from: `wind` is the hour nearest the ETA (half past rounds up); `totals` (rain, snow, gusts) is the hour that closes the ETA's hour, because an hourly total stamped T covers T−1h to T.
* `positions_by_hour[h]` is the truck's position at departure + `h` hours, for the forecast slider.
* `corridor.risk_score[point][hour]` is a risk score from 0 to 4, or `null`. `corridor.hours[0]` is the departure hour in UTC.
* `warnings[]` items are `{code, severity, message}`. `severity` is `info`, `warning` or `danger`.

## Errors

Every error uses the same shape:

```json
{"error": {"code": "invalid_request", "message": "…", "fields": {"origin.lat": ["…"]}}}
```

`fields` is present only for validation errors. Nested fields use dotted names.

| Status | `code` | When |
| --- | --- | --- |
| 400 | `invalid_request`, `parse_error` | Invalid input or malformed JSON. |
| 422 | `no_route` | No truck route exists between the places. |
| 422 | `cannot_analyze` | Valid input that the analysis can't handle, such as too many checkpoints for the weather budget. |
| 503 | `provider_unavailable` | The routing provider timed out, is down, or its quota is used up. Try again later. |
| 502 | `provider_error` | The routing provider sent a response we can't use. |

A weather outage is not an error. The analysis returns 200 with every risk Unknown and a
`weather_unavailable` warning.

## Development

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest      # tests (no live API calls)
.venv/Scripts/ruff check . && .venv/Scripts/mypy
```

Copy `.env.example` to `.env`. With `ROUTING_PROVIDER=fixture` and `DJANGO_DEBUG=true`,
routes come from recorded responses and are labelled "DEV FIXTURE". Open-Meteo needs no key.

## Production

One service serves everything on one origin, so there is no CORS:

* Django answers `/api/...`.
* WhiteNoise serves the React build (`frontend/dist`): `/assets/*`, `/favicon.svg`.
* Any other path without a file extension gets the app's `index.html` (`spa/`).

The repository's [`Dockerfile`](../Dockerfile) builds the frontend, then a Python image
that runs it with gunicorn. Any host that runs a container can use it.

### Build and run it locally

```bash
docker build -t spotter-routing .
docker run --rm -p 8000:8000   -e DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')"   -e ALLOWED_HOSTS=localhost,127.0.0.1   -e ROUTING_PROVIDER=tomtom -e ROUTING_API_KEY=<your TomTom key>   -e DJANGO_SECURE_SSL_REDIRECT=false   spotter-routing
```

Open http://localhost:8000. `DJANGO_SECURE_SSL_REDIRECT=false` is only for this local
HTTP run: on a host, TLS ends at the host's proxy and the redirect stays on.

The container first runs `manage.py check --deploy --fail-level WARNING`. It stops,
before serving anything, if the configuration is unsafe or the frontend build is missing.

### Environment variables

`DJANGO_DEBUG` is false unless set. Set these on the host, never in the image or the
repository:

| Variable | Required | Notes |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | yes | A long random value, such as `secrets.token_urlsafe(50)`. |
| `ALLOWED_HOSTS` | yes, except on Render | The app's host name(s), comma-separated. On Render, its `RENDER_EXTERNAL_HOSTNAME` is added on its own. |
| `ROUTING_PROVIDER` | yes | `tomtom`. The `fixture` provider is refused when `DJANGO_DEBUG` is false. |
| `ROUTING_API_KEY` | yes | The TomTom key. |
| `PORT` | set by most hosts | Default 8000. |
| `WEB_CONCURRENCY` | no | gunicorn worker processes. Default 2. |
| `GUNICORN_THREADS` | no | Threads per worker. Default 4: the analysis mostly waits on providers. |
| `GUNICORN_TIMEOUT` | no | Seconds. Default 60, the same as the frontend's limit for an analysis. |
| `DJANGO_SECURE_HSTS_SECONDS` | no | Default 3600. Raise it once the site is sure to stay on HTTPS. |
| `FRONTEND_DIST_DIR` | no | The frontend build. Default `../frontend/dist`, where the image puts it. |
| `WEATHER_LOCATION_BUDGET`, `DJANGO_LOG_LEVEL` | no | As in development. |

### Deploy on Render (free)

The app runs on Render's free plan, set up by [`render.yaml`](../render.yaml) at the
repository root. Render builds the `Dockerfile` and serves it over HTTPS at
`https://<service name>.onrender.com`.

1. Sign in at https://render.com with GitHub and give Render access to this repository.
2. In the Dashboard, choose **New > Blueprint** and pick the repository. Render reads
   `render.yaml`.
3. Render asks for two values, stored only in Render:
   * `DJANGO_SECRET_KEY`: a new random value. To make one:
     `python -c "import secrets; print(secrets.token_urlsafe(50))"`. Django's deploy
     check needs at least 50 characters, so Render's own generated value (44) is not used.
   * `ROUTING_API_KEY`: the TomTom key.
4. Apply. The first build takes a few minutes. Each later commit to `main` deploys again.

**The free plan sleeps.** After 15 minutes without a visit, the service stops. The next
visit wakes it up, which takes about a minute: the browser shows Render's loading page,
then the app. After that it answers at normal speed. The free plan has 0.1 CPU and
512 MB of memory. The app runs one gunicorn worker with 4 threads, which used about
90 MB in a full analysis.

**If something goes wrong**

* *Build fails:* the Dashboard's deploy log shows the step. The container refuses to
  start when `manage.py check --deploy` finds a problem, and the log names it, such as a
  missing variable.
* *Every page redirects in a loop:* that would mean the proxy doesn't send
  `X-Forwarded-Proto`. Set `DJANGO_SECURE_SSL_REDIRECT=false`; Render redirects HTTP to
  HTTPS itself.

### Things to know

* **Caching.** `/assets/*` files have a content hash in their name and are cached for
  good (`max-age` of 10 years, `immutable`). The page itself (`index.html`) is `no-cache`, so a new deploy shows
  up on the next visit. The image holds gzip copies of the build, and WhiteNoise sends
  them to browsers that accept gzip.
* **Compression.** API responses are gzipped for browsers that accept it
  (`GZipMiddleware`). The Chicago to Denver analysis goes from about 180 KB to about
  40 KB. Responses under 200 bytes, such as the health check, are sent as they are. The
  BREACH attack needs a secret in a compressed response next to text the attacker
  chooses; these responses carry no CSRF token, session, cookie or key.
* **Health check.** `GET /api/health/` calls no provider and is exempt from the HTTPS
  redirect, so a host's plain-HTTP health check gets 200, not 301.
* **In-memory cache.** Forecasts and geocoding answers are cached in each gunicorn worker
  process (`LocMemCache`), not shared between workers, and are lost on restart. A
  second worker may fetch a forecast the first one already has. For one small service
  this costs a few extra weather calls, which is acceptable; a shared cache (Redis) would
  remove it.
* **Database.** None is used. SQLite stays configured only because Django needs one, and
  no migrations are required.
