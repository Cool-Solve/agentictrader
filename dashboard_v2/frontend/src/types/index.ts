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

export interface UpstoxConnectionStatus {
  status: string;
  connected: boolean;
  stale: boolean;
  last_checked_at: string | null;
  fresh_for_seconds: number;
  auth_source: string | null;
  transport: string | null;
  endpoint: string | null;
  failure_kind: string | null;
  message: string | null;
  payload: Record<string, unknown>;
}

export interface UpstoxAuthorizeResponse {
  authorize_url: string;
  state: string;
  token_file_path: string;
}

export interface UpstoxTokenExchangeResponse {
  ok: boolean;
  token_path: string;
  token_verified: boolean;
  verified_user_id: string | null;
  auth_source: string;
  event_id: string;
  message: string;
}

export interface MarketSessionStatus {
  status: 'open' | 'pre_open' | 'post_close' | 'weekend' | 'holiday' | 'unknown';
  as_of: string;
  is_open: boolean;
  trading_day: boolean;
  reason: string;
  next_regular_open: string;
  holiday_name: string | null;
  provider: string | null;
}

export interface PendingAfterOpenItem {
  id: string;
  symbol: string;
  trigger_kind: string | null;
  headline_id: string | null;
  debate_id: string | null;
  next_check_at: string | null;
  created_at: string;
  attempt_count: number;
  status: string;
  reason: string | null;
  note: string | null;
  market_session_status: string | null;
  market_session_holiday: string | null;
}

export interface OverviewData {
  portfolio: PortfolioSnapshot;
  heartbeats: HeartbeatStatus[];
  last_news_at: string | null;
  kpis: KpiCard[];
  market_session: MarketSessionStatus;
  pending_after_open: PendingAfterOpenItem[];
}

export interface ControlSettings {
  debate_daily_limit: number;
  source: 'default' | 'override';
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
  pending_action_id: string | null;
  pending_action_status: string | null;
  pending_action_mode: string | null;
  next_check_at: string | null;
  monitor_plan_id: string | null;
  monitor_status: string | null;
  monitor_objective: string | null;
  monitor_next_check_at: string | null;
  monitor_expires_at: string | null;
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
  exit_policy?: string;
  time_exit_minutes?: number | null;
  time_exit_remaining_minutes?: number | null;
  active_trailing_stop?: number | null;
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
  decision_label: string | null;
  execution_status?: string | null;
  execution_reason?: string | null;
  confidence: number | null;
  reasoning: string | null;
  transcript_count: number;
  payload: Record<string, unknown>;
}

export interface DebatePageData {
  items: DebateSummary[];
  page: number;
  page_size: number;
  total_count: number;
  total_pages: number;
  has_prev: boolean;
  has_next: boolean;
}

export interface AnalystCaseView {
  thesis: string;
  confidence: number;
  key_points: string[];
}

export interface ResearchSummaryView {
  summary: string;
  catalysts: string[];
  watchouts: string[];
}

export interface RiskVerdictView {
  allowed: boolean;
  summary: string;
  reasons: string[];
  flagged_correlations: string[];
  portfolio_risk_pct: number | null;
  suggested_size_pct: number | null;
}

export interface TradeDecisionView {
  action: string;
  symbol: string;
  quantity: number;
  entry_price: number;
  stop_loss: number;
  target: number;
  confidence: number;
  reasoning: string;
  dissenting_view?: string;
  exit_policy?: string;
  time_exit_minutes?: number | null;
  monitor_plan?: Record<string, unknown> | null;
}

export interface DebateTurnView {
  node: string;
  message: string;
  tool_names?: string[];
  timestamp?: string;
  model?: string;
}

export interface DebatePayloadView {
  status?: string;
  failure_reason?: string | null;
  bull_case?: string | null;
  bear_case?: string | null;
  researcher_notes?: string | null;
  risk_verdict?: RiskVerdictView | null;
  decision?: TradeDecisionView | null;
  transcript?: DebateTurnView[];
  [key: string]: unknown;
}

export interface DebateDetail {
  summary: DebateSummary;
  payload: DebatePayloadView;
  tool_calls: Record<string, unknown>[];
}

export interface ManualDebateRun {
  request_id: string;
  symbol: string;
  requested_at: string;
  updated_at: string;
  status: string;
  execution_status?: string | null;
  execution_reason?: string | null;
  debate_id: string | null;
  decision_action: string | null;
  decision_label: string | null;
  confidence: number | null;
  reasoning: string | null;
  transcript_count: number;
  note: string | null;
  payload: Record<string, unknown>;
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
  display_action: string | null;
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

export interface NewsTriggerSummary {
  id: string;
  kind: string | null;
  symbol: string | null;
  created_at: string;
  cluster_size?: number;
  cluster_headline_ids?: string[];
}

export interface NewsDebateSummary {
  debate_id: string;
  symbol: string | null;
  created_at: string;
  decision_action: string | null;
  decision_label: string | null;
  confidence: number | null;
}

export interface NewsExecutionSummary {
  trade_id: string | null;
  status: string;
  side?: string | null;
  quantity?: number | null;
  price?: number | null;
  executed_at: string | null;
  mode?: string | null;
}

export interface NewsItem {
  headline: Record<string, unknown>;
  brief: Record<string, unknown> | null;
  analysis_runs: AnalysisRun[];
  status: string;
  status_reason: string;
  matched_symbols: string[];
  trigger?: NewsTriggerSummary | null;
  debate?: NewsDebateSummary | null;
  execution?: NewsExecutionSummary | null;
}

export interface NewsPageData {
  items: NewsItem[];
  page: number;
  page_size: number | null;
  total_count: number;
  total_pages: number;
  has_prev: boolean;
  has_next: boolean;
  showing_all: boolean;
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
  filtered_count: number;
  actioned_count: number;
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
  upstox_connection: UpstoxConnectionStatus;
  alerts: SystemEvent[];
  errors: SystemEvent[];
  fallbacks: SystemEvent[];
  last_successful_news_ingest: string | null;
  last_successful_debate: { debate_id: string; created_at: string } | null;
}

export interface NewsBackfillGap {
  created_at: string;
  source: string | null;
  gap_seconds: number | null;
  inserted: number | null;
  strategy: string | null;
  error: string | null;
}

export interface NewsBackfillGapsData {
  gaps: NewsBackfillGap[];
  days: number;
}

export interface Quote {
  symbol: string;
  last_price: number | null;
  previous_close: number | null;
  day_change: number | null;
  day_change_pct: number | null;
  day_high: number | null;
  day_low: number | null;
  volume: number | null;
  timestamp: string;
  source: 'upstox_live' | 'snapshot' | 'stale_cache' | 'missing';
}

export interface QuotesResponse {
  quotes: Quote[];
  market_open: boolean;
  fetched_at: string;
}

export interface ToolCacheEntry {
  tool: string;
  payload: unknown;
  cached_at: string | null;
  ttl_seconds: number | null;
  stale: boolean;
  source: string;
}

export interface StockLatestDebate {
  id: string;
  symbol: string;
  created_at: string;
  decision: Record<string, unknown> | null;
  reasoning: string | null;
  tool_calls: Record<string, unknown>[];
}

export interface StockDetail {
  symbol: string;
  fetched_at: string;
  quote: Quote | null;
  signal: SignalDetails;
  position: Position | null;
  news: NewsItem[];
  latest_debate: StockLatestDebate | null;
  tools: Record<string, ToolCacheEntry>;
  refresh_hints: Record<string, string>;
}

export interface Candle {
  t: string;
  o: number;
  h: number;
  l: number;
  c: number;
  v: number;
}

export interface CandlesResponse {
  symbol: string;
  interval: string;
  candles: Candle[];
}

export type TimeframePreset = {
  id: string;
  label: string;
  interval: string;
  lookback: number;
  days: number;
};

export interface PendingQueueItem {
  id: string;
  symbol: string;
  action_mode: string;
  trigger_kind: string | null;
  headline_id: string | null;
  debate_id: string | null;
  trade_id: string | null;
  next_check_at: string | null;
  attempt_count: number;
  status: string;
  last_error: string | null;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
  reason: string | null;
  note: string | null;
  queue_reason: string | null;
}

export interface PendingQueueData {
  unresolved: PendingQueueItem[];
  resolved: PendingQueueItem[];
  unresolved_count: number;
  resolved_count: number;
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
