import type { Site } from '@/types'
import { aiCountOf, inventoryOf, sourceOf } from '@/utils/domain'

export type InventoryBasis = 'operation' | 'ai'

export const sourceNames: Record<string, string> = {
  REAL: '授权真实',
  SIMULATED: '仿真数据',
  REPLAY: '版本回放',
}

export const basisNames: Record<InventoryBasis, string> = { operation: '运营库存', ai: 'AI 观测' }
export const updateHintHours: Record<InventoryBasis, number> = { operation: 24, ai: 1 }

export function measurementAge(at: string | null, referenceAt: number) {
  return at ? Math.max(0, Math.floor((referenceAt - Date.parse(at)) / 3_600_000)) : null
}

export function siteMeasurement(site: Site, basis: InventoryBasis) {
  const isAi = basis === 'ai'
  const at = isAi ? site.ai_observed_at : site.last_valid_at || site.updated_at
  const source = isAi ? site.ai_source_label : sourceOf(site)
  const count = isAi ? aiCountOf(site) : inventoryOf(site)
  return {
    source: source && Object.hasOwn(sourceNames, source) ? source : null,
    at: at && Number.isFinite(Date.parse(at)) ? at : null,
    count: count !== null && count >= 0 ? count : null,
    missingReason: isAi && site.ai_quality_status && site.ai_quality_status !== 'VALID'
      ? '最新模型观测无有效计数'
      : isAi ? '暂无模型计数' : '暂无库存记录',
  }
}
