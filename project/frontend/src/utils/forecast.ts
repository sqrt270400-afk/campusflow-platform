import type { ForecastPoint } from '@/types'
import { asNumber, firstValue, optionalNumber } from '@/utils/domain'

export function forecastHorizon(point: ForecastPoint) {
  const direct = optionalNumber(firstValue(point, ['horizon_minutes', 'window_minutes', 'horizon', 'minutes', 'window']))
  if (direct !== null) return direct
  const generated = new Date(String(firstValue(point, ['generated_at', 'created_at']) || '')).getTime()
  const target = new Date(String(firstValue(point, ['target_at', 'target_time', 'forecast_time']) || '')).getTime()
  if (Number.isFinite(generated) && Number.isFinite(target) && target >= generated) return Math.round((target - generated) / 60000)
  return 0
}

export function forecastInventory(point: ForecastPoint) {
  return optionalNumber(firstValue(point, ['projected_quantity', 'predicted_inventory', 'forecast_inventory', 'estimated_inventory', 'inventory_forecast', 'predicted_stock', 'value']))
}

export function forecastInflow(point: ForecastPoint) {
  return optionalNumber(firstValue(point, ['net_inflow', 'predicted_inflow', 'inflow', 'expected_inflow']))
}

export function forecastOutflow(point: ForecastPoint) {
  return optionalNumber(firstValue(point, ['net_outflow', 'predicted_outflow', 'outflow', 'expected_outflow']))
}

export function forecastLabel(point: ForecastPoint) {
  const horizon = forecastHorizon(point)
  return horizon ? `${horizon} 分钟` : String(firstValue(point, ['target_at', 'target_time', 'forecast_time']) || '未知窗口')
}

export function forecastNet(point: ForecastPoint | null | undefined) {
  if (!point) return 0
  const inflow = forecastInflow(point)
  const outflow = forecastOutflow(point)
  if (inflow === null && outflow === null) return optionalNumber(firstValue(point, ['net_flow', 'predicted_net_flow'])) ?? 0
  return asNumber(inflow) - asNumber(outflow)
}