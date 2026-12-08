import { DateTime } from 'luxon'
import { type FormEvent, useReducer, useRef, useState } from 'react'
import { ApiError } from '../../api/client'
import { departureDateRange, resolveDeparture, zoneLabel } from './departure'
import { PlaceAutocomplete } from './PlaceAutocomplete'
import {
  CHECKPOINT_INTERVALS,
  type FieldErrors,
  type FieldName,
  checkTrip,
  formatPounds,
  initialTripForm,
  mapServerErrors,
  tripFormReducer,
} from './tripFormState'
import { ANALYSIS_STAGES, type Analysis } from './useAnalysis'

const FIELD_ORDER: FieldName[] = ['origin', 'destination', 'departure', 'loadWeight', 'interval']

/** The trip inputs. Submitting checks them, then runs the analysis. */
export function TripForm({ analysis }: { analysis: Analysis }) {
  const [form, dispatch] = useReducer(tripFormReducer, initialTripForm)
  const [editingLoad, setEditingLoad] = useState(false)
  const originRef = useRef<HTMLInputElement>(null)
  const destinationRef = useRef<HTMLInputElement>(null)
  const departureRef = useRef<HTMLInputElement>(null)
  const loadWeightRef = useRef<HTMLInputElement>(null)
  const intervalRef = useRef<HTMLInputElement>(null)

  // Read once per render; submit reads the clock again (see onSubmit).
  const now = DateTime.now()
  const clientErrors: FieldErrors = form.showClientErrors ? checkTrip(form, now).errors : {}
  const errorFor = (field: FieldName) => form.serverErrors[field] ?? clientErrors[field]

  const running = analysis.state.status === 'running'
  const zone = form.origin.place?.timezone ?? null

  /** Move the keyboard to the first field with a problem. */
  function focusFirst(errors: FieldErrors) {
    const inputs: Record<FieldName, HTMLInputElement | null> = {
      origin: originRef.current,
      destination: destinationRef.current,
      departure: departureRef.current,
      loadWeight: loadWeightRef.current,
      interval: intervalRef.current,
    }
    const first = FIELD_ORDER.find((field) => errors[field] !== undefined)
    if (first !== undefined) inputs[first]?.focus()
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    dispatch({ type: 'submitAttempted' })
    // Checked at submit time, so a departure that became too old while the form was open is caught.
    const { errors, request } = checkTrip(form, DateTime.now())
    if (request === null) {
      focusFirst(errors)
      return
    }
    const outcome = await analysis.run(request)
    if (outcome.status === 'failed' && isValidationError(outcome.error)) {
      dispatch({ type: 'serverRejected', fields: outcome.error.fields, message: outcome.error.message })
      focusFirst(mapServerErrors(outcome.error.fields).fieldErrors)
    }
  }

  const departureHint = (() => {
    if (zone === null) return 'Choose an origin first: times are in its time zone.'
    const resolved = resolveDeparture(form.departure, zone)
    return `Times in ${zoneLabel(zone, resolved.ok ? resolved.instant : now)}`
  })()
  const departureDescribedBy = errorFor('departure') ? 'departure-hint departure-error' : 'departure-hint'
  const dateRange = zone === null ? undefined : departureDateRange(now, zone)
  const failure = analysis.state.status === 'failed' && !isValidationError(analysis.state.error)
    ? errorMessage(analysis.state.error)
    : null

  return (
    <form noValidate onSubmit={onSubmit} aria-label="Trip details" className="flex flex-col gap-4">
      <PlaceAutocomplete
        label="Origin"
        placeholder="City or address, such as Chicago, IL"
        value={form.origin}
        error={errorFor('origin')}
        inputRef={originRef}
        onTextChange={(text) => dispatch({ type: 'placeTextChanged', field: 'origin', text })}
        onPick={(place) => dispatch({ type: 'placePicked', field: 'origin', place, now: DateTime.now() })}
      />
      <PlaceAutocomplete
        label="Destination"
        placeholder="City or address, such as Denver, CO"
        value={form.destination}
        error={errorFor('destination')}
        inputRef={destinationRef}
        onTextChange={(text) => dispatch({ type: 'placeTextChanged', field: 'destination', text })}
        onPick={(place) => dispatch({ type: 'placePicked', field: 'destination', place, now: DateTime.now() })}
      />

      <fieldset disabled={zone === null}>
        <legend className="text-sm font-medium text-slate-800">Departure</legend>
        <div className="mt-1 grid grid-cols-[1fr_auto] gap-2">
          <label className="sr-only" htmlFor="departure-date">
            Departure date
          </label>
          <input
            ref={departureRef}
            id="departure-date"
            type="date"
            min={dateRange?.min}
            max={dateRange?.max}
            value={form.departure.date}
            aria-invalid={errorFor('departure') ? true : undefined}
            aria-describedby={departureDescribedBy}
            onChange={(event) => dispatch({ type: 'departureChanged', departure: { date: event.target.value } })}
            className={inputClass(errorFor('departure'))}
          />
          <label className="sr-only" htmlFor="departure-time">
            Departure time
          </label>
          <input
            id="departure-time"
            type="time"
            value={form.departure.time}
            aria-invalid={errorFor('departure') ? true : undefined}
            aria-describedby={departureDescribedBy}
            onChange={(event) => dispatch({ type: 'departureChanged', departure: { time: event.target.value } })}
            className={inputClass(errorFor('departure'))}
          />
        </div>
        <p id="departure-hint" className="mt-1 text-xs text-slate-500">
          {departureHint}
        </p>
        {form.zoneNotice && (
          <p role="status" className="mt-1 rounded bg-sky-50 px-2 py-1 text-xs text-sky-900">
            {form.zoneNotice}
          </p>
        )}
        {errorFor('departure') && (
          <p id="departure-error" className="mt-1 text-xs text-red-700">
            {errorFor('departure')}
          </p>
        )}
      </fieldset>

      <div>
        <label htmlFor="load-weight" className="block text-sm font-medium text-slate-800">
          Load weight
        </label>
        <div className="relative mt-1">
          <input
            ref={loadWeightRef}
            id="load-weight"
            type="text"
            inputMode="numeric"
            autoComplete="off"
            placeholder="35,000"
            value={editingLoad ? form.loadWeight : formatPounds(form.loadWeight)}
            aria-invalid={errorFor('loadWeight') ? true : undefined}
            aria-describedby={errorFor('loadWeight') ? 'load-weight-error' : undefined}
            onFocus={() => setEditingLoad(true)}
            onBlur={() => setEditingLoad(false)}
            onChange={(event) => dispatch({ type: 'loadWeightChanged', text: event.target.value })}
            className={`${inputClass(errorFor('loadWeight'))} pr-10`}
          />
          <span aria-hidden className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-sm text-slate-500">
            lb
          </span>
        </div>
        {errorFor('loadWeight') && (
          <p id="load-weight-error" className="mt-1 text-xs text-red-700">
            {errorFor('loadWeight')}
          </p>
        )}
      </div>

      <fieldset aria-describedby={errorFor('interval') ? 'interval-error' : undefined}>
        <legend className="text-sm font-medium text-slate-800">Checkpoint every</legend>
        <div className="mt-1 grid grid-cols-3 overflow-hidden rounded-md border border-slate-300">
          {CHECKPOINT_INTERVALS.map((miles, index) => (
            <label key={miles} className="relative cursor-pointer border-slate-300 not-first:border-l">
              <input
                ref={index === 0 ? intervalRef : undefined}
                type="radio"
                name="checkpoint-interval"
                value={miles}
                checked={form.interval === miles}
                onChange={() => dispatch({ type: 'intervalChanged', interval: miles })}
                className="peer sr-only"
              />
              <span className="block py-2 text-center text-sm text-slate-700 peer-checked:bg-sky-700 peer-checked:font-medium peer-checked:text-white peer-focus-visible:ring-2 peer-focus-visible:ring-sky-400 peer-focus-visible:ring-inset">
                {miles} mi
              </span>
            </label>
          ))}
        </div>
        {errorFor('interval') && (
          <p id="interval-error" className="mt-1 text-xs text-red-700">
            {errorFor('interval')}
          </p>
        )}
      </fieldset>

      <div className="flex items-start gap-2">
        <input
          id="rest-breaks"
          type="checkbox"
          checked={form.includeRestBreaks}
          onChange={(event) => dispatch({ type: 'restBreaksChanged', include: event.target.checked })}
          aria-describedby="rest-breaks-note"
          className="mt-0.5 h-4 w-4 shrink-0 accent-sky-700 focus-visible:ring-2 focus-visible:ring-sky-400 focus-visible:outline-none"
        />
        <div>
          <label htmlFor="rest-breaks" className="text-sm font-medium text-slate-800">
            Include rest breaks
          </label>
          <p id="rest-breaks-note" className="text-xs text-slate-500">
            An approximation of the US hours-of-service rules, not a compliance plan: a 30-minute break after 8 hours of
            driving and a 10-hour rest after 11.
          </p>
        </div>
      </div>

      {(form.formError ?? failure) && (
        <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-800 ring-1 ring-red-200">
          {form.formError ?? failure}
        </p>
      )}

      <button
        type="submit"
        disabled={running}
        className="rounded-md bg-sky-700 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-sky-800 focus-visible:ring-2 focus-visible:ring-sky-400 focus-visible:ring-offset-2 focus-visible:outline-none disabled:cursor-wait disabled:opacity-70"
      >
        {running ? 'Analyzing…' : 'Compare routes'}
      </button>

      {analysis.state.status === 'running' && <AnalysisProgress stage={analysis.state.stage} />}
    </form>
  )
}

function AnalysisProgress({ stage }: { stage: number }) {
  return (
    <div role="status" aria-label="Analysis progress" className="text-sm">
      <ol className="flex flex-col gap-1">
        {ANALYSIS_STAGES.map((step, index) => (
          <li
            key={step.label}
            aria-current={index === stage ? 'step' : undefined}
            className={index < stage ? 'text-slate-400' : index === stage ? 'font-medium text-sky-800' : 'text-slate-400'}
          >
            {index < stage ? '✓ ' : index === stage ? '● ' : '○ '}
            {step.label}
          </li>
        ))}
      </ol>
    </div>
  )
}

function isValidationError(error: unknown): error is ApiError {
  return error instanceof ApiError && error.kind === 'validation'
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'The analysis failed. Please try again.'
}

function inputClass(error: string | undefined): string {
  return `w-full rounded-md border px-3 py-2 text-sm text-slate-900 shadow-sm outline-none focus:ring-2 disabled:bg-slate-100 disabled:text-slate-400 ${
    error ? 'border-red-500 focus:ring-red-200' : 'border-slate-300 focus:border-sky-600 focus:ring-sky-200'
  }`
}
