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

The frontend holds no secrets and reads no environment variables. Provider keys (routing,
geocoding) stay in the backend's `.env`. Do not add `VITE_` variables for them, because
Vite copies every `VITE_` value into the public bundle.

## Scripts

| Command | What it does |
| --- | --- |
| `npm run dev` | Development server with hot reload |
| `npm run build` | Type-check, then build the production bundle into `dist/` |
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
