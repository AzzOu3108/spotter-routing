/**
 * The ranking rules, as the backend applies them (trips/domain/ranking.py). The
 * assessment's order is Severe, High, average risk, travel time; No Travel first is
 * this implementation's addition, and says so.
 */
export function HowRankingWorks() {
  return (
    <details className="rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-700">
      <summary className="cursor-pointer font-medium text-slate-900">How ranking works</summary>
      <p className="mt-2">Routes are compared on each rule in turn; the next rule only breaks a tie.</p>
      <ol className="mt-1 list-decimal space-y-0.5 pl-5">
        <li>
          Fewest No Travel miles <span className="text-slate-500">(an implementation decision: safety first)</span>
        </li>
        <li>Fewest Severe miles</li>
        <li>Fewest High miles</li>
        <li>Lowest average risk (0 Low to 4 No Travel)</li>
        <li>Shortest travel time</li>
      </ol>
      <p className="mt-2">
        Miles and average risk are compared at the precision shown (0.1). Missing weather never counts as Low: those
        miles are shown as unknown, and a route with more than 10% of them is marked “Incomplete forecast”.
      </p>
    </details>
  )
}
