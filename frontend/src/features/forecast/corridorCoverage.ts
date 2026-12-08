import type { Corridor } from '../../types/api'

/** For each hour after departure, how many corridor points have no forecast. */
export function pointsWithoutForecast(corridor: Corridor): number[] {
  return corridor.hours.map((_, hour) =>
    corridor.risk_score.reduce((count, scores) => count + ((scores[hour] ?? null) === null ? 1 : 0), 0),
  )
}
