# Frontend

The React app for Weather-Aware Truck Routing: a side panel for the trip and a map of the
United States.

- **Stack:** React 19, TypeScript (strict), Vite, Tailwind CSS 4, MapLibre GL, Luxon.
- **Tests:** Vitest with jsdom and Testing Library.
- **Lint:** oxlint.

## Requirements

- Node.js 22.12 or later.
- The Django API running on port 8000 (see [../backend/README.md](../backend/README.md)).

## Run it in development

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Vite proxies every `/api/...` request to
`http://localhost:8000`, so the browser talks to one origin and needs no CORS setup.

The browser calls one outside API itself: Open-Meteo, for the forecasts. It needs no key.

The frontend holds no secrets and reads no environment variables. Provider keys (routing,
geocoding) stay in the backend's `.env`. Do not add `VITE_` variables for them, because
Vite copies every `VITE_` value into the public bundle.

## Scripts

| Command | What it does |
| --- | --- |
| `npm run dev` | Development server with hot reload |
| `npm run build` | Type-check, then build the production bundle into `dist/`. Django serves it in production ([../backend/README.md](../backend/README.md#production)). |
| `npm run preview` | Serve the built `dist/` locally |
| `npm run typecheck` | TypeScript only |
| `npm run lint` | oxlint |
| `npm test` | Run the tests once |
| `npm run test:watch` | Run the tests on every change |
| `npm run gen:types` | Regenerate the API response types from the backend's JSON Schema |

## Layout

```
src/
  api/        The HTTP client (timeouts, cancellation, the backend's error format)
  features/   One folder per feature: map, trip, routes, forecast, checkpoint
  lib/        Configuration shared across features
  types/      API types; analyze-response.generated.ts is generated, do not edit it
  test/       Test setup
scripts/      The API type generator and its drift test
```

## Trip form

- **Places.** Origin and destination must be picked from the suggestions of
  `GET /api/geocode/`. The search runs 300 ms after typing stops, needs at least 3
  characters, and cancels a search still in flight. Editing the text after picking clears
  the pick.
- **Departure.** The date and time are read in the origin's time zone, and the request
  carries that zone's UTC offset (`2026-12-08T08:00:00-07:00` for Denver). The form
  rejects a time that doesn't exist on the night clocks move forward. On the night clocks
  move back, a repeated time uses the earlier offset (daylight time). Picking an origin
  in another zone keeps the entered time, reads it in the new zone, and says so.
- **Rest breaks.** "Include rest breaks" (off by default) sends `include_rest_breaks`
  in both requests. The note under it says this approximates the US hours-of-service
  rules (a 30-minute break after 8 hours of driving, a 10-hour rest after 11) and is not a
  compliance plan. The trucks then stay put during each stop, because their positions
  come from the backend.
- **Checks.** The form checks the same rules as the backend, at submit time, so a
  departure that became too old while the form was open is caught. The backend still
  decides: its 400 errors appear next to the matching fields.
- **Progress.** Each stage is a real step. "Finding routes…" is
  `POST /api/trips/weather-plan/`. "Fetching forecasts…" is the browser calling
  Open-Meteo itself (`api/openMeteo.ts`, at most 20 s per request), because the free
  host's shared address is refused by Open-Meteo's per-address limit. "Scoring risk…" is
  `POST /api/trips/analyze/` with those forecasts. A forecast request that fails is
  skipped and the backend fetches the missing cells itself (see
  [../backend/README.md](../backend/README.md#where-the-weather-comes-from)). A new
  analysis cancels every request of the previous one.

## Route results

- **Recommendation.** The banner names the recommended route and repeats the backend's
  reason word for word. If every route has No Travel miles, the banner turns red and says
  there is no safe route for this departure.
- **Warnings.** The backend's warnings, in its own words, most serious first, with the
  severity written out (Danger, Warning, Note). The frontend never writes its own.
- **Route cards.** One per route, best first by the backend's `rank`, in the same colour
  as on the map. Each card shows distance, travel time, No Travel, Severe and High miles,
  average risk and forecast coverage, as the API sends them (already rounded to 0.1,
  never rounded again). Badges: Recommended, Unsafe: No Travel segments, Incomplete
  forecast, Via-point alternative, DEV FIXTURE. Clicking a card selects the route on the
  map. Travel time reads like the backend's reason ("17 h 6 min"). With rest breaks, a
  line under the header gives the trip time with the stops ("22 h 30 min with 1 break
  and 1 rest."); the header keeps the driving time.
- **How ranking works.** An expandable list of the ranking rules, with No Travel first
  marked as an implementation decision.
- **States.** Before the first analysis, a short hint. While analyzing and on failure,
  the form shows the progress and the error. A new result scrolls into view, and screen
  readers hear "N route options compared. Recommended: Route X."

## Map and checkpoints

- **One map.** `MapView` creates the MapLibre map once and keeps it. Each analysis sets
  the corridor, route and checkpoint data once (`setData`) and fits the map to all routes.
  Selecting a route or a checkpoint only changes paint properties and filters
  (`overlayLayers.ts`), so the map never re-parses data or re-renders.
- **Routes.** Every route keeps its identity colour (blue, magenta, teal). The selected
  route is wide and opaque and the others are dimmed. A new analysis starts on the
  recommended route. Click a line to select its route.
- **Checkpoints.** Only the selected route's checkpoints are shown, coloured by overall
  risk. Unknown is grey and reads "No forecast", never "Low". No Travel also has a dark
  ring, so colour is never the only signal. Endpoints are larger with a dark outline.
  Numbers appear from zoom 7.
- **Hover and click.** Hovering names the route or the checkpoint's risk in words.
  Clicking a checkpoint opens its panel: distance, ETA, wind, rain and snow with their
  risks, gusts (display only), the forecast hours used, and the Open-Meteo credit. All
  times are in the origin's time zone. The forecast hours come from the API's
  `forecast_hours`: the nearest hour for wind, and the hourly total covering the ETA for
  rain, snow and gusts.
- **Checkpoint panel layout.** A card at the map's top-left on wide screens. Below 768 px
  it is a sheet over the bottom half of the map, and the legend and slider step aside
  (hidden, state kept) while it is open, so the keyboard never reaches controls under it.
  Either way only the middle scrolls: the heading and Previous / Next stay in reach.
- **Keyboard.** The map is a canvas, so "Inspect checkpoints" (the next Tab stop after
  the form) opens the selected route's first checkpoint. Previous and Next move along
  the route, and Escape closes the panel and returns focus to the button.
- **The selected checkpoint stays in view.** When the selection changes and the
  checkpoint is off-screen or under a panel over the map (the checkpoint panel, the
  legend or the forecast slider), the map eases so the checkpoint sits in the middle
  of the largest uncovered area, keeping the zoom (`checkpointFollow.ts`). A checkpoint
  already in view, such as one just clicked, leaves the map where it is.
  - The panels are measured where they are on screen when the selection changes, not
    from hard-coded sizes, so a taller panel or a collapsed slider counts as it is.
  - With reduced motion, the map jumps instead of easing.
  - On a phone the open sheet leaves the top half of the map, and the checkpoint is
    moved there. If less than 64 × 64 px were ever left uncovered, the map would stay
    put: moving it under a panel would show nothing.
- **No base map.** If the style cannot load, the routes and checkpoints are drawn on a
  plain background with a notice. Checkpoint numbers are left out, because the plain
  style has no fonts.

## Forecast slider and corridor heatmap

- **What it shows.** The weather risk around the routes from departure to +48 h, one hour
  per step, from the API's `corridor`. The label gives both forms ("+6 h · Tue, Dec 8,
  2:00 PM MST", in the origin's time zone). If the departure is not on the hour, the panel
  names the forecast hour shown. Route ranking and checkpoint risks use each checkpoint's
  ETA forecast and don't change with the slider; the panel says so.
- **Risk bands, not a density map.** IMPLEMENTATION DECISION: there is one MapLibre
  heatmap layer per risk level, stacked from Low to No Travel. The layer for a level
  counts the points at that level or above and turns solid where enough of them are
  near. A single heatmap whose density picks the colour adds up neighbouring points, and
  on a dense grid it showed Moderate points as High. With bands, no place shows a level
  that no point near it has, and a band reaches at most about half a grid step past its
  points. Low is a faint tint, so it doesn't bury the routes. The legend uses the
  backend's sampling text and says the band edges are smoothed for display, not
  measured.
- **Radius.** The radius is the grid spacing in pixels (`cell_size_deg`, at least the
  corridor samples' own 0.2°) times 1.3. It doubles with each zoom level up to 400 px,
  and beyond that the bands fade, because the points drift apart and the checkpoints take
  over (`corridorHeat.ts`).
- **Paint only.** The corridor data is set once per analysis. Moving the slider only
  changes each layer's `heatmap-weight` to read another hour, at most once per animation
  frame. There is no `setData` and no request. The hour lives in a small store
  (`forecastHour.ts`) shared by the slider and the map, so only the slider panel
  re-renders; the map component does not.
- **Trucks.** One marker per route, at the backend's `positions_by_hour` for that hour,
  labelled "arrived" once the route's travel time has passed. The panel also says where
  each truck is in words.
  - Trucks whose badges overlap on screen (all of them at departure, the arrived ones at
    the destination) form a stack. The selected route's truck is on top (the recommended
    one by default), and its tag says how many the stack holds: "Route 1 · +2 more". The
    trucks below peek out 6 px up and to the right, so their colours show.
  - The selected route's truck is drawn above the others wherever they overlap.
  - Stacks are worked out again after each slider frame, selection change and zoom
    (`truckMarkers.ts`). Only what changed is written to the page, and nothing
    re-renders.
- **Missing data.** Points without a forecast at an hour are left out at that hour, never
  drawn as Low, and the panel says how many. If no point has a forecast, "No forecast
  available" shows on the map and in the panel. A trip whose corridor was left out (to
  stay within the weather request limit) says so, and the trucks still move.
- **Layout.** The checkpoint legend and the slider share the bottom of the map: side by
  side on wide screens, stacked on phones. Below 768 px (`WIDE_SCREEN` in
  `src/lib/useMediaQuery.ts`, followed live, so turning a phone sideways re-lays the page):
  - the legend waits behind a "Legend" button, and Escape closes it again;
  - the slider panel's details (trucks, colours and the note that ranking does not follow
    the slider) start hidden, behind "Show details".

  At 390 × 844 this leaves 58% of the map's height uncovered after an analysis, up from
  20% (DEV-31).
- **Measured.** Dragging the slider end to end and back held 60 fps (p95 frame 16.9 ms,
  none over 20 ms, no long tasks, no requests): on the live Chicago to Denver corridor
  (98 points) and on a dense 250-point corridor with every level present. Chrome with an
  Intel UHD GPU (D3D11), DEV-24.

## API types

The backend publishes the `POST /api/trips/analyze/` response as a JSON Schema at
`backend/trips/api/schema/analyze_response.schema.json`. `npm run gen:types` turns it into
`src/types/analyze-response.generated.ts`. After you change the schema, run the generator
and commit both files. A test (`scripts/api-types.test.mjs`) fails if the committed types
no longer match the schema.

## Map tiles

The base map uses the OpenFreeMap "positron" style. It needs no API key and has no view
limit, but it comes with no uptime guarantee. MapLibre shows the required attribution.
If tiles fail to load, the page keeps working and shows a notice over the map. To change
the style or the starting view, edit `src/lib/config.ts`.

The credit line also has "Weather data by Open-Meteo.com", linked to open-meteo.com
(`OPEN_METEO_ATTRIBUTION` in `src/lib/config.ts`). Open-Meteo's data is CC BY 4.0, which
requires a link next to anywhere the weather is shown. The credit is part of the map's
attribution control, not the style, so it stays when the plain fallback style replaces a
failed base map. The credits are shown in full on maps wider than 640 px. On narrower
ones they start open and an ⓘ button folds them away and back. They are drawn above the
legend and the slider (`src/index.css`), and on phones those panels sit higher, to leave
room for the credits' two lines.
