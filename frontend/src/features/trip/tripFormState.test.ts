import { DateTime } from 'luxon'
import { describe, expect, it } from 'vitest'
import { CHICAGO, DENVER, DENVER_SUBURB, PHOENIX } from '../../test/places'
import {
  type TripFormAction,
  type TripFormState,
  checkTrip,
  formatPounds,
  initialTripForm,
  mapServerErrors,
  tripFormReducer,
} from './tripFormState'

// 12:00 in Denver, 13:00 in Chicago on 7 Dec 2026.
const NOW = DateTime.fromISO('2026-12-07T19:00:00Z')

function reduce(...actions: TripFormAction[]): TripFormState {
  return actions.reduce(tripFormReducer, initialTripForm)
}

const ready: TripFormState = {
  ...initialTripForm,
  origin: { text: DENVER.label, place: DENVER },
  destination: { text: CHICAGO.label, place: CHICAGO },
  departure: { date: '2026-12-08', time: '08:00' },
  departureZone: DENVER.timezone,
  loadWeight: '35000',
}

describe('tripFormReducer', () => {
  it('starts empty with a 25-mile checkpoint interval', () => {
    expect(initialTripForm.interval).toBe(25)
    expect(initialTripForm.origin).toEqual({ text: '', place: null })
  })

  it('keeps a picked place and its label', () => {
    const state = reduce({ type: 'placePicked', field: 'destination', place: CHICAGO, now: NOW })

    expect(state.destination).toEqual({ text: 'Chicago, IL', place: CHICAGO })
  })

  it('drops the pick when the user edits the text afterwards', () => {
    const state = reduce(
      { type: 'placePicked', field: 'origin', place: DENVER, now: NOW },
      { type: 'placeTextChanged', field: 'origin', text: 'Denver, CO ' },
    )

    expect(state.origin).toEqual({ text: 'Denver, CO ', place: null })
  })

  it('suggests a departure in the origin zone when none is entered', () => {
    const state = reduce({ type: 'placePicked', field: 'origin', place: DENVER, now: NOW })

    expect(state.departure).toEqual({ date: '2026-12-07', time: '12:15' })
    expect(state.departureZone).toBe('America/Denver')
    expect(state.zoneNotice).toBeNull()
  })

  it('keeps a partly entered departure instead of replacing it', () => {
    const state = tripFormReducer(
      { ...initialTripForm, departure: { date: '', time: '08:00' } },
      { type: 'placePicked', field: 'origin', place: DENVER, now: NOW },
    )

    expect(state.departure).toEqual({ date: '', time: '08:00' })
  })

  it('does not fill the departure when the destination is picked', () => {
    const state = reduce({ type: 'placePicked', field: 'destination', place: DENVER, now: NOW })

    expect(state.departure).toEqual({ date: '', time: '' })
  })

  it('keeps the entered time and says so when a new origin changes the zone', () => {
    const state = reduce(
      { type: 'placePicked', field: 'origin', place: CHICAGO, now: NOW },
      { type: 'departureChanged', departure: { date: '2026-12-08', time: '08:00' } },
      { type: 'placeTextChanged', field: 'origin', text: 'Den' },
      { type: 'placePicked', field: 'origin', place: DENVER, now: NOW },
    )

    expect(state.departure).toEqual({ date: '2026-12-08', time: '08:00' })
    expect(state.departureZone).toBe('America/Denver')
    expect(state.zoneNotice).toBe(
      "The departure time is now read in America/Denver (MST), the new origin's time zone. Check it.",
    )
  })

  it('says nothing when the new origin is in the same zone', () => {
    const state = reduce(
      { type: 'placePicked', field: 'origin', place: DENVER, now: NOW },
      { type: 'placePicked', field: 'origin', place: DENVER_SUBURB, now: NOW },
    )

    expect(state.zoneNotice).toBeNull()
  })

  it('clears the zone notice once the user edits the departure', () => {
    const changed = reduce(
      { type: 'placePicked', field: 'origin', place: CHICAGO, now: NOW },
      { type: 'placePicked', field: 'origin', place: PHOENIX, now: NOW },
    )
    expect(changed.zoneNotice).not.toBeNull()

    expect(tripFormReducer(changed, { type: 'departureChanged', departure: { time: '09:00' } }).zoneNotice).toBeNull()
  })

  it('keeps only the digits of the load weight', () => {
    expect(reduce({ type: 'loadWeightChanged', text: '35,000 lb' }).loadWeight).toBe('35000')
    expect(reduce({ type: 'loadWeightChanged', text: '-12.5' }).loadWeight).toBe('125')
  })

  it('changes the checkpoint interval', () => {
    expect(reduce({ type: 'intervalChanged', interval: 50 }).interval).toBe(50)
  })

  it('shows client errors only after the first submit attempt', () => {
    expect(initialTripForm.showClientErrors).toBe(false)
    expect(reduce({ type: 'submitAttempted' }).showClientErrors).toBe(true)
  })

  it('puts server errors on the fields and clears each one when its field changes', () => {
    const rejected = tripFormReducer(ready, {
      type: 'serverRejected',
      message: 'Invalid request',
      fields: {
        departure_time: ['Departure offset does not match origin time zone (America/Denver, -07:00)'],
        load_weight_lb: ['Load weight must be at most 200,000 lb'],
      },
    })
    expect(rejected.serverErrors).toEqual({
      departure: 'Departure offset does not match origin time zone (America/Denver, -07:00)',
      loadWeight: 'Load weight must be at most 200,000 lb',
    })
    expect(rejected.formError).toBeNull()

    const edited = tripFormReducer(rejected, { type: 'loadWeightChanged', text: '30000' })
    expect(edited.serverErrors).toEqual({ departure: rejected.serverErrors.departure })
  })

  it.each<[string, TripFormAction]>([
    ['origin', { type: 'placeTextChanged', field: 'origin', text: 'x' }],
    ['destination', { type: 'placePicked', field: 'destination', place: CHICAGO, now: NOW }],
    ['departure', { type: 'departureChanged', departure: { date: '2026-12-09' } }],
    ['interval', { type: 'intervalChanged', interval: 10 }],
  ])('clears the %s server error when that field changes', (field, action) => {
    const rejected = { ...ready, serverErrors: { [field]: 'Problem' } }

    expect(tripFormReducer(rejected, action).serverErrors).toEqual({})
  })

  it('clears an old departure error when a new origin changes the zone', () => {
    const rejected = { ...ready, serverErrors: { departure: 'Offset does not match' } }

    const state = tripFormReducer(rejected, { type: 'placePicked', field: 'origin', place: CHICAGO, now: NOW })

    expect(state.serverErrors).toEqual({})
  })

  it('shows server messages that match no field, or the main message, above the button', () => {
    const unmatched = tripFormReducer(ready, {
      type: 'serverRejected',
      message: 'Invalid request',
      fields: { non_field_errors: ['Something is wrong'] },
    })
    expect(unmatched.formError).toBe('Something is wrong')

    const noFields = tripFormReducer(ready, { type: 'serverRejected', message: 'Malformed JSON', fields: {} })
    expect(noFields.formError).toBe('Malformed JSON')

    expect(tripFormReducer(noFields, { type: 'submitAttempted' }).formError).toBeNull()
    expect(tripFormReducer(noFields, { type: 'intervalChanged', interval: 50 }).formError).toBeNull()
  })
})

describe('checkTrip', () => {
  it('builds the request for a Denver departure at 08:00 on 8 Dec', () => {
    expect(checkTrip(ready, NOW)).toEqual({
      errors: {},
      request: {
        origin: { label: 'Denver, CO', lat: 39.7392, lon: -104.9903 },
        destination: { label: 'Chicago, IL', lat: 41.8781, lon: -87.6298 },
        departure_time: '2026-12-08T08:00:00-07:00',
        load_weight_lb: 35000,
        checkpoint_interval_miles: 25,
        include_rest_breaks: false,
      },
    })
  })

  it('asks for rest breaks when the box is ticked', () => {
    const ticked = tripFormReducer(ready, { type: 'restBreaksChanged', include: true })
    expect(checkTrip(ticked, NOW).request?.include_rest_breaks).toBe(true)
    const unticked = tripFormReducer(ticked, { type: 'restBreaksChanged', include: false })
    expect(checkTrip(unticked, NOW).request?.include_rest_breaks).toBe(false)
  })

  it('asks for both places when nothing is entered', () => {
    const { errors, request } = checkTrip(initialTripForm, NOW)

    expect(request).toBeNull()
    expect(errors).toEqual({
      origin: 'Enter an origin',
      destination: 'Enter a destination',
      loadWeight: 'Enter the load weight',
    })
  })

  it('refuses typed text that was not picked from the suggestions', () => {
    const state = { ...ready, origin: { text: 'Denver', place: null }, destination: { text: '  ', place: null } }

    expect(checkTrip(state, NOW).errors).toEqual({
      origin: 'Choose the origin from the suggestions',
      destination: 'Enter a destination',
    })
  })

  it('refuses an origin and destination less than a mile apart', () => {
    const same = { ...ready, destination: { text: DENVER.label, place: DENVER } }
    const near = { ...ready, destination: { text: DENVER_SUBURB.label, place: DENVER_SUBURB } }

    expect(checkTrip(same, NOW).errors).toEqual({ destination: 'Destination must be at least 1 mile from the origin' })
    expect(checkTrip(near, NOW).errors.destination).toBe('Destination must be at least 1 mile from the origin')
  })

  it('checks the departure against the time of the submit, not of the page load', () => {
    const state = { ...ready, departure: { date: '2026-12-07', time: '12:00' } }

    expect(checkTrip(state, NOW).request).not.toBeNull()
    expect(checkTrip(state, NOW.plus({ minutes: 15 })).request).not.toBeNull()
    expect(checkTrip(state, NOW.plus({ minutes: 16 })).errors).toEqual({
      departure: 'Departure time must not be more than 15 minutes in the past',
    })
  })

  it('refuses a departure more than 7 days ahead', () => {
    const state = { ...ready, departure: { date: '2026-12-14', time: '12:01' } }

    expect(checkTrip(state, NOW).errors.departure).toBe('Departure time must not be more than 7 days ahead')
  })

  it('refuses a local time that does not exist in the origin zone', () => {
    const state = { ...ready, departure: { date: '2027-03-14', time: '02:30' } }

    expect(checkTrip(state, DateTime.fromISO('2027-03-10T12:00:00Z')).errors.departure).toMatch(
      /doesn't exist on Mar 14, 2027 in America\/Denver/,
    )
  })

  it('does not check the departure until there is an origin', () => {
    const state = { ...ready, origin: { text: '', place: null }, departure: { date: '', time: '' } }

    expect(checkTrip(state, NOW).errors.departure).toBeUndefined()
  })

  it.each([
    ['0', 'Load weight must be more than 0 lb'],
    ['000', 'Load weight must be more than 0 lb'],
    ['200001', 'Load weight must be at most 200,000 lb'],
  ])('refuses a load of %s lb', (loadWeight, message) => {
    expect(checkTrip({ ...ready, loadWeight }, NOW).errors).toEqual({ loadWeight: message })
  })

  it('accepts the lightest and heaviest loads and every interval', () => {
    expect(checkTrip({ ...ready, loadWeight: '1' }, NOW).request?.load_weight_lb).toBe(1)
    expect(checkTrip({ ...ready, loadWeight: '200000' }, NOW).request?.load_weight_lb).toBe(200000)
    expect(checkTrip({ ...ready, interval: 10 }, NOW).request?.checkpoint_interval_miles).toBe(10)
  })
})

describe('mapServerErrors', () => {
  it('puts dotted backend keys on their form field and joins several messages', () => {
    expect(
      mapServerErrors({
        'origin.lat': ['Ensure this value is less than or equal to 90.'],
        'origin.label': ['This field is required.'],
        destination: ['Choose a place in the United States'],
        checkpoint_interval_miles: ['Checkpoint interval must be 10, 25 or 50 miles'],
      }),
    ).toEqual({
      fieldErrors: {
        origin: 'Ensure this value is less than or equal to 90. This field is required.',
        destination: 'Choose a place in the United States',
        interval: 'Checkpoint interval must be 10, 25 or 50 miles',
      },
      unmatched: [],
    })
  })

  it('returns messages for unknown keys separately', () => {
    expect(mapServerErrors({ non_field_errors: ['A', 'B'], departure_time: ['C'] })).toEqual({
      fieldErrors: { departure: 'C' },
      unmatched: ['A', 'B'],
    })
  })
})

describe('formatPounds', () => {
  it.each([
    ['', ''],
    ['500', '500'],
    ['35000', '35,000'],
    ['200000', '200,000'],
  ])('shows %j as %j', (digits, shown) => {
    expect(formatPounds(digits)).toBe(shown)
  })
})
