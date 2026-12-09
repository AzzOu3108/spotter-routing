# Weather-Aware Truck Routing

A React + Django web app that helps a truck driver choose the safest of three routes,
based on the weather along each route at the time the truck gets there, the load
weight and the travel time.

**Live app:** https://spotter-routing-7zyi.onrender.com. It runs on Render's free plan,
which sleeps after 15 minutes without visits. The first visit after that waits while it
wakes up: 25 seconds when measured (2026-12-08), up to about a minute by Render's account.

**Source:** https://github.com/AzzOu3108/spotter-routing

![Chicago to Denver: three routes, checkpoints coloured by risk, the weather corridor and the forecast slider](docs/images/chicago-to-denver.png)

## What it does

1. The driver enters the origin and destination (US places, picked from suggestions), the
   departure date and time (in the origin's time zone), the load weight and how often to
   check the weather: every 10, 25 or 50 miles.
2. The app gets 3 truck routes from TomTom. If TomTom returns fewer, it looks for real
   alternatives through a point beside the fastest route.
3. It places checkpoints along each route and estimates when the truck reaches each one.
4. It reads the hourly forecast for each checkpoint at that arrival time and classifies
   wind, rain and snow with the assessment's risk and load rules.
5. It ranks the routes by the assessment's order (fewest Severe miles, fewest High miles,
   lowest average risk, shortest time), recommends one and says why.
6. The map shows every route, its checkpoints coloured by risk, and a weather heatmap
   around the routes. A slider moves the heatmap and the trucks from departure to +48 h.

## How it works

```mermaid
flowchart LR
  subgraph Browser
    UI[React app<br/>form, cards, map, slider]
  end
  subgraph Django["Django (one service)"]
    API[API views<br/>validate, call a service]
    SVC[Services<br/>analyze_trip, plan_weather, places]
    DOM[Domain<br/>checkpoints, ETAs, risk,<br/>ranking, corridor]
    PRV[Providers<br/>TomTom, Open-Meteo,<br/>caches]
  end
  UI -- "1. POST /api/trips/weather-plan/" --> API
  UI -- "2. GET forecasts" --> OM[(Open-Meteo)]
  UI -- "3. POST /api/trips/analyze/<br/>with the forecasts" --> API
  API --> SVC --> DOM
  SVC --> PRV
  PRV --> TT[(TomTom<br/>routing, geocoding)]
  PRV -. "cells the browser<br/>could not fetch" .-> OM
```

- **Domain** (`backend/trips/domain/`) holds every rule as pure Python: no Django, no
  HTTP. It is where the assessment's rules and our decisions live, each one labelled
  `ASSESSMENT REQUIREMENT` or `IMPLEMENTATION DECISION` in the code. A test
  (`trips/tests/test_domain_imports.py`) fails if a domain module imports anything
  but the standard library, `timezonefinder` or the domain itself.
- **Services** (`backend/trips/services/`) order the steps and collect warnings.
- **Providers** (`backend/trips/providers/`) talk to TomTom and Open-Meteo behind small
  interfaces, so the domain never depends on a vendor.
- **API** (`backend/trips/api/`) is thin: validate the request, call a service, write
  JSON. The response is defined by a JSON Schema, and the frontend's types are generated
  from it.
- **Frontend** (`frontend/src/`) is one folder per feature: trip form, route cards,
  map, forecast slider, checkpoint panel.
- **One service in production.** Django serves the API and the React build on one
  origin, so there is no CORS. A Docker image runs on Render.

The browser fetches the weather itself because Open-Meteo's free tier limits calls per
IP address, and the free host's shared address is refused most of the time. Details:
[backend/README.md](backend/README.md#where-the-weather-comes-from).

## Run it locally

You need Python 3.13 or later and Node.js 22.12 or later. Open-Meteo needs no key. Real
routes need a TomTom API key (free tier, no card); without one, the app runs on the dev
fixture below.

**Backend** (port 8000):

```bash
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt   # macOS/Linux: .venv/bin/pip
cp .env.example .env                                # starts in dev-fixture mode
.venv/Scripts/python manage.py runserver            # macOS/Linux: .venv/bin/python
```

**Frontend** (port 5173, in a second terminal):

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. Vite forwards `/api/...` to Django.

**Dev fixture or real routes.** The copied `.env` has `ROUTING_PROVIDER=fixture` and
`DJANGO_DEBUG=true`: routes come from recorded TomTom answers for two trips (Chicago to
Denver, Chicago to Milwaukee), and every result is labelled "DEV FIXTURE". The app
refuses this mode when `DJANGO_DEBUG` is off. For real routes anywhere in the US, set
`ROUTING_PROVIDER=tomtom` and `ROUTING_API_KEY=<your key>`.

**Tests and checks:**

| Where | Command | What runs |
| --- | --- | --- |
| `backend/` | `.venv/Scripts/python -m pytest` | 930 tests: domain rules and its import guard, providers (recorded answers, no live calls), API, settings |
| `backend/` | `.venv/Scripts/ruff check . && .venv/Scripts/mypy` | Lint, and strict type checking of the domain, providers and services |
| `frontend/` | `npm test` | 333 tests (Vitest, Testing Library) |
| `frontend/` | `npm run typecheck && npm run lint && npm run build` | TypeScript, oxlint, production build |

More: [backend/README.md](backend/README.md) (API, errors, production and the Render
deploy) and [frontend/README.md](frontend/README.md) (UI behaviour, map, slider).

## API in short

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health/` | Uptime check |
| GET | `/api/geocode/?q=<text>` | Up to 5 US places, with their time zones |
| POST | `/api/trips/weather-plan/` | The Open-Meteo requests the browser makes for a trip |
| POST | `/api/trips/analyze/` | Routes, checkpoint risks, ranking, recommendation, corridor heatmap |

```bash
curl -X POST http://localhost:8000/api/trips/analyze/ \
  -H "Content-Type: application/json" \
  -d '{"origin": {"label": "Chicago, IL", "lat": 41.8781, "lon": -87.6298},
       "destination": {"label": "Denver, CO", "lat": 39.7392, "lon": -104.9903},
       "departure_time": "2026-12-10T08:00:00-06:00",
       "load_weight_lb": 35000,
       "checkpoint_interval_miles": 25,
       "include_rest_breaks": false}'
```

Without `weather_forecasts`, the server fetches the weather itself. The response
contract is [`analyze_response.schema.json`](backend/trips/api/schema/analyze_response.schema.json).
Every error has one shape: `{"error": {"code", "message", "fields"?}}`.

## The assessment's rules, as implemented

These come straight from Spotter's assessment and are applied as written:

- **Wind:** under 25 mph Low, 25–34 Moderate, 35–44 High, 45–54 Severe, 55 and above
  No Travel.
- **Rain (in/hr):** under 0.10 Low, 0.10–0.25 Moderate, 0.25–0.50 High, 0.50–1.00
  Severe, above 1.00 No Travel.
- **Snow (in/hr):** under 0.5 Low, 0.5–1.0 Moderate, 1.0–2.0 High, 2.0–3.0 Severe,
  above 3.0 No Travel.
- **Load rules:** 55 mph and above is No Travel for any load; 45–54 mph with more than
  30,000 lb is No Travel; 35–44 mph with more than 40,000 lb is Severe.
- **Recommendation:** fewest Severe miles, then fewest High miles, then lowest average
  risk, then shortest travel time.
- **Inputs and outputs:** 3 route options, weather every 10, 25 or 50 miles at the
  truck's estimated arrival time, and a corridor heatmap with a 0–48 h slider.

## Implementation decisions

The assessment leaves the points below open. Each is **our decision, not a Spotter
rule**. The code marks each one `IMPLEMENTATION DECISION` where it is applied.

### Risk

| Question the assessment leaves open | Our decision | Code |
| --- | --- | --- |
| Which band gets a shared boundary (0.25 in/hr is both Moderate and High)? | The higher band: 0.25 is High, 1.0 snow is High. Except the top: rain 1.00 and snow 3.0 stay Severe, because No Travel is written "> 1.00" and "> 3.0". | `domain/risk.py` |
| Wind is written in whole numbers (25–34, 35–44). Where does 34.5 mph go? | Each band runs up to the next one's lower bound: 34.9 is Moderate, 35 is High. | `domain/risk.py` |
| Are thresholds compared exactly? | Yes, without rounding, using decimal arithmetic. In floating point, 0.01 + 0.09 is 0.0999…, which would wrongly be Low. | `domain/risk.py` |
| Is "more than 30,000 lb" strict? Which wind band does a load rule use? | Strict: exactly 30,000 or 40,000 lb doesn't trigger it. The wind bands are the same as the risk table's. A load rule only ever raises the level. | `domain/risk.py` |
| How do wind, rain and snow combine into one checkpoint risk? | The worst of the three. | `domain/risk.py` |
| What if a forecast value is missing? | The variable is Unknown, never Low, and one Unknown variable makes the checkpoint Unknown. The exception is a known No Travel, which stays No Travel, since nothing can be worse. | `domain/risk.py` |
| What is "rain" in Open-Meteo's data? | `rain + showers` for that hour. Both are liquid precipitation that Open-Meteo reports separately. | `domain/risk.py` |

### Checkpoints, ETAs and forecast hours

| Question | Our decision | Code |
| --- | --- | --- |
| Where do checkpoints go? | Every 10/25/50 miles from the start, plus the start and the destination. | `domain/checkpoints.py` |
| How are checkpoints numbered? | The start is 0, the checkpoint at k × interval is k, and the destination takes the next number. | `domain/checkpoints.py` |
| How many miles does a checkpoint stand for? | The midpoint rule: from halfway to the previous checkpoint to halfway to the next. The miles add up exactly to the route's length. | `domain/checkpoints.py` |
| How is the arrival time estimated? | From TomTom's per-section travel times along the route, so slow and fast stretches count. If those are missing or malformed, by distance at the route's average speed. | `domain/eta.py`, `providers/routing/tomtom_parser.py` |
| Are rest breaks included? | Not by default: continuous driving, and a route over 11 hours of driving (the FMCSA limit) gets a notice. Ticking "Include rest breaks" adds an approximation of the US hours-of-service rules: a 30-minute break after 8 hours of driving, a 10-hour rest after 11, then the cycle again. A stop is added only if driving goes on after it. The checkpoint ETAs, their forecast hours, the arrival and the truck markers all include the stops. This is an approximation, not a compliance plan: the 14-hour duty window, the 60/70-hour weekly limits and where a truck can actually park are not modelled. | `domain/eta.py` |
| Which forecast hour applies at 14:20? | Rain and snow are hourly totals, and a value stamped 15:00 covers 14:00–15:00, so 14:20 uses 15:00. Wind is instantaneous and uses the nearest hour (14:30 rounds up). Hours outside the forecast stay Unknown; no neighbouring hour is substituted. | `domain/forecast_hour.py` |
| Whose distance counts? | TomTom's reported distance. The route line is scaled to it, so checkpoint miles match what the card shows. | `domain/geo.py` |

### Ranking and recommendation

| Question | Our decision | Code |
| --- | --- | --- |
| No Travel miles aren't in the assessment's list. | They are compared first, before Severe miles, for safety. | `domain/ranking.py` |
| How is "average risk" computed? | Scores Low 0, Moderate 1, High 2, Severe 3, No Travel 4, averaged by miles over checkpoints with a forecast. | `domain/ranking.py` |
| When are two routes tied? | Values are compared as shown on screen (rounded to 0.1 mile and 0.1 score), so a tie on screen is a tie in the ranking and travel time decides. The provider's order breaks any remaining tie. | `domain/ranking.py` |
| A route with missing forecasts? | Its unknown miles are shown separately and left out of the average. More than 10% unknown flags it "Incomplete forecast", and the recommendation says so. It isn't demoted. | `domain/ranking.py` |
| The recommendation's reason | Names the first rule on which the recommended route beats the runner-up, with both values. | `domain/ranking.py` |

### Routes

| Question | Our decision | Code |
| --- | --- | --- |
| TomTom returns fewer than 3 routes | It is asked again for real routes through a point beside the fastest route, at 15% of the route's length to each side. A new route is kept only if it is at most 1.5× the fastest route, less than 80% of it overlaps a route already kept, and it stays in the US (checked every 25 km). Routes are never invented. | `domain/alternatives.py`, `services/route_alternatives.py` |
| TomTom's own alternatives longer than 1.5× | Kept: they are real truck routes, and the ranking puts safety first. The 1.5× rule applies only to via-point routes. | `services/route_alternatives.py` |
| Map lines | Simplified to at most 1,500 points per route for drawing (Ramer–Douglas–Peucker). All calculations use the full route. | `domain/simplify.py` |
| Earth model | A sphere with the mean radius: within about 0.3% of the ellipsoid for US trips, far below the uncertainty of the weather. | `domain/geo.py` |

### Weather corridor and the slider

| Question | Our decision | Code |
| --- | --- | --- |
| What is the "trip corridor"? | A band around every route: points every 16 km along the road and 20 and 40 km to each side, snapped to a lat/lon grid that the three routes share. | `domain/corridor.py` |
| How much weather is requested? | At most 250 locations per analysis (`WEATHER_LOCATION_BUDGET`), checkpoints first. When they don't fit, the grid gets coarser (0.1° up to 2°), never randomly thinned. Long trips therefore get a coarser heatmap, and the legend says how coarse. | `domain/corridor.py` |
| Which forecast hours are fetched? | One window for everything: from the departure hour to the later of +48 h and the last arrival. | `domain/corridor.py` |
| What does the slider show? | The risk at each corridor point at departure + N hours, using the same risk rules and load rules as the checkpoints. The route ranking and checkpoint colours use each checkpoint's arrival-time forecast and don't move with the slider. | `domain/corridor.py`, `frontend/README.md` |
| How is the heatmap drawn? | One MapLibre heatmap layer per risk level, stacked, so no place shows a level that no nearby point has. Moving the slider only changes paint properties: no new data and no request. | `frontend/src/features/map/corridorHeat.ts` |
| Trucks on the slider | One marker per route, at where the truck would be at that hour. | `domain/eta.py` |

### Inputs and scope

| Question | Our decision | Code |
| --- | --- | --- |
| Which places? | US only. A place must be inside the US and in a US time zone. | `domain/timezones.py` |
| Which time zone is the departure time in? | The origin's. The request carries its UTC offset, and a time that doesn't exist (clocks moving forward) is refused. | `domain/timezones.py` |
| How far ahead can a trip depart? | From 15 minutes ago to 7 days ahead. | `domain/timezones.py` |
| Load weight limits | More than 0 and at most 200,000 lb, a sanity cap well above the 80,000 lb legal limit, to catch typos. | `api/serializers.py` |
| A picked place's label | Not geocoded again: the backend checks its coordinates and finds their time zone. | `api/serializers.py` |
| Where is the weather fetched? | By the browser, which then sends it with the analysis. The server checks it like its own data and never shares it with other visitors. | `providers/weather/supplied.py` |

## Providers

- **TomTom** (routing and geocoding). Chosen after a spike on 2026-12-07:
  - It returned 3 real truck routes for all 8 US trips tried, in 1.3–3.2 s, including
    Chicago to Denver (1,006 / 1,165 / 1,350 miles).
  - It gives per-section travel times, which make the arrival times accurate.
  - Requests use truck mode, the load weight and commercial status.
  - The free tier has 20,000 routing and 20,000 geocoding requests a month, with no card.
  - HERE was not evaluated (no key).
- **Open-Meteo** (hourly forecasts, no key). The app uses:
  - Fields: `wind_speed_10m` (mph), `rain`, `showers` and `snowfall` (inches per hour),
    and `wind_gusts_10m`, which is shown but not used in the risk rules.
  - Units are checked on every answer.
  - The free API is for non-commercial use (no ads, no subscriptions) and is limited per
    IP address: 600 calls a minute, 5,000 an hour, 10,000 a day. Each location counts as
    a call.
  - Its data is CC BY 4.0 and must be credited next to the weather. The map's credit
    line has "Weather data by Open-Meteo.com", linked to open-meteo.com. It stays when
    the base map fails. On maps 640 px wide or less, an ⓘ button folds the credits away
    and back.
- **OpenFreeMap** (base map, "positron" style). No key and no view limit, and no uptime
  guarantee either. The map shows the OpenMapTiles and OpenStreetMap credits. If the
  tiles fail, routes and weather are drawn on a plain background.

## Known limitations

- **Hours-of-Service breaks are approximate and optional.** By default, arrival times
  assume continuous driving, and routes over 11 hours of driving say so. "Include rest
  breaks" adds a 30-minute break after 8 hours of driving and a 10-hour rest after 11.
  It does not model the 14-hour duty window, the weekly limits, or where to stop, so it
  is not a compliance plan.
- **Truck restrictions** are only what TomTom applies for truck mode, weight and
  commercial status. Height, hazmat and bridge limits are not sent.
- **Forecast stand-ins.** Rain risk uses `rain + showers` as an hourly rate. Snow risk
  uses `snowfall` in inches per hour. These are forecasts, not observations.
- **Forecast range.** Open-Meteo forecasts about 16 days ahead. Hours beyond that are
  Unknown.
- **Coarser weather on long trips.** The 250-location budget makes the heatmap grid
  coarser as trips get longer. Checkpoints always get their own forecast cell first.
- **Free hosting.** The service sleeps after 15 idle minutes and takes 25 seconds to a
  minute to wake. It has 0.1 CPU and 512 MB, and its in-memory caches are lost on restart.
- **US only**, in English, with US units.

## Repository layout

```
backend/     Django API: domain rules, services, providers, API, tests
frontend/    React app: form, route cards, map, forecast slider, tests
docs/images/ Screenshots for this README
Dockerfile   Builds the frontend, then the Python image that serves everything
render.yaml  The Render Blueprint (free plan)
```

Each change was made on its own branch, named after its issue in the project's tracker
(`…/dev-11-risk-classification-…`), and merged into `main` by a pull request. Nothing
is pushed to `main` directly. The merge commits name those branches, so
`git log --merges --oneline` lists the work issue by issue.
