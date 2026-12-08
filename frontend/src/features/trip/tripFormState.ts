/**
 * The trip form's state, its reducer, and the checks that turn it into an analysis
 * request. The rules mirror the backend so most mistakes are caught before a request;
 * the backend stays authoritative and its 400 errors are shown on the same fields.
 */
import type { DateTime } from 'luxon'
import { haversineMiles } from '../../lib/geo'
import type { AnalyzeTripRequest, CheckpointIntervalMiles, PlaceSuggestion } from '../../types/api'
import {
  type LocalDeparture,
  departureWindowError,
  resolveDeparture,
  suggestedDeparture,
  zoneLabel,
} from './departure'

export const MAX_LOAD_WEIGHT_LB = 200_000
export const MIN_TRIP_MILES = 1
export const CHECKPOINT_INTERVALS: readonly CheckpointIntervalMiles[] = [10, 25, 50]
export const DEFAULT_INTERVAL: CheckpointIntervalMiles = 25

export type FieldName = 'origin' | 'destination' | 'departure' | 'loadWeight' | 'interval'
export type FieldErrors = Partial<Record<FieldName, string>>
export type PlaceFieldName = 'origin' | 'destination'

/** What the user typed, and the suggestion they picked (null until they pick one). */
export interface PlaceField {
  text: string
  place: PlaceSuggestion | null
}

export interface TripFormState {
  origin: PlaceField
  destination: PlaceField
  departure: LocalDeparture
  /** The zone the departure was last read in, to tell the user when it changes. */
  departureZone: string | null
  /** Digits only; shown with thousands separators. */
  loadWeight: string
  interval: CheckpointIntervalMiles
  includeRestBreaks: boolean
  /** Set when a new origin changes how the departure time is read. */
  zoneNotice: string | null
  /** Client errors are shown only after the first submit attempt. */
  showClientErrors: boolean
  serverErrors: FieldErrors
  /** A server error that belongs to no field. */
  formError: string | null
}

export type TripFormAction =
  | { type: 'placeTextChanged'; field: PlaceFieldName; text: string }
  | { type: 'placePicked'; field: PlaceFieldName; place: PlaceSuggestion; now: DateTime }
  | { type: 'departureChanged'; departure: Partial<LocalDeparture> }
  | { type: 'loadWeightChanged'; text: string }
  | { type: 'intervalChanged'; interval: CheckpointIntervalMiles }
  | { type: 'restBreaksChanged'; include: boolean }
  | { type: 'submitAttempted' }
  | { type: 'serverRejected'; fields: Record<string, string[]>; message: string }

export const initialTripForm: TripFormState = {
  origin: { text: '', place: null },
  destination: { text: '', place: null },
  departure: { date: '', time: '' },
  departureZone: null,
  loadWeight: '',
  interval: DEFAULT_INTERVAL,
  includeRestBreaks: false,
  zoneNotice: null,
  showClientErrors: false,
  serverErrors: {},
  formError: null,
}

export function tripFormReducer(state: TripFormState, action: TripFormAction): TripFormState {
  switch (action.type) {
    case 'placeTextChanged':
      // Editing the text drops the pick: only a picked suggestion can be submitted.
      return {
        ...withoutServerError(state, action.field),
        [action.field]: { text: action.text, place: null },
      }
    case 'placePicked': {
      const next: TripFormState = {
        ...withoutServerError(state, action.field),
        [action.field]: { text: action.place.label, place: action.place },
      }
      return action.field === 'origin' ? withOriginZone(next, action.place.timezone, action.now) : next
    }
    case 'departureChanged':
      return {
        ...withoutServerError(state, 'departure'),
        departure: { ...state.departure, ...action.departure },
        zoneNotice: null,
      }
    case 'loadWeightChanged':
      return { ...withoutServerError(state, 'loadWeight'), loadWeight: action.text.replace(/\D/g, '') }
    case 'intervalChanged':
      return { ...withoutServerError(state, 'interval'), interval: action.interval }
    case 'restBreaksChanged':
      return { ...state, includeRestBreaks: action.include }
    case 'submitAttempted':
      return { ...state, showClientErrors: true, formError: null }
    case 'serverRejected': {
      const { fieldErrors, unmatched } = mapServerErrors(action.fields)
      const formError =
        unmatched.length > 0 ? unmatched.join(' ') : Object.keys(fieldErrors).length > 0 ? null : action.message
      return { ...state, serverErrors: fieldErrors, formError }
    }
  }
}

function withoutServerError(state: TripFormState, field: FieldName): TripFormState {
  if (!(field in state.serverErrors) && state.formError === null) return state
  const { [field]: _removed, ...rest } = state.serverErrors
  return { ...state, serverErrors: rest, formError: null }
}

/** A new origin: fill in a first departure, or say the entered one is now read in a new zone. */
function withOriginZone(state: TripFormState, zone: string, now: DateTime): TripFormState {
  const { date, time } = state.departure
  if (date === '' && time === '') {
    return { ...state, departure: suggestedDeparture(now, zone), departureZone: zone, zoneNotice: null }
  }
  const zoneChanged = state.departureZone !== zone
  return {
    ...withoutServerError(state, 'departure'),
    departureZone: zone,
    zoneNotice: zoneChanged
      ? `The departure time is now read in ${zoneLabel(zone, now)}, the new origin's time zone. Check it.`
      : state.zoneNotice,
  }
}

export interface TripCheck {
  errors: FieldErrors
  /** The request to send, when there are no errors. */
  request: AnalyzeTripRequest | null
}

/** Check the form against the backend's rules at `now`, and build the request. */
export function checkTrip(state: TripFormState, now: DateTime): TripCheck {
  const errors: FieldErrors = {}
  const origin = state.origin.place
  const destination = state.destination.place

  if (origin === null) errors.origin = placeError('origin', state.origin.text)
  if (destination === null) errors.destination = placeError('destination', state.destination.text)
  if (origin !== null && destination !== null && haversineMiles(origin, destination) < MIN_TRIP_MILES) {
    errors.destination = 'Destination must be at least 1 mile from the origin'
  }

  let departureIso: string | null = null
  if (origin !== null) {
    const departure = resolveDeparture(state.departure, origin.timezone)
    if (!departure.ok) errors.departure = departure.message
    else {
      const windowError = departureWindowError(departure.instant, now)
      if (windowError !== null) errors.departure = windowError
      else departureIso = departure.iso
    }
  }

  const load = loadWeightError(state.loadWeight)
  if (load !== null) errors.loadWeight = load

  if (Object.keys(errors).length > 0 || origin === null || destination === null || departureIso === null) {
    return { errors, request: null }
  }
  return {
    errors,
    request: {
      origin: { label: origin.label, lat: origin.lat, lon: origin.lon },
      destination: { label: destination.label, lat: destination.lat, lon: destination.lon },
      departure_time: departureIso,
      load_weight_lb: Number(state.loadWeight),
      checkpoint_interval_miles: state.interval,
      include_rest_breaks: state.includeRestBreaks,
    },
  }
}

function placeError(field: PlaceFieldName, text: string): string {
  return text.trim() === ''
    ? `Enter ${field === 'origin' ? 'an origin' : 'a destination'}`
    : `Choose ${field === 'origin' ? 'the origin' : 'the destination'} from the suggestions`
}

function loadWeightError(digits: string): string | null {
  if (digits === '') return 'Enter the load weight'
  const pounds = Number(digits)
  if (pounds <= 0) return 'Load weight must be more than 0 lb'
  if (pounds > MAX_LOAD_WEIGHT_LB) return 'Load weight must be at most 200,000 lb'
  return null
}

const SERVER_FIELDS: Record<string, FieldName> = {
  origin: 'origin',
  destination: 'destination',
  departure_time: 'departure',
  load_weight_lb: 'loadWeight',
  checkpoint_interval_miles: 'interval',
}

/**
 * The backend's `fields` (dotted keys such as `origin.lat`) on the form's fields.
 * Messages for keys the form has no field for are returned as `unmatched`.
 */
export function mapServerErrors(fields: Record<string, string[]>): {
  fieldErrors: FieldErrors
  unmatched: string[]
} {
  const fieldErrors: FieldErrors = {}
  const unmatched: string[] = []
  for (const [key, messages] of Object.entries(fields)) {
    const field = SERVER_FIELDS[key.split('.')[0] ?? '']
    if (field === undefined) unmatched.push(...messages)
    else fieldErrors[field] = [fieldErrors[field], ...messages].filter(Boolean).join(' ')
  }
  return { fieldErrors, unmatched }
}

/** "35,000" for "35000"; the input shows this while it is not being edited. */
export function formatPounds(digits: string): string {
  return digits === '' ? '' : Number(digits).toLocaleString('en-US')
}
