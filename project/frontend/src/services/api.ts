import type {
  AuthResponse,
  DashboardData,
  ForecastPoint,
  Observation,
  OperationsData,
  ReportData,
  SimulationCase,
  Site,
  Suggestion,
  UnknownRecord,
  User,
  WorkOrder,
} from '@/types'
import type { AdviceScope, AutoDispatchRun, DemoSnapshot, ManualWorkorderOptions, RegionAsset, RegionRecognition, WorkorderResponse } from '@/types/demo'

function resolveApiBase() {
  const configured = String(import.meta.env.VITE_API_BASE_URL || '/api').trim()
  const url = new URL(configured, window.location.origin)
  if (url.origin !== window.location.origin) throw new Error('VITE_API_BASE_URL 必须与前端同源，禁止向其他域发送会话')
  return url.pathname.replace(/\/$/, '')
}

const API_BASE = resolveApiBase()

export class ApiError extends Error {
  status: number
  payload: unknown

  constructor(message: string, status: number, payload: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.payload = payload
  }
}

function errorMessage(payload: unknown, fallback: string) {
  if (typeof payload === 'string' && payload) return payload
  if (payload && typeof payload === 'object') {
    const record = payload as UnknownRecord
    for (const key of ['message', 'detail', 'error', 'reason']) {
      const value = record[key]
      if (typeof value === 'string' && value) return value
      if (Array.isArray(value)) {
        const text = value.map((item) => {
          if (item && typeof item === 'object') {
            const entry = item as UnknownRecord
            return String(entry.msg || entry.message || JSON.stringify(item))
          }
          return String(item)
        }).join('；')
        if (text) return text
      }
    }
  }
  return fallback
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  headers.set('X-Requested-With', 'XMLHttpRequest')
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, headers, credentials: 'include' })
  } catch (error) {
    throw new ApiError(error instanceof Error ? `网络请求失败：${error.message}` : '网络请求失败', 0, error)
  }
  const contentType = response.headers.get('content-type') || ''
  const payload = response.status === 204
    ? null
    : contentType.includes('application/json')
      ? await response.json()
      : await response.text()
  if (!response.ok) {
    if (response.status === 401 && path !== '/auth/login') {
      window.dispatchEvent(new CustomEvent('campusflow:unauthorized'))
    }
    throw new ApiError(errorMessage(payload, `请求失败（HTTP ${response.status}）`), response.status, payload)
  }
  return payload as T
}

function unwrap<T>(payload: unknown): T {
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const record = payload as UnknownRecord
    if (record.data !== undefined) return record.data as T
  }
  return payload as T
}

export function listFrom<T>(payload: unknown, keys: string[] = []): T[] {
  const value = unwrap<unknown>(payload)
  if (Array.isArray(value)) return value as T[]
  if (value && typeof value === 'object') {
    const record = value as UnknownRecord
    for (const key of [...keys, 'items', 'results', 'rows', 'list']) {
      if (Array.isArray(record[key])) return record[key] as T[]
    }
  }
  return []
}

function queryString(params: UnknownRecord) {
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') query.set(key, String(value))
  })
  const text = query.toString()
  return text ? `?${text}` : ''
}

async function getList<T>(path: string, keys: string[] = []) {
  return listFrom<T>(await request<unknown>(path), keys)
}

function post<T>(path: string, body?: unknown) {
  return request<T>(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

export const api = {
  siteTimeline: <T>(id: string, limit: number, signal: AbortSignal) => request<T>(`/sites/${encodeURIComponent(id)}/timeline${queryString({ limit })}`, { signal }),
  siteInventoryHistory: <T>(id: string, startDate: string, endDate: string, signal: AbortSignal) =>
    request<T>(`/sites/${encodeURIComponent(id)}/inventory-history${queryString({ start_date: startDate, end_date: endDate })}`, { signal }),
  login: (username: string, password: string) => post<AuthResponse>('/auth/login', { username, password }),
  me: () => request<unknown>('/auth/me').then((payload) => {
    const record = payload as UnknownRecord
    return (record.user || unwrap<User>(payload)) as User
  }),
  logout: () => post<unknown>('/auth/logout'),
  dashboard: (signal?: AbortSignal) => request<unknown>('/dashboard', { signal }).then((payload) => unwrap<DashboardData>(payload)),
  sites: () => getList<Site>('/sites', ['sites']),
  forecasts: (siteId?: string | number) => getList<ForecastPoint>(`/forecasts${queryString({ site_id: siteId })}`, ['forecasts']),
  forecastHistory: (siteId: string, horizon: number, signal: AbortSignal) => request<{ items: ForecastPoint[] }>(
    `/forecasts/history${queryString({ site_id: siteId, horizon_minutes: horizon })}`, { signal }),
  generateForecast: (siteId: string) => post<UnknownRecord>(`/forecasts/generate${queryString({ site_id: siteId })}`),
  suggestions: (focusId?: string) => getList<Suggestion>(`/dispatch/suggestions${queryString({ focus_id: focusId })}`, ['suggestions']),
  evaluateDispatch: (siteId: string | number) => post<unknown>('/dispatch/evaluate', { site_id: siteId }),
  createAutoDispatch: (body: { source_site_id: string; target_site_id: string; planned_quantity?: number; all_available: boolean; reason: string; request_key: string }) => post<AutoDispatchRun>('/dispatch/auto-runs', body),
  autoDispatches: () => request<{ items: AutoDispatchRun[] }>('/dispatch/auto-runs'),
  autoDispatchDetail: (id: string, signal?: AbortSignal) => request<AutoDispatchRun>(`/dispatch/auto-runs/${encodeURIComponent(id)}`, { signal }),
  approveSuggestion: (id: string | number) => post<WorkorderResponse>(`/dispatch/suggestions/${encodeURIComponent(id)}/approve`),
  rejectSuggestion: (id: string | number, reason: string) => post<unknown>(`/dispatch/suggestions/${encodeURIComponent(id)}/reject`, { decision: 'REJECT', reason }),
  workorders: (focusId?: string) => getList<WorkOrder>(`/workorders${queryString({ focus_id: focusId })}`, ['workorders']),
  reviewWorkorder: (id: string | number, decision: 'APPROVE' | 'REJECT', reason: string) => post<unknown>(`/workorders/${encodeURIComponent(id)}/review`, { decision, reason }),
  reviseWorkorder: (id: string | number, reason: string) => post<unknown>(`/workorders/${encodeURIComponent(id)}/revise`, { reason }),
  returnWorkorder: (id: string | number, reason: string) => post<unknown>(`/workorders/${encodeURIComponent(id)}/return`, { reason }),
  correctWorkorder: (id: string | number, body: UnknownRecord) => post<unknown>(`/workorders/${encodeURIComponent(id)}/corrections`, body),
  assignWorkorder: (id: string | number, assigneeId: string | number) => post<WorkorderResponse>(`/workorders/${encodeURIComponent(id)}/assign`, { assignee_id: assigneeId, reason: '人工调度下发' }),
  manualWorkorderOptions: () => request<ManualWorkorderOptions>('/workorders/manual-options'),
  createManualWorkorder: (body: { source_site_id: string; target_site_id: string; planned_quantity: number; reason: string; request_key?: string }) => post<WorkorderResponse>('/workorders/manual', body),
  acceptWorkorder: (id: string | number) => post<unknown>(`/workorders/${encodeURIComponent(id)}/accept`),
  rejectWorkorder: (id: string | number, reason: string) => post<unknown>(`/workorders/${encodeURIComponent(id)}/reject`, { reason }),
  submitWorkorder: (id: string | number, body: { actual_quantity: number; note: string; evidence: Array<{ name: string }>; attachments?: Array<{ image_base64: string }>; attachments_reviewed?: boolean }) => post<unknown>(`/workorders/${encodeURIComponent(id)}/submit`, body),
  workorderAttachmentUrl: (id: string | number, attachmentId: string) => `${API_BASE}/workorders/${encodeURIComponent(id)}/attachments/${encodeURIComponent(attachmentId)}`,
  acceptWorkorderResult: (id: string | number, body: { approved: boolean; reason: string; submissionId?: string }) => post<unknown>(`/workorders/${encodeURIComponent(id)}/acceptance`, { decision: body.approved ? 'APPROVE' : 'RETURN', note: body.reason, submission_id: body.submissionId }),
  cancelWorkorder: (id: string | number, reason: string) => post<unknown>(`/workorders/${encodeURIComponent(id)}/cancel`, { reason }),
  observations: (focusId?: string) => getList<Observation>(`/vision/observations${queryString({ focus_id: focusId })}`, ['observations']),
  createObservation: (body: UnknownRecord) => post<unknown>('/vision/observations', body),
  uploadObservation: (body: UnknownRecord) => post<{ observation: Observation }>('/vision/observations/upload', body),
  visionUploadOptions: () => request<{ max_bytes: number }>('/vision/upload-options'),
  calibrateObservation: (id: string | number, body: UnknownRecord) => post<unknown>(`/vision/observations/${encodeURIComponent(id)}/calibrate`, body),
  calibrateInventory: (body: UnknownRecord) => post<{ site: Site }>('/inventory/calibrate', body),
  updateSiteParameters: (id: string, body: UnknownRecord) => request<Site>(`/sites/${encodeURIComponent(id)}/parameters`, { method: 'PUT', body: JSON.stringify(body) }),
  dispatchParameters: () => request<Record<string, { value: number | boolean | string; unit: string; version: string }>>('/dispatch/parameters'),
  updateDispatchParameters: (body: UnknownRecord) => request<Record<string, { value: number | boolean | string; unit: string; version: string }>>('/dispatch/parameters', { method: 'PUT', body: JSON.stringify(body) }),
  observationImageUrl: (id: string | number) => `${API_BASE}/vision/observations/${encodeURIComponent(id)}/image`,
  simulationCases: () => getList<SimulationCase>('/simulation/cases', ['cases']),
  injectSimulationEvent: (body: UnknownRecord) => post<unknown>('/simulation/events', body),
  replaySimulation: (caseId: string | number, body: UnknownRecord = {}) => post<unknown>(`/simulation/replay/${encodeURIComponent(caseId)}`, body),
  previewCleanup: (replayRunId: string) => request<unknown>(`/simulation/cleanup/${encodeURIComponent(replayRunId)}`),
  executeCleanup: (replayRunId: string) => post<unknown>('/simulation/cleanup', { replay_run_id: replayRunId, confirm: true }),
  forecastEvaluation: (siteId?: string | number) => request<unknown>(`/forecasts/evaluation${queryString({ site_id: siteId })}`),
  busAssessments: () => getList<UnknownRecord>('/bus/assessments', ['assessments']),
  reports: (source?: string) => request<unknown>(`/reports${queryString({ source_label: source, source })}`).then((payload) => unwrap<ReportData>(payload)),
  operations: () => request<unknown>('/operations').then((payload) => unwrap<OperationsData>(payload)),
  demoSnapshot: (signal?: AbortSignal) => request<DemoSnapshot>('/demo/snapshot', { signal }),
  campusMapUrl: '/api/campus/map',
  regions: () => getList<RegionAsset>('/regions', ['regions']),
  recognizeRegion: (regionId: string, force = false, signal?: AbortSignal, asset?: string) => request<RegionRecognition>(
    `/regions/${encodeURIComponent(regionId)}/recognize${queryString({ force: force ? 'true' : undefined, asset: asset === 'default' ? undefined : asset })}`, { method: 'POST', signal }),
  recognizeRegionUpload: (regionId: string, file: File, signal: AbortSignal, origin?: 'video' | 'sample-video') => request<RegionRecognition>(
    `/regions/${encodeURIComponent(regionId)}/recognize-upload${queryString({ authorized: 'true', origin })}`, { method: 'POST', headers: { 'Content-Type': file.type }, body: file, signal }),
  aiStatus: (signal: AbortSignal) => request<{ configured: boolean; model?: string; message?: string }>('/ai/status', { signal }),
  aiAdvice: (body: { scope: AdviceScope; item_id?: string; question?: string; source?: string; target_id?: string; quantity?: number }, signal: AbortSignal) =>
    request<{ text: string; model: string; snapshot_at: string }>('/ai/advice', { method: 'POST', body: JSON.stringify(body), signal }),
}
