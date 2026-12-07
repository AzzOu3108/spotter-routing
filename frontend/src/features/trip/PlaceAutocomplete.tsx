import { type KeyboardEvent, type Ref, useId, useState } from 'react'
import type { PlaceSuggestion } from '../../types/api'
import type { PlaceField } from './tripFormState'
import { usePlaceSearch } from './usePlaceSearch'

interface PlaceAutocompleteProps {
  label: string
  value: PlaceField
  onTextChange: (text: string) => void
  onPick: (place: PlaceSuggestion) => void
  error?: string
  placeholder?: string
  inputRef?: Ref<HTMLInputElement>
}

/**
 * A US place field with suggestions (an ARIA combobox). Arrow keys move through the
 * suggestions, Enter picks one, Escape closes the list. Only a picked suggestion
 * counts: typed text alone is not a place.
 */
export function PlaceAutocomplete({
  label,
  value,
  onTextChange,
  onPick,
  error,
  placeholder,
  inputRef,
}: PlaceAutocompleteProps) {
  const id = useId()
  const listId = `${id}-list`
  const statusId = `${id}-status`
  const errorId = `${id}-error`
  const [open, setOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)
  const search = usePlaceSearch(value.text, value.place === null)

  const results = search.status === 'done' ? search.results : []
  const listOpen = open && results.length > 0
  const active = listOpen && activeIndex >= 0 && activeIndex < results.length ? activeIndex : -1

  function pick(place: PlaceSuggestion) {
    onPick(place)
    setOpen(false)
    setActiveIndex(-1)
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    switch (event.key) {
      case 'ArrowDown':
        event.preventDefault()
        setOpen(true)
        setActiveIndex(results.length === 0 ? -1 : Math.min(active + 1, results.length - 1))
        break
      case 'ArrowUp':
        event.preventDefault()
        setActiveIndex(Math.max(active - 1, 0))
        break
      case 'Enter': {
        const place = active >= 0 ? results[active] : undefined
        if (place !== undefined) {
          event.preventDefault() // pick the suggestion, don't submit the form
          pick(place)
        }
        break
      }
      case 'Escape':
        if (listOpen) {
          event.preventDefault()
          setOpen(false)
          setActiveIndex(-1)
        }
        break
    }
  }

  const status = statusText(search, open)
  const describedBy = [error ? errorId : null, status ? statusId : null].filter(Boolean).join(' ')

  return (
    <div className="relative">
      <label htmlFor={id} className="block text-sm font-medium text-slate-800">
        {label}
      </label>
      <input
        ref={inputRef}
        id={id}
        type="text"
        role="combobox"
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder}
        aria-autocomplete="list"
        aria-expanded={listOpen}
        aria-controls={listId}
        aria-activedescendant={active >= 0 ? `${id}-option-${active}` : undefined}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy || undefined}
        value={value.text}
        onChange={(event) => {
          onTextChange(event.target.value)
          setOpen(true)
          setActiveIndex(-1)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
        className={`mt-1 w-full rounded-md border px-3 py-2 text-sm text-slate-900 shadow-sm outline-none focus:ring-2 ${
          error ? 'border-red-500 focus:ring-red-200' : 'border-slate-300 focus:border-sky-600 focus:ring-sky-200'
        }`}
      />
      <ul
        id={listId}
        role="listbox"
        aria-label={`${label} suggestions`}
        hidden={!listOpen}
        className="absolute z-20 mt-1 max-h-60 w-full overflow-auto rounded-md border border-slate-200 bg-white py-1 text-sm shadow-lg"
      >
        {results.map((place, index) => (
          <li
            key={place.id}
            id={`${id}-option-${index}`}
            role="option"
            aria-selected={index === active}
            // mousedown, not click: the input's blur would close the list before a click lands
            onMouseDown={(event) => {
              event.preventDefault()
              pick(place)
            }}
            onMouseEnter={() => setActiveIndex(index)}
            className={`cursor-pointer px-3 py-2 ${index === active ? 'bg-sky-100 text-sky-950' : 'text-slate-800'}`}
          >
            {place.label}
          </li>
        ))}
      </ul>
      {status && (
        <p
          id={statusId}
          aria-live="polite"
          className={`mt-1 text-xs ${search.status === 'error' ? 'text-amber-800' : 'text-slate-500'}`}
        >
          {status}
        </p>
      )}
      {error && (
        <p id={errorId} className="mt-1 text-xs text-red-700">
          {error}
        </p>
      )}
    </div>
  )
}

function statusText(search: ReturnType<typeof usePlaceSearch>, open: boolean): string | null {
  switch (search.status) {
    case 'loading':
      return open ? 'Searching…' : null
    case 'error':
      return search.message
    case 'done':
      return search.results.length === 0 ? 'No US places match. Try a city and state, such as Denver, CO.' : null
    case 'idle':
      return null
  }
}
