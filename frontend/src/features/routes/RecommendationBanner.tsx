import type { Ref } from 'react'
import type { AnalyzeTripResponse } from '../../types/api'

/** The backend's warning that every route crosses No Travel conditions. */
export const ALL_ROUTES_UNSAFE = 'all_routes_no_travel'

interface RecommendationBannerProps {
  result: AnalyzeTripResponse
  ref?: Ref<HTMLElement>
}

/**
 * Which route is recommended and the backend's reason, word for word. When every
 * route has No Travel miles the banner turns red and says so first: the recommended
 * route is then only the least risky option.
 */
export function RecommendationBanner({ result, ref }: RecommendationBannerProps) {
  const allUnsafe = result.warnings.find((warning) => warning.code === ALL_ROUTES_UNSAFE)

  return (
    <section
      ref={ref}
      aria-labelledby="recommendation-heading"
      className={`scroll-mt-4 rounded-lg border p-3 text-sm ${
        allUnsafe ? 'border-red-300 bg-red-50 text-red-950' : 'border-emerald-200 bg-emerald-50 text-emerald-950'
      }`}
    >
      {allUnsafe && (
        <div className="mb-2">
          <p className="font-semibold text-red-800">No safe route for this departure</p>
          <p>{allUnsafe.message}</p>
        </div>
      )}
      <h2 id="recommendation-heading" className="font-semibold">
        Recommended: {result.recommendation.label}
      </h2>
      <p className="mt-1">{result.recommendation.reason}</p>
    </section>
  )
}
