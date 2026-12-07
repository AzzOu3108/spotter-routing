import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { callsTo, deferred, jsonResponse, stubFetch, untilAborted } from '../../test/api'
import { DENVER, DENVER_SUBURB } from '../../test/places'
import type { PlaceSuggestion } from '../../types/api'
import { PlaceAutocomplete } from './PlaceAutocomplete'
import type { PlaceField } from './tripFormState'

function Field({ onPick = () => {} }: { onPick?: (place: PlaceSuggestion) => void }) {
  const [value, setValue] = useState<PlaceField>({ text: '', place: null })
  return (
    <PlaceAutocomplete
      label="Origin"
      value={value}
      onTextChange={(text) => setValue({ text, place: null })}
      onPick={(place) => {
        setValue({ text: place.label, place })
        onPick(place)
      }}
    />
  )
}

function answerWith(results: PlaceSuggestion[]) {
  return stubFetch(() => jsonResponse(200, { results }))
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

afterEach(() => vi.unstubAllGlobals())

describe('PlaceAutocomplete', () => {
  it('searches once, after typing pauses, with the trimmed text', async () => {
    const fetchMock = answerWith([DENVER, DENVER_SUBURB])
    const user = userEvent.setup()
    render(<Field />)

    await user.type(screen.getByRole('combobox', { name: 'Origin' }), '  Denver ')

    expect(await screen.findByRole('option', { name: 'Denver, CO' })).toBeVisible()
    expect(screen.getByRole('option', { name: 'Glendale, CO' })).toBeVisible()
    const calls = callsTo(fetchMock, '/api/geocode/')
    expect(calls).toHaveLength(1)
    expect(calls[0]!.url.searchParams.get('q')).toBe('Denver')
  })

  it('does not search for fewer than 3 characters', async () => {
    const fetchMock = answerWith([DENVER])
    const user = userEvent.setup()
    render(<Field />)

    await user.type(screen.getByRole('combobox'), ' De ')
    await pause(400)

    expect(fetchMock).not.toHaveBeenCalled()
    expect(screen.getByRole('combobox')).toHaveAttribute('aria-expanded', 'false')
  })

  it('is used with arrows, Enter and Escape', async () => {
    const fetchMock = answerWith([DENVER, DENVER_SUBURB])
    const onPick = vi.fn()
    const user = userEvent.setup()
    render(<Field onPick={onPick} />)
    const input = screen.getByRole('combobox')

    await user.type(input, 'Denver')
    const [first, second] = await screen.findAllByRole('option')
    expect(input).toHaveAttribute('aria-expanded', 'true')
    expect(input).not.toHaveAttribute('aria-activedescendant')

    await user.keyboard('{ArrowDown}')
    expect(input).toHaveAttribute('aria-activedescendant', first!.id)
    expect(first).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{ArrowDown}{ArrowDown}')
    expect(input).toHaveAttribute('aria-activedescendant', second!.id)
    await user.keyboard('{ArrowUp}')
    expect(input).toHaveAttribute('aria-activedescendant', first!.id)

    await user.keyboard('{Escape}')
    expect(input).toHaveAttribute('aria-expanded', 'false')
    await user.keyboard('{Enter}')
    expect(onPick).not.toHaveBeenCalled()

    await user.keyboard('{ArrowDown}{ArrowDown}{Enter}')
    expect(onPick).toHaveBeenCalledWith(DENVER_SUBURB)
    expect(input).toHaveValue('Glendale, CO')
    expect(input).toHaveAttribute('aria-expanded', 'false')

    // A picked place is not searched again.
    await pause(400)
    expect(callsTo(fetchMock, '/api/geocode/')).toHaveLength(1)
  })

  it('picks a suggestion with the mouse', async () => {
    answerWith([DENVER])
    const onPick = vi.fn()
    const user = userEvent.setup()
    render(<Field onPick={onPick} />)

    await user.type(screen.getByRole('combobox'), 'Denver')
    await user.click(await screen.findByRole('option', { name: 'Denver, CO' }))

    expect(onPick).toHaveBeenCalledWith(DENVER)
    expect(screen.getByRole('combobox')).toHaveValue('Denver, CO')
    expect(screen.getByRole('combobox')).toHaveFocus()
  })

  it('closes the list when the field loses focus', async () => {
    answerWith([DENVER])
    const user = userEvent.setup()
    render(
      <>
        <Field />
        <button type="button">Next</button>
      </>,
    )

    await user.type(screen.getByRole('combobox'), 'Denver')
    await screen.findByRole('option')
    await user.tab()

    expect(screen.getByRole('combobox')).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('option')).not.toBeInTheDocument()
  })

  it('does not show a cancelled search as an error when the same text comes back', async () => {
    const fetchMock = stubFetch((_url, init) =>
      callsTo(fetchMock, '/api/geocode/').length === 1 ? untilAborted(init) : jsonResponse(200, { results: [DENVER] }),
    )
    const user = userEvent.setup()
    render(<Field />)
    const input = screen.getByRole('combobox')

    await user.type(input, 'Denv')
    await waitFor(() => expect(callsTo(fetchMock, '/api/geocode/')).toHaveLength(1))
    await user.type(input, 'e{Backspace}')

    expect(screen.getByText('Searching…')).toBeVisible()
    expect(input).not.toHaveAccessibleDescription(expect.stringMatching(/abort/i))
    expect(await screen.findByRole('option', { name: 'Denver, CO' })).toBeVisible()
  })

  it('cancels the search still in flight when the text changes', async () => {
    const later = deferred<Response>()
    const fetchMock = stubFetch((url, init) => (url.searchParams.get('q') === 'Den' ? untilAborted(init) : later.promise))
    const user = userEvent.setup()
    render(<Field />)
    const input = screen.getByRole('combobox')

    await user.type(input, 'Den')
    await waitFor(() => expect(callsTo(fetchMock, '/api/geocode/')).toHaveLength(1))
    expect(screen.getByText('Searching…')).toBeVisible()
    await user.type(input, 'v')

    expect(callsTo(fetchMock, '/api/geocode/')[0]!.init.signal?.aborted).toBe(true)
    later.resolve(jsonResponse(200, { results: [DENVER] }))
    expect(await screen.findByRole('option', { name: 'Denver, CO' })).toBeVisible()
    expect(callsTo(fetchMock, '/api/geocode/')[1]!.url.searchParams.get('q')).toBe('Denv')
  })

  it('says when no US place matches', async () => {
    answerWith([])
    const user = userEvent.setup()
    render(<Field />)

    await user.type(screen.getByRole('combobox'), 'Toronto')

    expect(await screen.findByText(/No US places match/)).toBeVisible()
    expect(screen.queryByRole('option')).not.toBeInTheDocument()
  })

  it('shows a search failure inline and keeps working', async () => {
    let fail = true
    stubFetch(() => {
      if (fail) throw new TypeError('Failed to fetch')
      return jsonResponse(200, { results: [DENVER] })
    })
    const user = userEvent.setup()
    render(<Field />)
    const input = screen.getByRole('combobox')

    await user.type(input, 'Denv')
    expect(await screen.findByText(/server could not be reached/)).toBeVisible()
    expect(input).toHaveAccessibleDescription(expect.stringContaining('server could not be reached'))

    fail = false
    await user.type(input, 'e')
    expect(await screen.findByRole('option', { name: 'Denver, CO' })).toBeVisible()
    expect(screen.queryByText(/server could not be reached/)).not.toBeInTheDocument()
  })

  it('links a field error to the input', () => {
    render(
      <PlaceAutocomplete
        label="Destination"
        value={{ text: '', place: null }}
        onTextChange={() => {}}
        onPick={() => {}}
        error="Enter a destination"
      />,
    )

    const input = screen.getByRole('combobox', { name: 'Destination' })
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(input).toHaveAccessibleDescription('Enter a destination')
  })
})
