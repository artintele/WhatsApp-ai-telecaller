// Response shapes mirror the operator API read-models (app/api/schemas.py).
// Secret-free by contract.

export type Role = "owner" | "admin" | "agent";

export interface Operator {
  username: string;
  role: string;
}

// Team member = console account (login + RBAC role) + sales rep (rotation inputs).
// password_hash is never sent to the client.
export interface TeamMemberAccount {
  id: string;
  username: string;
  name: string;
  role: Role;
  email: string | null;
  vertical: string | null;
  skills: string[];
  working_hours: { start_hour?: number; end_hour?: number; days?: number[] };
  timezone: string | null;
  weight: number;
  max_open_leads: number; // 0 = unlimited
  is_available: boolean;
  is_active: boolean;
}

export interface InviteMemberBody {
  username: string;
  name: string;
  password: string;
  role: Role;
  email?: string | null;
  vertical?: string | null;
  timezone?: string | null;
  max_open_leads?: number;
  working_hours?: { start_hour?: number; end_hour?: number; days?: number[] };
}

export type UpdateMemberBody = Partial<
  Pick<
    TeamMemberAccount,
    "name" | "role" | "email" | "vertical" | "skills" | "working_hours" | "timezone" | "weight" | "max_open_leads" | "is_available" | "is_active"
  >
>;

// Smart Trigger: a When→Then automation. `params` holds the action's argument
// (e.g. {sequence_key} for start_sequence, {stage} for move_stage).
export interface Automation {
  id: string;
  name: string;
  when: string;
  then: string;
  params: Record<string, string>;
  enabled: boolean;
}

export interface AutomationMeta {
  triggers: string[];
  actions: string[];
  stages: string[];
  sequences: { key: string; name: string }[];
  purposes: string[];
}

export interface AutomationBody {
  name: string;
  when: string;
  then: string;
  params: Record<string, string>;
}

export interface ScenarioPack {
  key: string;
  name: string;
  vertical: string;
  description: string;
  enabled: boolean;
}

export interface ConsentStatus {
  opted_in: boolean;
  unsubscribed: boolean;
  opted_in_at: string | null;
}

export interface ConversationSummary {
  id: string;
  contact_id: string;
  contact_label: string;
  vertical: string | null;
  state: string;
  window_open: boolean;
  window_expires_at: string | null;
  last_inbound_at: string | null;
  last_outbound_at: string | null;
  assigned_to: string | null;
  ai_enabled: boolean;
  stage: string;
  last_emotion: string | null;
  last_intent: string | null;
}

export const PIPELINE_STAGES = [
  "new_lead",
  "contacted",
  "demo_scheduled",
  "closed_won",
  "closed_lost",
  "ignored",
] as const;

export interface ContactSummary {
  id: string;
  contact_label: string;
  vertical: string | null;
  category: string | null;
  consent: ConsentStatus;
  last_emotion: string | null;
  last_intent: string | null;
  tags: string[];
}

export interface AudienceCategory {
  key: string;
  label: string;
  description: string;
  count: number;
}

export interface BuyIntentSignal {
  score: number;
  threshold: number;
  is_buy_intent: boolean;
}

export interface MessageOut {
  id: string;
  direction: string;
  type: string;
  body: string | null;
  status: string | null;
  sent_by: string | null;
  language: string | null;
  emotion: string | null;
  created_at: string | null;
  buy_intent?: BuyIntentSignal | null;
}

export interface BuyIntentConfig {
  org_id: string;
  threshold: number;
  default_threshold: number;
}

export interface BuyIntentScoreResult {
  score: number;
  threshold: number;
  is_buy_intent: boolean;
  emotion: string;
  intent: string;
  signals: string[];
}

export interface ConversationDetail extends ConversationSummary {
  contact: ContactSummary;
  messages: MessageOut[];
}

export interface ReplyResult {
  message: MessageOut;
  disposition: string;
  reason: string;
  blocked_by: string | null;
}

export interface EnrollmentOut {
  id: string;
  sequence_id: string;
  contact_id: string;
  contact_label: string | null;
  state: string;
  current_step: number;
  next_run_at: string | null;
  enrolled_at: string | null;
  completed_at: string | null;
}

export interface SequenceStep {
  index: number;
  offset_hours: number;
  has_text: boolean;
  text: string | null;
  template_name: string | null;
  template_language: string | null;
  anchor: string | null;
}

export interface SequenceDetail extends SequenceOut {
  steps: SequenceStep[];
}

export interface SequenceOut {
  id: string;
  key: string;
  name: string;
  vertical: string | null;
  category: string | null;
  description: string | null;
  is_active: boolean;
  steps_count: number;
  enrollments: { active: number; completed: number; cancelled: number; paused: number };
}

export interface StepInputBody {
  offset_hours: number;
  text?: string | null;
  template_name?: string | null;
  template_language?: string | null;
  anchor?: string | null;
}

export interface CreateSequenceBody {
  key?: string;
  name: string;
  vertical?: string | null;
  category?: string | null;
  description?: string | null;
  steps: StepInputBody[];
}

export interface EnrollCategoryResult {
  sequence_id: string;
  category: string;
  enrolled: number;
  skipped: number;
}

export interface StepMedia {
  type: string; // 'reel' | 'brochure' | 'image' | 'video' | 'link'
  title?: string | null;
  url?: string | null;
  caption?: string | null;
  content_id?: string | null;
}

export interface ContentAsset {
  id: string;
  kind: string; // 'reel' | 'brochure' | 'image' | 'video' | 'link'
  title: string;
  url: string;
  thumbnail_url: string | null;
  caption: string | null;
  source: string;
  external_id: string | null;
  tags: string[];
}

export interface CreateContentBody {
  kind: string;
  title: string;
  url: string;
  thumbnail_url?: string | null;
  caption?: string | null;
  tags?: string[];
}

export interface ImportContentResult {
  source: string;
  imported: number;
  skipped: number;
  provider: string;
}

export interface PlaybookStep {
  offset_hours: number;
  anchor: boolean;
  text?: string | null;
  template_name?: string | null;
  template_language?: string | null;
  media?: StepMedia | null;
}

export interface PlaybookTrack {
  role: string;
  steps: PlaybookStep[];
}

export interface PlaybookOut {
  id: string;
  name: string;
  description: string | null;
  trigger_event: string;
  is_active: boolean;
  roles: string[];
  steps_count: number;
  runs_count: number;
}

export interface PlaybookDetail extends PlaybookOut {
  tracks: PlaybookTrack[];
}

export interface CreatePlaybookBody {
  name: string;
  description?: string | null;
  trigger_event: string;
  tracks: PlaybookTrack[];
}

export interface PlaybookDraft {
  name: string;
  description: string | null;
  trigger_event: string;
  tracks: PlaybookTrack[];
}

export interface TimelineItem {
  role: string;
  party_label: string | null;
  wa_id: string | null;
  step_index: number;
  offset_hours: number;
  anchored: boolean;
  send_at: string | null;
  channel: string;
  template_name: string | null;
  template_language: string | null;
  text: string | null;
  media?: StepMedia | null;
}

export interface PlaybookRunOut {
  id: string;
  playbook_id: string;
  trigger_event: string;
  anchor_at: string | null;
  created_at: string | null;
  parties: Record<string, { label?: string; wa_id?: string; contact_id?: string }>;
  timeline: TimelineItem[];
}

export interface PlaybookVocab {
  events: { key: string; label: string }[];
  roles: { key: string; label: string }[];
}

export interface PartyInputBody {
  role: string;
  label?: string | null;
  wa_id: string;
  contact_id?: string | null;
}

export interface BroadcastMedia {
  type: string; // 'none' | 'image' | 'document' | 'video' | 'link'
  url: string | null;
  filename: string | null;
  caption: string | null;
  link_url: string | null;
}

export interface BroadcastOut {
  id: string;
  name: string;
  vertical: string | null;
  category: string | null;
  status: string;
  total_recipients: number;
  sent: number;
  delivered: number;
  read: number;
  failed: number;
  media: BroadcastMedia;
  rates: { delivery: number; block: number; report: number; conversion: number };
  scheduled_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
}

export interface BroadcastDetail extends BroadcastOut {
  template_id: string | null;
  blocked: number;
  reported: number;
  converted: number;
  audience_label: string | null;
  segment: Record<string, unknown>;
  per_template: TemplateOut[];
}

export interface TemplateOut {
  id: string;
  name: string;
  language: string;
  category: string;
  status: string;
  quality_rating: string | null;
  block_rate: number;
  report_rate: number;
  sent: number;
  delivered: number;
}

export interface NumberOut {
  id: string;
  label: string | null;
  display_phone: string;
  waba_id: string | null;
  status: string;
  quality_rating: string;
  messaging_limit_tier: string | null;
  daily_send_cap: number | null;
  warmup: { state: string; started_at: string | null; cap: number | null };
  circuit_breaker: { state: string; reason: string | null };
}

export interface AnalyticsOverview {
  totals: { contacts: number; conversations_open: number; conversations_handoff: number };
  messaging: { sent: number; delivered: number; read: number; blocked: number; reported: number; converted: number };
  rates: { delivery: number; read: number; block: number; report: number; conversion: number };
  numbers: { active: number; warming: number; paused: number };
  generated_at: string;
}

export interface ProtectionEvent {
  kind: string;
  reason: string | null;
  ip: string | null;
  path: string | null;
  score: number | null;
  occurred_at: string | null;
}

export interface ProtectionAnalytics {
  summary: Record<string, number>;
  recent: ProtectionEvent[];
}

export interface ToolConfig {
  key: string;
  title: string;
  description: string;
  enabled: boolean;
  settings: Record<string, string>;
  external?: boolean;
}

export interface PipelineOverview {
  total: number;
  assigned: number;
  unassigned: number;
  in_pipeline: number;
  stages: Record<string, number>;
}

export interface WsEvent {
  type: "connected" | "message" | "conversation_update" | "number_update" | "broadcast_update" | "typing";
  payload: Record<string, unknown>;
}

// --- Phase 6: onboarding ingestion ---

export interface BusinessProfile {
  org_id?: string;
  name?: string | null;
  details?: string | null;
  policies?: string | null;
  hours?: Record<string, unknown>;
  locations?: Record<string, unknown>[];
  qualification_questions?: string[];
  ai_reply_delay_seconds?: number;
  role_mode?: string;            // receptionist | sales | marketing | owner
  sector?: string | null;
  cta?: string | null;
  opener?: string | null;
}

export interface SectorPack {
  key: string;
  name: string;
  role_mode: string;
  cta: string;
  keywords: string[];
  qualification_questions: string[];
  opener: string;
}

export interface Openers {
  business_name: string;
  channels: Record<string, string>;
  sector: string | null;
  sector_opener: string | null;
}

// One ingested source (pasted text, crawled URL, PDF, or image) and its status.
export interface OnboardingSource {
  id: string;
  kind: string; // text | url | pdf | image
  label: string;
  status: string; // pending | processing | ingested | failed
  chunks: number;
  detail: string | null;
}

export interface KnowledgeChunk {
  content: string;
  score: number;
  language: string | null;
  citation: { source: string | null; title: string | null; source_uri: string | null; chunk_index: number | null };
}

export interface KnowledgeFetchResult {
  query: string;
  org_id: string;
  chunks: KnowledgeChunk[];
}

// --- Phase 6: playground sandbox chat ---

export interface Citation {
  source: string;
  title: string | null;
  source_uri: string | null;
}

export interface PlaygroundReply {
  org_id: string;
  reply: string;
  grounded: boolean;
  sent: boolean; // always false — sandbox
  citations: Citation[];
}
