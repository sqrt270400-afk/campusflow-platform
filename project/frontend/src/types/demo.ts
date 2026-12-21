import type { DashboardData, ForecastPoint, Observation, OperationsData, ReportData, SimulationCase, Site, Suggestion, UnknownRecord, WorkOrder } from '@/types'

export interface DemoSnapshot extends UnknownRecord {
  generated_at: string
  revision: string
  refresh_interval_ms: number
  animation?: { inventory_offsets?: number[] }
  sites: Site[]
  dashboard: DashboardData
  forecasts: Record<string, ForecastPoint[]>
  forecast_evaluations: Record<string, UnknownRecord>
  suggestions: Suggestion[]
  workorders: WorkOrder[]
  observations: Observation[]
  simulation_cases: SimulationCase[]
  reports: ReportData
  operations: OperationsData
}

export interface RegionAsset {
  id: string
  name: string
  site_id?: string | null
  image_url: string | null
  video_url?: string | null
  video_name?: string | null
  video_kind?: 'regional' | 'sample' | 'missing'
  map_point?: MapPoint | null
  images?: Array<{ id: string; name: string; image_url: string }>
  upload_max_bytes?: number
}

export interface MapPoint {
  x: number
  y: number
  width: number
  height: number
  scenario?: { x: number; y: number; intensity: number }
}

export interface RegionMetrics {
  average_confidence: number | null
  min_confidence: number | null
  max_confidence: number | null
  low_confidence_count: number
  low_confidence_ratio: number | null
  coverage_ratio: number
  capacity: number | null
  usage_ratio: number | null
}

export interface RegionAlert {
  code: string
  severity: 'CRITICAL' | 'WARNING' | 'INFO' | string
  message: string
}

export interface RegionSuggestion {
  type: 'BIKE_TRANSFER' | 'NONE' | string
  direction: 'IN' | 'OUT' | 'NONE' | string
  site_id?: string
  recommended_quantity: number
  reason: string
  severity: string
}

export interface RegionRecognition {
  region_id: string
  result_id?: string
  site_id?: string
  count: number
  annotated_image_url: string
  inference_ms: number
  provider_elapsed_ms: number
  model_load_ms: number
  annotation_ms: number
  image_width: number
  image_height: number
  device: string
  imgsz: number
  model_version: string
  detections: UnknownRecord[]
  metrics: RegionMetrics
  alerts: RegionAlert[]
  suggestion: RegionSuggestion
  rule_version: string
  cache_hit: boolean
  timings_ms?: Record<string, number>
}

export type AdviceScope = 'dashboard' | 'site' | 'region' | 'dispatch' | 'plan' | 'workorder' | 'forecast' | 'observation' | 'reports' | 'operations' | 'simulation'

export type AutoDispatchStatus = 'QUEUED' | 'ANALYZING' | 'ADVICE_READY' | 'WORKORDER_CREATED' | 'ASSIGNED' | 'EXECUTING' | 'SUBMITTED' | 'COMPLETED' | 'FAILED'

export interface AutoDispatchEvent {
  id: number
  status: AutoDispatchStatus
  message: string
  created_at: string
}

export interface AutoDispatchRun {
  id: string
  request_key: string
  requested_by: string
  source_site_id: string
  target_site_id: string
  source_name: string
  target_name: string
  planned_quantity: number
  reason: string
  status: AutoDispatchStatus
  source_label: 'SIMULATED'
  workorder_id: string | null
  workorder_status: string | null
  operator_id: string
  acceptor_id: string
  submission_id: string | null
  advice_text: string | null
  advice_model: string | null
  advice_snapshot_at: string | null
  error_code: string | null
  error_message: string | null
  correlation_id: string
  created_at: string
  updated_at: string
  completed_at: string | null
  events: AutoDispatchEvent[]
}

export interface ManualWorkorderPrefill {
  source_site_id?: string
  target_site_id?: string
  planned_quantity?: number
  reason?: string
}

export interface ManualOperator {
  id: string
  username: string
  display_name: string
  capacity: number
}

export interface ManualWorkorderOptions {
  sites: Site[]
  routes: UnknownRecord[]
  operators: ManualOperator[]
}

export interface WorkorderResponse {
  workorder: WorkOrder
  inventory_changed?: boolean
  correlation_id?: string
}
