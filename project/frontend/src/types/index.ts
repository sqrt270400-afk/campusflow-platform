      export type Identifier = string | number
export type Role = 'ADM' | 'DISP' | 'AI' | 'OPS' | 'ACC' | 'RO'
export type SourceLabel = 'REAL' | 'SIMULATED' | 'REPLAY' | string
export type UnknownRecord = Record<string, unknown>

export interface User extends UnknownRecord {
  id: Identifier
  username: string
  role: Role | string
  name?: string
  display_name?: string
  environment_kind?: string
}

export interface AuthResponse extends UnknownRecord {
  access_token?: string
  user: User
}

export interface Site extends UnknownRecord {
  id: Identifier
  name?: string
  site_name?: string
  x?: number | string
  y?: number | string
  capacity?: number | string
  inventory?: number | string
  operational_inventory?: number | string
  current_inventory?: number | string
  ai_count?: number | string
  ai_observed_count?: number | string | null
  ai_observed_at?: string | null
  ai_source_label?: SourceLabel | null
  ai_quality_status?: string | null
  current_quantity?: number | string | null
  safety_stock?: number | string | null
  risk_level?: string
  risk?: string | UnknownRecord
  source_label?: SourceLabel
  quality?: string | UnknownRecord
  updated_at?: string
  last_valid_at?: string
  forecasts?: ForecastPoint[]
}

export interface DashboardSummary extends UnknownRecord {
  total_inventory?: number | string
  total_capacity?: number | string
  risk_sites?: number | string
  pending_workorders?: number | string
}

export interface Suggestion extends UnknownRecord {
  id: Identifier
  status?: string
  source_site_id?: Identifier
  target_site_id?: Identifier
  from_site_id?: Identifier
  to_site_id?: Identifier
  quantity?: number | string
  reason?: string
  parameter_version?: string
  source_label?: SourceLabel
  constraints?: unknown[] | UnknownRecord
  constraint_checks?: unknown[] | UnknownRecord
  input_snapshot?: UnknownRecord
}

export interface WorkOrder extends UnknownRecord {
  id: Identifier
  status?: string
  title?: string
  order_no?: string
  source_site_id?: Identifier
  target_site_id?: Identifier
  from_site_id?: Identifier
  to_site_id?: Identifier
  quantity?: number | string
  planned_quantity?: number | string
  actual_quantity?: number | string
  assignee_id?: Identifier
  assignee_name?: string
  source_label?: SourceLabel
  created_at?: string
  updated_at?: string
}

export interface DashboardData extends UnknownRecord {
  sites: Site[]
  summary: DashboardSummary
  suggestions: Suggestion[]
  workorders: WorkOrder[]
  events: UnknownRecord[]
  routes?: UnknownRecord[]
  generated_at?: string
  updated_at?: string
  workorder_status_counts?: Record<string, number>
}

export interface ForecastPoint extends UnknownRecord {
  id?: Identifier
  site_id?: Identifier
  horizon?: number | string
  horizon_minutes?: number | string
  window_minutes?: number | string
  predicted_inventory?: number | string | null
  projected_quantity?: number | string | null
  forecast_inventory?: number | string
  estimated_inventory?: number | string
  net_inflow?: number | string
  net_outflow?: number | string
  target_time?: string
  generated_at?: string
  source_label?: SourceLabel
  status?: string
  quality?: string | UnknownRecord
}

export interface Observation extends UnknownRecord {
  id: Identifier
  site_id?: Identifier
  raw_count?: number | string
  original_count?: number | string
  observed_count?: number | string
  corrected_count?: number | string
  calibrated_count?: number | string
  processing_method?: string
  method?: string
  source_label?: SourceLabel
  confidence?: number | string
  quality?: string | UnknownRecord
  observed_at?: string
  created_at?: string
}

export interface SimulationCase extends UnknownRecord {
  id: Identifier
  case_id?: Identifier
  name?: string
  title?: string
  description?: string
  version?: string
  speed?: number | string
  seed?: number | string
  source_label?: SourceLabel
  expected_assertions?: unknown[]
}

export interface ReportData extends UnknownRecord {
  rows?: UnknownRecord[]
  items?: UnknownRecord[]
  groups?: UnknownRecord[]
  reports?: UnknownRecord[]
  summary?: UnknownRecord
  sources?: UnknownRecord[]
}

export interface OperationsData extends UnknownRecord {
  metrics?: UnknownRecord[] | UnknownRecord
  monitors?: UnknownRecord[] | UnknownRecord
  logs?: UnknownRecord[]
  audits?: UnknownRecord[]
  audit_logs?: UnknownRecord[]
  technical_logs?: UnknownRecord[]
  business_logs?: UnknownRecord[]
  updated_at?: string
}
