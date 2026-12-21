import type { Identifier, Role, Site, UnknownRecord, WorkOrder } from '@/types'

export const roleNames: Record<string, string> = {
  ADM: '系统管理员',
  DISP: '交通调度员',
  AI: '算法 / 数据管理员',
  OPS: '站点运维人员',
  ACC: '值班验收人员',
  RO: '监督审计员',
}

export const demoAccounts: Array<{ role: Role; username: string; scope: string }> = [
  { role: 'ADM', username: 'admin', scope: '环境与受控配置' },
  { role: 'DISP', username: 'dispatcher', scope: '全局调度与派发' },
  { role: 'AI', username: 'algorithm', scope: '观测、校准与预测' },
  { role: 'OPS', username: 'operator', scope: '仅本人执行任务' },
  { role: 'ACC', username: 'acceptor', scope: '独立验收与复核' },
  { role: 'RO', username: 'viewer', scope: '聚合内容只读' },
]

export function asRecord(value: unknown): UnknownRecord {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as UnknownRecord : {}
}

export function asText(value: unknown, fallback = '—') {
  if (typeof value === 'string' && value.trim()) return value
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return fallback
}

export function asNumber(value: unknown, fallback = 0) {
  const number = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(number) ? number : fallback
}

export function optionalNumber(value: unknown) {
  if (value === null || value === undefined || value === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

export function firstValue(record: UnknownRecord, keys: string[]) {
  for (const key of keys) {
    if (record[key] !== undefined && record[key] !== null) return record[key]
  }
  return undefined
}

export function identifier(value: unknown): Identifier {
  return typeof value === 'number' ? value : asText(value, '')
}

export function siteId(site: Site) {
  return identifier(firstValue(site, ['id', 'site_id', 'code']))
}

export function siteName(site: Site) {
  return asText(firstValue(site, ['name', 'site_name', 'title', 'code']), `站点 ${siteId(site)}`)
}

export function siteCoordinate(site: Site, axis: 'x' | 'y') {
  const nested = asRecord(firstValue(site, ['position', 'coordinates', 'location']))
  const direct = firstValue(site, [axis, `${axis}_percent`, `map_${axis}`])
  const value = direct ?? nested[axis] ?? nested[`${axis}_percent`]
  const number = asNumber(value, axis === 'x' ? 50 : 50)
  return Math.min(96, Math.max(4, number > 1 && number <= 100 ? number : number <= 1 ? number * 100 : number))
}

export function inventoryOf(site: Site) {
  return optionalNumber(firstValue(site, ['operational_quantity', 'current_quantity', 'operational_inventory', 'current_inventory', 'inventory', 'stock', 'business_inventory', 'inventory_count']))
}

export function aiCountOf(site: Site) {
  if (Object.hasOwn(site, 'ai_observed_count')) return optionalNumber(site.ai_observed_count)
  const direct = optionalNumber(firstValue(site, ['ai_observed_count', 'ai_count', 'observed_count', 'vision_count', 'latest_ai_count']))
  if (direct !== null) return direct
  const observation = asRecord(firstValue(site, ['latest_observation']))
  return observation.processing_method === 'MODEL' ? optionalNumber(firstValue(observation, ['count', 'raw_count', 'observed_count'])) : null
}

export function capacityOf(site: Site) {
  return optionalNumber(firstValue(site, ['capacity', 'max_capacity', 'total_capacity']))
}

export function riskOf(site: Site) {
  const risk = firstValue(site, ['risk_level', 'risk_heat', 'risk', 'risk_status', 'alert_level'])
  return asText(typeof risk === 'object' ? firstValue(asRecord(risk), ['level', 'status']) : risk, 'NOT_MEASURED').toUpperCase()
}

export function sourceOf(record: UnknownRecord) {
  return asText(firstValue(record, ['source_label', 'source', 'data_source', 'origin']), 'NOT_MEASURED').toUpperCase()
}

export function qualityOf(record: UnknownRecord) {
  const quality = firstValue(record, ['quality', 'quality_status', 'data_quality'])
  return asText(typeof quality === 'object' ? firstValue(asRecord(quality), ['status', 'quality', 'state']) : quality, 'NOT_MEASURED')
}

export function formatQuantity(value: unknown) {
  const number = optionalNumber(value)
  return number === null ? '未测量' : `${new Intl.NumberFormat('zh-CN').format(number)} 辆`
}

export function formatDate(value: unknown) {
  if (!value) return '未记录'
  const date = new Date(String(value))
  if (Number.isNaN(date.getTime())) return String(value)
  return `${new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date)} 北京时间`
}

export const workorderStates = [
  { key: 'PENDING_REVIEW', label: '待审核', tone: 'muted' },
  { key: 'PENDING_ASSIGNMENT', label: '待派发', tone: 'cyan' },
  { key: 'PENDING_ACCEPTANCE', label: '待接单', tone: 'amber' },
  { key: 'IN_PROGRESS', label: '执行中', tone: 'cyan' },
  { key: 'PENDING_VERIFICATION', label: '待验收', tone: 'violet' },
  { key: 'COMPLETED', label: '已完成', tone: 'green' },
  { key: 'CANCELLED', label: '已取消', tone: 'muted' },
  { key: 'REJECTED', label: '已驳回', tone: 'red' },
] as const

const stateAliases: Record<string, string> = {
  待审核: 'PENDING_REVIEW',
  待派发: 'PENDING_ASSIGNMENT',
  PENDING_ASSIGN: 'PENDING_ASSIGNMENT',
  PENDING_DISPATCH: 'PENDING_ASSIGNMENT',
  TO_ASSIGN: 'PENDING_ASSIGNMENT',
  待接单: 'PENDING_ACCEPTANCE',
  ASSIGNED: 'PENDING_ACCEPTANCE',
  PENDING_ACCEPT: 'PENDING_ACCEPTANCE',
  PENDING_CLAIM: 'PENDING_ACCEPTANCE',
  TO_ACCEPT: 'PENDING_ACCEPTANCE',
  执行中: 'IN_PROGRESS',
  PROCESSING: 'IN_PROGRESS',
  EXECUTING: 'IN_PROGRESS',
  待验收: 'PENDING_VERIFICATION',
  SUBMITTED: 'PENDING_VERIFICATION',
  PENDING_VERIFY: 'PENDING_VERIFICATION',
  PENDING_INSPECTION: 'PENDING_VERIFICATION',
  已完成: 'COMPLETED',
  DONE: 'COMPLETED',
  已取消: 'CANCELLED',
  CANCELED: 'CANCELLED',
  已驳回: 'REJECTED',
}

export function canonicalWorkorderStatus(order: WorkOrder) {
  const raw = asText(firstValue(order, ['status', 'state']), 'UNKNOWN').toUpperCase()
  return stateAliases[raw] || raw
}

export function countWorkordersByStatus(orders: readonly WorkOrder[]) {
  const counts = new Map<string, number>()
  for (const order of orders) {
    const status = canonicalWorkorderStatus(order)
    counts.set(status, (counts.get(status) ?? 0) + 1)
  }
  return counts
}

export function workorderStatusLabel(order: WorkOrder) {
  const status = canonicalWorkorderStatus(order)
  return workorderStates.find((state) => state.key === status)?.label || status
}

export function workorderTitle(order: WorkOrder) {
  const fallback = order.workorder_type === 'BUS_CAPACITY_REVIEW' ? '巴士运力人工复核' : order.workorder_type === 'DEVICE_REVIEW' ? '设备质量人工复核' : order.workorder_type === 'INVENTORY_CORRECTION' ? '关联库存更正' : '单车调拨工单'
  const title = typeof order.title === 'string' ? order.title.replace(String(order.id), '').replace(/#\s*$/, '').trim() : ''
  return title || fallback
}

export function shortReference(value: unknown) {
  const id = asText(value, '')
  const tail = id.split('-').at(-1) || id
  return (tail.length > 8 ? tail.slice(0, 8) : tail).toUpperCase() || '—'
}

const displayLabels: Record<string, string> = {
  NOT_MEASURED: '未测量', NOT_VALIDATED: '待验证', PENDING_VALIDATION: '待验证', PROPOSED: '待确认', PROTOTYPE: '待验证',
  PENDING_REVIEW: '待审核', APPROVED: '已通过', COMPLETED: '已完成', CANCELLED: '已取消', EXPIRED: '已过期',
  PENDING_APPROVAL: '待审批', PASS: '通过', BLOCKED: '受限', WARNING: '预警',
  HIGH: '高风险', MEDIUM: '预警', LOW: '低风险', NORMAL: '正常', HEALTHY: '正常',
  VALID: '有效', BLURRY: '模糊', OCCLUDED: '遮挡', LOW_CONFIDENCE: '低置信度', STALE: '已过时',
  NO_FRAME: '无画面', OFFLINE: '离线', MODEL: '模型识别', MANUAL: '人工计数', SIMULATED: '仿真', REAL: '授权真实', REPLAY: '回放',
  UNAVAILABLE: '不可用', FAILED: '失败', DEGRADED: '降级', RECORDED: '已记录', DENIED: '已拒绝',
  ACCEPTED: '已接受', UP: '在线', CONNECTED: '已连接', NO_ACTIVE_CONNECTION: '无活动连接',
  DEV: '开发环境', TEST: '测试环境', PROD: '生产环境',
}

export function displayLabel(value: unknown) {
  const text = asText(value, '—')
  return displayLabels[text.toUpperCase()] || text
}

export function orderSiteId(order: WorkOrder, kind: 'source' | 'target') {
  const keys = kind === 'source'
    ? ['source_site_id', 'from_site_id', 'origin_site_id', 'source_id']
    : ['target_site_id', 'to_site_id', 'destination_site_id', 'target_id']
  return identifier(firstValue(order, keys))
}

export function siteLabelById(sites: Site[], id: Identifier) {
  const site = sites.find((item) => String(siteId(item)) === String(id))
  return site ? siteName(site) : id === '' ? '待指定' : `站点 ${id}`
}

export function errorText(error: unknown) {
  return error instanceof Error ? error.message : '操作失败，请稍后重试'
}

export function statusTone(value: unknown) {
  const status = asText(value).toUpperCase()
  if (['HIGH', 'CRITICAL', 'FAILED', 'ERROR', 'REJECTED', 'OFFLINE'].some((item) => status.includes(item))) return 'red'
  if (['MEDIUM', 'WARNING', 'PENDING', 'DEGRADED', 'STALE', 'LOW'].some((item) => status.includes(item))) return 'amber'
  if (['NORMAL', 'HEALTHY', 'ONLINE', 'COMPLETED', 'SUCCESS', 'VALID'].some((item) => status.includes(item))) return 'green'
  return 'muted'
}
