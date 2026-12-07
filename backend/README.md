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
