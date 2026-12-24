// Plain-language labels. Display text only; never used for any computation.

export const METRIC_SHORT: Record<string, string> = {
  viol_days_SNH: 'Ammonia violation time',
  viol_days_Ntot: 'Total nitrogen violation time',
  viol_days_TSS: 'Suspended solids violation time',
  viol_days_COD: 'COD violation time',
  viol_days_BOD5: 'BOD5 violation time',
  EQI: 'Effluent quality index',
  OCI: 'Operating cost index',
  AE: 'Aeration energy',
  PE: 'Pumping energy',
  ME: 'Mixing energy',
  energy_subtotal_AE_PE_ME: 'Aeration + pumping + mixing energy',
}

export function metricLabel(id: string | null | undefined, catalog?: { id: string; label: string }[]): string {
  if (!id) return ''
  return METRIC_SHORT[id] || catalog?.find((m) => m.id === id)?.label || statisticOf(id)?.title || id
}

export const METRIC_GROUPS: { title: string; ids: string[] }[] = [
  { title: 'Violation duration (days)', ids: ['viol_days_SNH', 'viol_days_Ntot', 'viol_days_TSS', 'viol_days_COD', 'viol_days_BOD5'] },
  { title: 'Indices', ids: ['EQI', 'OCI'] },
  { title: 'Energy (kWh/d)', ids: ['AE', 'PE', 'ME', 'energy_subtotal_AE_PE_ME'] },
]

export const OP_LABEL: Record<string, string> = { '<': '<', '<=': '≤', '>': '>', '>=': '≥' }
export const OP_WORDS: Record<string, string> = { '<': 'below', '<=': 'at most', '>': 'above', '>=': 'at least' }

export const ENERGY_OPTION_HELP: Record<string, { title: string; body: string }> = {
  AE: { title: 'Aeration energy', body: 'Blower electricity only (kWh/d).' },
  energy_subtotal_AE_PE_ME: { title: 'Aeration + pumping + mixing', body: 'Modeled electricity subtotal (kWh/d).' },
  OCI: { title: 'Operating cost index', body: 'BSM2 dimensionless index. Not money.' },
}

const COMPONENT_NAME: Record<string, string> = {
  SNH: 'Ammonia', SNO: 'Nitrate and nitrite', TKN: 'Kjeldahl nitrogen', Ntot: 'Total nitrogen', TSS: 'Suspended solids', COD: 'COD', BOD5: 'BOD5',
}
const STATISTIC: Record<string, { title: string; body: string }> = {
  viol_days: { title: 'violation time', body: 'Total time above the limit' },
  viol_events: { title: 'violation events', body: 'Separate periods above the limit' },
  viol_pct: { title: 'violation time share', body: 'Share of the simulated time above the limit' },
  fw_mean: { title: 'mean concentration', body: 'Flow-weighted mean over the simulated period' },
  p95: { title: '95th percentile concentration', body: '95th percentile over the simulated period' },
}
const UNIT_WORDS: Record<string, string> = { d: 'days' }

/** Title and description for a violation or concentration metric, from its two parts (statistic and component). */
function statisticOf(id: string): { title: string; body: string } | undefined {
  const [, stat, comp] = /^(viol_days|viol_events|viol_pct|fw_mean|p95)_(.+)$/.exec(id) ?? []
  return stat && COMPONENT_NAME[comp] ? { title: `${COMPONENT_NAME[comp]} ${STATISTIC[stat].title}`, body: STATISTIC[stat].body } : undefined
}

const UNIT: Record<string, string> = { EQI: 'kg PU/d', OCI: '', AE: 'kWh/d', PE: 'kWh/d', ME: 'kWh/d', energy_subtotal_AE_PE_ME: 'kWh/d' }
const FAMILY_UNIT: Record<string, string> = { viol_days: 'days', viol_events: 'events', viol_pct: '%', fw_mean: 'g/m3', p95: 'g/m3' }
/** The unit a limit on this metric is given in. A count of events is never shown as days. */
export const unitOf = (id: string): string => UNIT[id] ?? FAMILY_UNIT[/^(viol_days|viol_events|viol_pct|fw_mean|p95)_/.exec(id)?.[1] ?? ''] ?? ''

export const isConcentration = (id: string) => /^(fw_mean|p95)_/.test(id)

/** "fw_mean_SNH < 2" as a reader would write it. The server's text keeps the internal id. */
export function limitWords(detail: string): string {
  return detail.replace(/\b(?:fw_mean|p95|viol_events|viol_pct)_\w+ (?:[<>]=?) [\d.e+-]+/g, (s) => {
    const [id, op, value] = s.split(' ')
    return `${metricLabel(id)} ${OP_LABEL[op]} ${value} ${unitOf(id)}`
  })
}

/** A metric offered as an answer: a readable name, and what it measures with the catalog's unit. Never the internal id. */
export function metricOption(id: string, catalog?: { id: string; label: string; unit: string }[]): { title: string; body: string } {
  if (ENERGY_OPTION_HELP[id]) return ENERGY_OPTION_HELP[id]
  const m = catalog?.find((x) => x.id === id)
  const unit = m?.unit ? UNIT_WORDS[m.unit] ?? m.unit : ''
  const s = statisticOf(id)
  if (s) return { title: s.title, body: `${s.body}${unit ? ` (${unit})` : ''}.` }
  return { title: METRIC_SHORT[id] ?? m?.label ?? 'Unnamed quantity', body: unit ? `Unit: ${unit}.` : '' }
}

export const CONFIG_INFO: Record<string, { key: string; title: string; short: string }> = {
  ref_1min: { key: 'A', title: 'MATLAB reference routing, 1-minute step', short: 'Reference 1-min' },
  ref_15min: { key: 'B', title: 'MATLAB reference routing, 15-minute step', short: 'Reference 15-min' },
  pkg_1min: { key: 'C', title: 'Package bypass routing, 1-minute step', short: 'Package 1-min' },
  pkg_15min: { key: 'D', title: 'Package bypass routing, 15-minute step', short: 'Package 15-min' },
}
const UPLOAD_CONFIG_INFO: Record<string, { key: string; title: string; short: string }> = {
  ref_1min: { key: 'A', title: 'Your uploaded results, 1-minute step', short: 'Yours 1-min' },
  ref_15min: { key: 'B', title: 'Your uploaded results, 15-minute step', short: 'Yours 15-min' },
}
/** A configuration's names; for uploaded results no routing is claimed, only the timestep the file declares. */
export function configInfo(id: string, uploaded?: boolean) {
  return (uploaded && UPLOAD_CONFIG_INFO[id]) || CONFIG_INFO[id]
}
// M4 review: an application default is never presented as the user's choice
export const CONFIG_ORIGIN_LABEL: Record<string, string> = {
  default: 'Application default. Your request did not specify a configuration.',
  request_text: 'Stated in your request',
  form: 'Selected in the builder',
  unrecorded: 'Source not recorded',
}
export function configOrigin(request?: { config_origin?: string } | null, interp?: { config_id: string | null; selection_origin?: Record<string, string> } | null): string {
  if (request?.config_origin) return request.config_origin
  if (!interp) return 'unrecorded'
  if (!interp.config_id) return 'default'
  return interp.selection_origin?.config_id === 'form' ? 'form' : 'request_text'
}
export const CONFIG_BY_KEY: Record<string, string> = { A: 'ref_1min', B: 'ref_15min', C: 'pkg_1min', D: 'pkg_15min' }

export const SCENARIO_INFO: Record<string, string> = {
  S075: '0.75x aeration',
  S100: '1.00x aeration (default)',
  S125: '1.25x aeration',
}

export const OUTCOME_INFO: Record<string, { label: string; title: string; tone: 'fail' | 'pass' | 'neutral' | 'sens' }> = {
  INFEASIBLE: { label: 'No scenario passes', title: 'Infeasible. No tested scenario meets all your limits.', tone: 'fail' },
  FEASIBLE_UNIQUE: { label: 'One scenario passes', title: 'Exactly one tested scenario meets all your limits.', tone: 'pass' },
  FEASIBLE_BEST: { label: 'Best passing scenario', title: 'Several scenarios meet your limits. One ranks best on your objective.', tone: 'pass' },
  FEASIBLE_TIE: { label: 'Several pass, tied', title: 'Several scenarios meet your limits and tie on your objective.', tone: 'pass' },
  FEASIBLE_NO_OBJECTIVE: { label: 'Several pass', title: 'Several scenarios meet your limits. No objective was set, so none is ranked.', tone: 'pass' },
  COMPARISON_ONLY: { label: 'Comparison', title: 'Comparison of the tested scenarios.', tone: 'neutral' },
  NOT_ANSWERABLE: { label: 'Not answerable', title: 'Not answerable from the tested scenarios.', tone: 'neutral' },
}

/** A partial answer (the user left a part of the question out) never speaks of all the limits. */
export function outcomeTitle(cls: string, partial: boolean): string {
  const t = OUTCOME_INFO[cls].title
  return partial ? t.replace('all your limits', 'the limits that were checked').replace('your limits', 'the limits that were checked') : t
}

export const STABILITY_LABEL: Record<string, string> = {
  STABLE_ACROSS_TESTED_CONFIGS: 'Stable across all four configurations',
  SENSITIVE_TO_TIMESTEP: 'Changes with the simulation timestep',
  SENSITIVE_TO_ROUTING: 'Changes with the storm-bypass routing',
  SENSITIVE_TO_BOTH: 'Changes with timestep and routing',
  NOT_APPLICABLE: 'Not applicable',
}

export const FLAG_LABEL: Record<string, string> = {
  SENSITIVE_TO_TIMESTEP: 'Timestep-sensitive',
  SENSITIVE_TO_ROUTING: 'Routing-sensitive',
  SENSITIVE_TO_BOTH: 'Timestep- and routing-sensitive',
  NEAR_THRESHOLD: 'Near the threshold',
}

export const UNSUPPORTED_LABEL: Record<string, string> = {
  UNSIMULATED_SETTING: 'Untested setting',
  OPTIMIZATION: 'Optimization',
  CLOSED_LOOP: 'Closed-loop control',
  REAL_PLANT_SAFETY: 'Real-plant safety',
  COMPLIANCE: 'Permit compliance',
  OTHER_PLANT_OR_INFLUENT: 'Other plant or influent',
  SENSOR_DIAGNOSIS: 'Sensor diagnosis',
  OUT_OF_DOMAIN: 'Outside scope',
}

export const STAGES: { id: string; title: string; blurb: string }[] = [
  { id: 'interpret', title: 'Interpret', blurb: 'Your words become a structured request. Every number keeps its source span.' },
  { id: 'validate', title: 'Validate', blurb: 'Thirteen code rules. No invented thresholds; vague terms trigger a question.' },
  { id: 'tools', title: 'Compute', blurb: 'Deterministic tools read precomputed BSM2 results. Nothing is simulated or interpolated.' },
  { id: 'outcome', title: 'Decide', blurb: 'Feasibility, ranking and sensitivity are decided in code, then frozen as claims.' },
  { id: 'explain', title: 'Explain', blurb: 'The explainer may only reference claims. It cannot write its own numbers.' },
  { id: 'verify', title: 'Verify', blurb: 'Twelve separate deterministic checks. Any failure means repair or a deterministic fallback.' },
]

// M5: who actually produced each stage of an analysis, from the server's per-analysis model_usage. Never assumed.
export type ModelTone = 'pass' | 'sens' | 'neutral'
export function modelSourceLabel(stage: 'interpret' | 'explain', u?: { source: string; model: string | null; fallback_reason: string | null; calls_ok?: number; failure_codes?: string[] } | null): { text: string; tone: ModelTone } {
  const what = stage === 'interpret' ? 'deterministic rules' : 'a deterministic template'
  switch (u?.source) {
    case 'real_model':
      return { text: `AI model ${u.model}, identity verified`, tone: 'pass' }
    case 'real_model_unverified':
      return { text: `AI model ${u.model}, identity not confirmed by the router`, tone: 'sens' }
    case 'mock':
      return { text: `No AI model: ${what}`, tone: 'neutral' }
    case 'deterministic_fallback':
      // The model answered and was not accepted: that is not "unavailable", and some of its sections may be shown
      if (stage === 'explain' && (u.calls_ok ?? 0) > 0) return { text: 'AI model replied, but its explanation was not accepted as a whole. Each section says who wrote it', tone: 'sens' }
      if ((u.failure_codes ?? []).some((c) => c === 'LLM_SCHEMA_INVALID' || c === 'LLM_PROVIDER_MISMATCH')) return { text: `AI model reply not accepted; ${what} used instead`, tone: 'sens' }
      return { text: `AI model unavailable${u.fallback_reason ? ` (${u.fallback_reason})` : ''}; ${what} used instead`, tone: 'sens' }
    case 'not_called':
      return { text: 'Not needed for this result', tone: 'neutral' }
    default:
      return { text: 'Not recorded', tone: 'neutral' }
  }
}

// M5: the header describes the configured provider from /healthz, not a hard-coded value.
export function headerModelLabel(h: { provider: string; model?: string | null; circuit_breaker?: { open: boolean } }): { label: string; title: string; tone: ModelTone } {
  if (h.provider === 'mock')
    return { label: 'none (deterministic)', tone: 'neutral', title: 'No AI model is configured. Interpretation uses deterministic rules and explanations use a deterministic template.' }
  if (h.provider === 'fault_injection')
    return { label: 'test fault injection', tone: 'sens', title: 'Test build: the model is replaced by deliberately faulty responses.' }
  if (h.circuit_breaker?.open)
    return { label: 'unavailable, rules in use', tone: 'sens', title: `${h.model ?? h.provider} failed repeatedly; deterministic rules are used until it recovers.` }
  return { label: h.model ?? h.provider, tone: 'neutral', title: 'Configured AI model. Each analysis shows whether this model actually answered and whether its identity was verified.' }
}
