# Backend API

Django + Django REST framework. Every endpoint is under `/api/`, takes and returns JSON,
and needs no login.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health/` | Uptime check; calls no provider. |
| GET | `/api/geocode/?q=<text>` | Up to 5 US places for the autocomplete, with their time zones. |
| POST | `/api/trips/weather-plan/` | The Open-Meteo requests the browser makes for this trip (see below). |
| POST | `/api/trips/analyze/` | Routes, weather risk at each checkpoint's ETA, ranking and the 0–48 h corridor heatmap. |

### Where the weather comes from

The browser fetches the forecasts from Open-Meteo itself, then sends them with the
analysis request. Open-Meteo's free tier limits calls per IP address. A free host's
outgoing addresses are shared with many other apps, so the server's own requests are
refused (HTTP 429) most of the time, while each visitor's browser has an address of its
own. Open-Meteo needs no key and allows cross-origin requests.

1. `POST /api/trips/weather-plan/`, with the same body as the analysis. The backend
   finds the routes and the weather cells along them, and answers with the requests to
   make:

   ```json
   {"url": "https://api.open-meteo.com/v1/forecast",
    "requests": [{"cells": [{"lat": 41.9, "lon": -87.6}, …], "params": {"latitude": "41.9,…", …}}]}
   ```

   Each request covers up to 200 cells, listed in the order Open-Meteo answers them.
2. The browser makes the requests. A request that fails is skipped.
3. `POST /api/trips/analyze/`, with the trip and `weather_forecasts`: one
   `{lat, lon, forecast}` per cell, where `forecast` is Open-Meteo's answer for that
   cell (`utc_offset_seconds`, `hourly_units`, `hourly`).

Things to know:

* The routing provider's answers are kept for 10 minutes, so the analysis gets the same
  routes and cells as the plan without calling TomTom again.
* The backend checks each supplied forecast like its own: units, hours, and numbers
  only. A cell that is missing or fails the checks is fetched by the server. If that
  fails too, the cell is Unknown, and if no cell has a forecast, the analysis says why
  in a `weather_unavailable` warning.
* Supplied forecasts are never written to the server's cache, so one visitor's data
  can't reach another visitor's analysis. A visitor can only change the weather of
  their own analysis.
* Without `weather_forecasts`, the server fetches all the weather itself, as before.
* Chicago to Denver is 239 cells in 2 requests, and the analysis request is about
  470 KB. Requests over 2.5 MB (`DATA_UPLOAD_MAX_MEMORY_SIZE`) get 413.

### POST /api/trips/analyze/

Request (places come from `/api/geocode/`):

```json
{
  "origin": {"label": "Chicago, IL", "lat": 41.8781, "lon": -87.6298},
  "destination": {"label": "Denver, CO", "lat": 39.7392, "lon": -104.9903},
  "departure_time": "2026-12-08T08:00:00-06:00",
  "load_weight_lb": 35000,
  "checkpoint_interval_miles": 25,
  "include_rest_breaks": false
}
```

`include_rest_breaks` is optional and defaults to `false`. When it is `true`, the
ETAs include approximate rest stops (see `rest_stops` below).

The request is rejected with 400 when:

* a place is outside the US;
* the two places are less than 1 mile apart;
* `departure_time` has no UTC offset, or an offset that doesn't match the origin's time zone;
* the departure is more than 15 minutes in the past or more than 7 days ahead;
* `load_weight_lb` is 0 or less, or above 200,000;
* `checkpoint_interval_miles` is not 10, 25 or 50;
* `include_rest_breaks` is anything but JSON `true` or `false` (`"true"` and `1` are refused);
* `weather_forecasts` is not a list of `{lat, lon, forecast}` objects, or has more items
  than `WEATHER_LOCATION_BUDGET`.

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
* `rest_stops` lists the route's stops when the trip includes rest breaks, and is empty otherwise. Each stop is `{kind, start_time, duration_seconds, distance_from_start_miles}`. A `break` is 30 minutes after 8 hours of driving, and a `rest` is 10 hours after 11; then the cycle repeats. This is an approximation of the US hours-of-service rules, not a compliance plan. `duration_seconds` on the route stays the driving time. `arrival_time`, the checkpoint ETAs, their forecast hours and `positions_by_hour` include the stops (the truck stays put during a stop), and the weather is fetched up to the later arrival.
* `corridor.risk_score[point][hour]` is a risk score from 0 to 4, or `null`. `corridor.hours[0]` is the departure hour in UTC.
* `warnings[]` items are `{code, severity, message}`. `severity` is `info`, `warning` or `danger`.

## Errors

Every error uses the same shape:

```json
{"error": {"code": "invalid_request", "message": "…", "fields": {"origin.lat": ["…"]}}}
```

`fields` is present only for validation errors. Nested fields use dotted names, and list
items their index (`weather_forecasts.0.lat`).

| Status | `code` | When |
| --- | --- | --- |
| 400 | `invalid_request`, `parse_error` | Invalid input or malformed JSON. |
| 413 | `request_too_large` | The request body is over 2.5 MB. |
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
visit wakes it up: the browser shows Render's loading page, then the app. Measured on
2026-12-08 after 18 idle minutes, the first page took 25 s (0.6 s once awake); Render
says it can take up to about a minute. After that it answers at normal speed. The free plan has 0.1 CPU and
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
* **In-memory cache.** Forecasts, routes and geocoding answers are cached in each gunicorn worker
  process (`LocMemCache`), not shared between workers, and are lost on restart. A
  second worker may fetch a forecast the first one already has. For one small service
  this costs a few extra weather calls, which is acceptable; a shared cache (Redis) would
  remove it. With more than one worker, the analysis may run on another worker than
  its weather plan and ask TomTom for the routes again. They can differ slightly, and
  the server then fetches the cells the browser did not. Render runs one worker
  (`render.yaml`), so this does not happen there.
* **Database.** None is used. SQLite stays configured only because Django needs one, and
  no migrations are required.
