import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { ROUTE_1 } from '../../test/analysis'
import type { Route } from '../../types/api'
import { CheckpointInspector } from './CheckpointInspector'

const ZONE = 'America/Denver'

function inspect(checkpointIndex: number | null, onSelectCheckpoint = vi.fn(), route: Route = ROUTE_1) {
  const checkpoint = checkpointIndex === null ? null : route.checkpoints[checkpointIndex]!
  render(<CheckpointInspector route={route} checkpoint={checkpoint} zone={ZONE} onSelectCheckpoint={onSelectCheckpoint} />)
  return onSelectCheckpoint
}

/** The inspector with its own selection, like the app. */
function Stateful() {
  const [checkpointId, setCheckpointId] = useState<string | null>(null)
  const checkpoint = ROUTE_1.checkpoints.find((cp) => cp.checkpoint_id === checkpointId) ?? null
  return <CheckpointInspector route={ROUTE_1} checkpoint={checkpoint} zone={ZONE} onSelectCheckpoint={setCheckpointId} />
}

function row(name: string) {
  return within(screen.getByRole('row', { name: new RegExp(`^${name}`) }))
}

describe('CheckpointInspector', () => {
  it('shows nothing without a route', () => {
    const { container } = render(
      <CheckpointInspector route={null} checkpoint={null} zone={ZONE} onSelectCheckpoint={vi.fn()} />,
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('offers to inspect the route, starting at its first checkpoint', async () => {
    const onSelect = inspect(null)

    await userEvent.click(screen.getByRole('button', { name: 'Inspect checkpoints' }))

    expect(onSelect).toHaveBeenCalledWith('route_1_cp_000')
  })

  it('shows distance, ETA, values with units, each risk and the overall risk', () => {
    inspect(1)

    expect(screen.getByRole('heading', { name: 'Checkpoint 2 of 4' })).toBeVisible()
    expect(screen.getByText('Route 1')).toBeVisible()
    expect(screen.getByText('Overall risk: High')).toBeVisible()
    expect(screen.getByText('280.5 mi')).toBeVisible()
    expect(screen.getByText('Tue, Dec 8, 12:20 PM MST')).toBeVisible()
    expect(row('Wind').getByText('41.3 mph')).toBeVisible()
    expect(row('Wind').getByText('High')).toBeVisible()
    expect(row('Rain').getByText('0.12 in/hr')).toBeVisible()
    expect(row('Rain').getByText('Moderate')).toBeVisible()
    expect(row('Snow').getByText('0.00 in/hr')).toBeVisible()
    expect(row('Snow').getByText('Low')).toBeVisible()
    expect(row('Gusts').getByText('55.9 mph')).toBeVisible()
    expect(row('Gusts').getByText('Display only')).toBeVisible()
  })

  it('says which forecast hours the values are from, in the origin zone', () => {
    inspect(1)

    expect(screen.getByText(/Wind: 12:00 PM MST, the forecast hour nearest the ETA/)).toBeVisible()
    expect(screen.getByText(/Rain, snow and gusts: 1:00 PM MST, the hourly total that covers the ETA/)).toBeVisible()
  })

  it('credits Open-Meteo next to the weather it shows', () => {
    inspect(1)

    const link = screen.getByRole('link', { name: 'Open-Meteo.com' })
    expect(link.closest('p')).toHaveTextContent('Weather data by Open-Meteo.com')
    expect(link).toHaveAttribute('href', 'https://open-meteo.com/')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener')
  })

  it('shows "No forecast" for an Unknown checkpoint, never Low', () => {
    inspect(3)

    expect(screen.getByText('No forecast for this checkpoint')).toBeVisible()
    for (const name of ['Wind', 'Rain', 'Snow']) {
      expect(row(name).getAllByText('No forecast')).toHaveLength(2) // the value and the risk
      expect(row(name).queryByText('Low')).not.toBeInTheDocument()
    }
    expect(row('Gusts').getByText('No forecast')).toBeVisible()
    expect(screen.getByText('Route 1 · Destination')).toBeVisible()
  })

  it('names No Travel in words', () => {
    inspect(2)

    expect(screen.getByText('Overall risk: No Travel')).toBeVisible()
  })

  it('marks the start', () => {
    inspect(0)

    expect(screen.getByText('Route 1 · Start')).toBeVisible()
  })

  it('moves along the route with Previous and Next', async () => {
    const onSelect = inspect(0)
    expect(screen.getByRole('button', { name: '← Previous' })).toBeDisabled()

    await userEvent.click(screen.getByRole('button', { name: 'Next →' }))

    expect(onSelect).toHaveBeenCalledWith('route_1_cp_001')
  })

  it('has no Next at the destination', async () => {
    const onSelect = inspect(3)
    expect(screen.getByRole('button', { name: 'Next →' })).toBeDisabled()

    await userEvent.click(screen.getByRole('button', { name: '← Previous' }))

    expect(onSelect).toHaveBeenCalledWith('route_1_cp_002')
  })

  it('works with the keyboard: open, step, close with Escape, focus returns', async () => {
    const user = userEvent.setup()
    render(<Stateful />)

    await user.tab()
    expect(screen.getByRole('button', { name: 'Inspect checkpoints' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('heading', { name: 'Checkpoint 1 of 4' })).toHaveFocus()

    await user.tab() // close button
    await user.tab() // the weather credit's link
    expect(screen.getByRole('link', { name: 'Open-Meteo.com' })).toHaveFocus()
    await user.tab() // Previous is disabled, so Next
    expect(screen.getByRole('button', { name: 'Next →' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('heading', { name: 'Checkpoint 2 of 4' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Next →' })).toHaveFocus()

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('heading')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Inspect checkpoints' })).toHaveFocus()
  })

  it('closes with the close button', async () => {
    const onSelect = inspect(1)

    await userEvent.click(screen.getByRole('button', { name: 'Close checkpoint details' }))

    expect(onSelect).toHaveBeenCalledWith(null)
  })
})
