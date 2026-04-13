export interface KpiCard {
  label: string;
  value: string;
  subtitle?: string | null;
  link_target?: string | null;
}

export interface HeartbeatStatus {
  service: string;
  status: string;
  last_seen_at: string;
  stale: boolean;
  fresh_for_seconds: number;
  payload: Record<string, unknown>;
}

export interface OverviewData {
  portfolio: PortfolioSnapshot;
  heartbeats: HeartbeatStatus[];
  last_news_at: string | null;
  kpis: KpiCard[];
}

export interface PortfolioSnapshot {
  timestamp: string | null;
  cash: number;
  equity: number;
  realized_pnl: number;
  unrealized_pnl: number;
  day_pnl: number;
  open_positions: number;
  gross_exposure: number;
  net_exposure: number;
  payload: Record<string, unknown>;
}

export interface WatchlistRow {
  symbol: string;
  generated_at: string | null;
  technical_score: number | null;
  sentiment_score: number | null;
  sector: string | null;
  last_price: number | null;
  position_qty: number;
  last_brief_id: string | null;
  last_debate_id: string | null;
  last_event_type: string | null;
  freshness_state: string;
  trigger_state: string | null;
  halted_reason: string | null;
  signals_link: string | null;
  news_link: string | null;
  lineage_link: string | null;
  timeline_link: string | null;
  debate_link: string | null;
  payload: Record<string, unknown>;
}

export interface SignalSnapshot {
  symbol: string;
  generated_at: string;
  technical: Record<string, unknown> | null;
  sentiment: Record<string, unknown> | null;
  fundamentals: Record<string, unknown> | null;
  last_brief_id: string | null;
  last_debate_id: string | null;
  trigger_state: string | null;
  payload: Record<string, unknown>;
}

export interface SignalDetails {
  symbol: string;
  snapshots: SignalSnapshot[];
}

export interface Position {
  symbol: string;
  side: string;
  quantity: number;
  average_price: number;
  last_price: number | null;
  unrealized_pnl: number;
  market_value: number;
  exposure_share: number;
  age_minutes: number | null;
  stop_loss?: number | null;
  target?: number | null;
  [key: string]: unknown;
}

export interface PortfolioData {
  current: PortfolioSnapshot;
  positions: Position[];
  paper_transactions: PaperTransaction[];
  snapshots: PortfolioSnapshot[];
}

export interface PaperTransaction {
  id: string;
  timestamp: string;
  symbol: string;
  side: string;
  transaction_type: string;
  quantity: number;
  price: number;
  gross_value: number;
  brokerage: number;
  fees: number;
  charges: number;
  net_cash_effect: number;
  cash_after: number | null;
  status: string;
  mode: string;
  debate_id: string | null;
  reason: string | null;
  reason_source: string | null;
}

export interface DebateSummary {
  debate_id: string;
  symbol: string;
  created_at: string;
  decision_action: string | null;
  confidence: number | null;
  reasoning: string | null;
  transcript_count: number;
  payload: Record<string, unknown>;
}

export interface DebateDetail {
  summary: DebateSummary;
  payload: Record<string, unknown>;
  tool_calls: Record<string, unknown>[];
}

export interface SystemEvent {
  id: string;
  source: string;
  event_type: string;
  level: string;
  symbol: string | null;
  debate_id: string | null;
  trade_id: string | null;
  created_at: string;
  payload: Record<string, unknown>;
}

export interface FlowEvent {
  time: string | null;
  event_type: string;
  level: string | null;
  symbol: string | null;
  debate_id: string | null;
  trade_id: string | null;
  summary: string;
}

export interface LineageFlowHeadline {
  headline_id: string | null;
  title: string | null;
  source: string | null;
  fetched_at: string | null;
  symbol: string | null;
  tickers: string[];
  event_type: string | null;
  direction: string | null;
  time_sensitivity: string | null;
}

export interface LineageFlowTrigger {
  event_id: string | null;
  kind: string | null;
  headline_id: string | null;
  triggered_at: string | null;
  symbol: string | null;
  details: Record<string, unknown>;
  status?: string | null;
  reason?: string | null;
}

export interface LineageFlowDebate {
  debate_id: string | null;
  started_at: string | null;
  completed_at: string | null;
  triggered_by: string | null;
  transcript_count: number;
  tool_call_count: number;
}

export interface LineageFlowDecision {
  action: string | null;
  quantity: number | null;
  entry_price: number | null;
  stop_loss: number | null;
  target: number | null;
  confidence: number | null;
  reasoning: string | null;
  planned_notional: number | null;
}

export interface LineageFlowExecution {
  status: string;
  reason: string;
  trade_count: number;
  trade_id: string | null;
  entry_trade: Record<string, unknown> | null;
  latest_trade: Record<string, unknown> | null;
  entry_notional: number | null;
  latest_notional: number | null;
  remaining_quantity: number;
  veto: Record<string, unknown> | null;
  entry_fill_price: number | null;
  entry_fill_qty: number | null;
  latest_fill_price: number | null;
  latest_fill_qty: number | null;
}

export interface LineageFlow {
  headline: LineageFlowHeadline;
  trigger: LineageFlowTrigger | null;
  debate: LineageFlowDebate | null;
  decision: LineageFlowDecision | null;
  execution: LineageFlowExecution;
}

export interface NewsItem {
  headline: Record<string, unknown>;
  brief: Record<string, unknown> | null;
  analysis_runs: AnalysisRun[];
  status: string;
  status_reason: string;
  matched_symbols: string[];
}

export interface NewsSourceStatus {
  source: string;
  kind: string;
  service: string | null;
  status: string;
  stale: boolean;
  check_interval_seconds: number;
  last_checked_at: string | null;
  next_check_at: string | null;
  last_successful_ingest_at: string | null;
  headline_count: number;
  message: string | null;
  payload: Record<string, unknown>;
}

export interface AnalysisRun {
  id: string;
  headline_id: string;
  stage: string;
  model: string;
  status: string;
  created_at: string;
  latency_ms: number | null;
  input_payload: Record<string, unknown>;
  output_payload: Record<string, unknown>;
}

export interface ToolMetric {
  name: string;
  calls: number;
  error_count: number;
  cache_hits: number;
  avg_duration_ms: number;
  providers: string[];
}

export interface HealthData {
  heartbeats: HeartbeatStatus[];
  alerts: SystemEvent[];
  errors: SystemEvent[];
  fallbacks: SystemEvent[];
  last_successful_news_ingest: string | null;
  last_successful_debate: { debate_id: string; created_at: string } | null;
}

export interface LineageData {
  symbol: string | null;
  headline_id: string | null;
  debate_id: string | null;
  trade_id: string | null;
  raw_headline: Record<string, unknown> | null;
  brief: Record<string, unknown> | null;
  trigger_event: SystemEvent | null;
  analysis_runs: AnalysisRun[];
  signal_snapshots: SignalSnapshot[];
  debate: Record<string, unknown> | null;
  tool_calls: Record<string, unknown>[];
  trades: Record<string, unknown>[];
  events: SystemEvent[];
  flow: LineageFlow;
  flow_events: FlowEvent[];
}
