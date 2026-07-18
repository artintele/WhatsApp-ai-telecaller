import type {
  AnalyticsOverview,
  Automation,
  AutomationBody,
  AutomationMeta,
  BroadcastDetail,
  BroadcastOut,
  BuyIntentConfig,
  BuyIntentScoreResult,
  BusinessProfile,
  AudienceCategory,
  ContactSummary,
  ConversationDetail,
  ContentAsset,
  ConversationSummary,
  CreateContentBody,
  CreatePlaybookBody,
  EnrollCategoryResult,
  ImportContentResult,
  EnrollmentOut,
  InviteMemberBody,
  KnowledgeFetchResult,
  NumberOut,
  OnboardingSource,
  Openers,
  Operator,
  PartyInputBody,
  PipelineOverview,
  PlaybookDetail,
  PlaybookDraft,
  PlaybookOut,
  PlaybookRunOut,
  PlaybookVocab,
  PlaygroundReply,
  ProtectionAnalytics,
  ReplyResult,
  ScenarioPack,
  SectorPack,
  SequenceDetail,
  SequenceOut,
  TeamMemberAccount,
  TemplateOut,
  ToolConfig,
  UpdateMemberBody,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// Read the readable CSRF cookie set at login (double-submit pattern).
function csrfToken(): string {
  const m = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

const MUTATING = new Set(["POST", "PUT", "PATCH", "DELETE"]);

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? "GET").toUpperCase();
  // Echo the CSRF token on state-changing requests; the server checks it matches the cookie.
  const csrfHeader: Record<string, string> = MUTATING.has(method) ? { "X-CSRF-Token": csrfToken() } : {};
  const res = await fetch(path, {
    credentials: "include", // session cookie
    headers: { "Content-Type": "application/json", ...csrfHeader, ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* no body */
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export interface CreateBroadcastBody {
  name: string;
  vertical?: string | null;
  template_id: string;
  category?: string | null;
  segment?: Record<string, unknown>;
  media?: {
    type: string;
    url?: string | null;
    filename?: string | null;
    caption?: string | null;
    link_url?: string | null;
  };
  send_rate_per_minute?: number;
  scheduled_at?: string | null;
}

export interface CreateTemplateBody {
  name: string;
  language: string;
  category: string;
  body_text: string;
}

export interface CreateSequenceBody {
  key?: string;
  name: string;
  vertical?: string | null;
  category?: string | null;
  description?: string | null;
  steps: {
    offset_hours: number;
    text?: string | null;
    template_name?: string | null;
    template_language?: string | null;
    anchor?: string | null;
  }[];
}

// A composer reply can be a plain text, a media link, a hosted payment link, or a
// location share — all routed through the same anti-ban gate server-side.
export interface ReplyBody {
  text?: string;
  kind?: "text" | "media" | "payment_link" | "location";
  media_url?: string | null;
  amount?: number | null; // payment_link: minor units (e.g. paise)
  description?: string | null;
  location_label?: string | null;
}

// Strip an "data:<media>;base64," prefix if a FileReader result is passed whole.
function stripDataUrl(b64: string): string {
  const comma = b64.indexOf(",");
  return b64.startsWith("data:") && comma !== -1 ? b64.slice(comma + 1) : b64;
}

export const api = {
  // auth
  login: (username: string, password: string) =>
    req<void>("/api/auth/login", { method: "POST", body: JSON.stringify({ username, password }) }),
  logout: () => req<void>("/api/auth/logout", { method: "POST" }),
  me: () => req<Operator>("/api/auth/me"),

  // reads
  conversations: () => req<ConversationSummary[]>("/api/conversations"),
  conversation: (id: string) => req<ConversationDetail>(`/api/conversations/${id}`),
  contacts: (params?: { category?: string; vertical?: string; q?: string }) => {
    const qs = new URLSearchParams();
    if (params?.category) qs.set("category", params.category);
    if (params?.vertical) qs.set("vertical", params.vertical);
    if (params?.q) qs.set("q", params.q);
    const s = qs.toString();
    return req<ContactSummary[]>(`/api/contacts${s ? `?${s}` : ""}`);
  },
  audienceCategories: () => req<AudienceCategory[]>("/api/audience/categories"),
  updateContact: (id: string, body: { category?: string | null; tags?: string[] }) =>
    req<ContactSummary>(`/api/contacts/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  sequences: () => req<SequenceOut[]>("/api/sequences"),
  sequence: (id: string) => req<SequenceDetail>(`/api/sequences/${id}`),
  enrollments: (seqId: string, state?: string) =>
    req<EnrollmentOut[]>(`/api/sequences/${seqId}/enrollments${state ? `?state=${state}` : ""}`),
  broadcasts: () => req<BroadcastOut[]>("/api/broadcasts"),
  broadcast: (id: string) => req<BroadcastDetail>(`/api/broadcasts/${id}`),
  content: (params?: { kind?: string; tag?: string }) => {
    const qs = new URLSearchParams();
    if (params?.kind) qs.set("kind", params.kind);
    if (params?.tag) qs.set("tag", params.tag);
    const s = qs.toString();
    return req<ContentAsset[]>(`/api/content${s ? `?${s}` : ""}`);
  },
  createContent: (body: CreateContentBody) =>
    req<ContentAsset>("/api/content", { method: "POST", body: JSON.stringify(body) }),
  deleteContent: (id: string) => req<void>(`/api/content/${id}`, { method: "DELETE" }),
  importInstagram: (body?: { handle?: string; limit?: number }) =>
    req<ImportContentResult>("/api/content/import/instagram", { method: "POST", body: JSON.stringify(body ?? {}) }),
  playbooks: () => req<PlaybookOut[]>("/api/playbooks"),
  playbook: (id: string) => req<PlaybookDetail>(`/api/playbooks/${id}`),
  playbookVocab: () => req<PlaybookVocab>("/api/playbooks/vocab"),
  playbookRuns: (playbookId?: string) =>
    req<PlaybookRunOut[]>(`/api/playbook-runs${playbookId ? `?playbook_id=${playbookId}` : ""}`),
  createPlaybook: (body: CreatePlaybookBody) =>
    req<PlaybookOut>("/api/playbooks", { method: "POST", body: JSON.stringify(body) }),
  draftPlaybook: (brief: string, event?: string) =>
    req<PlaybookDraft>("/api/playbooks/draft", { method: "POST", body: JSON.stringify({ brief, event }) }),
  simulatePlaybook: (id: string, body: { anchor_at?: string | null; parties: PartyInputBody[] }) =>
    req<PlaybookRunOut>(`/api/playbooks/${id}/simulate`, { method: "POST", body: JSON.stringify(body) }),
  templates: () => req<TemplateOut[]>("/api/templates"),
  numbers: () => req<NumberOut[]>("/api/numbers"),
  analyticsOverview: () => req<AnalyticsOverview>("/api/analytics/overview"),
  pipelineOverview: () => req<PipelineOverview>("/api/analytics/pipeline"),
  protectionAnalytics: () => req<ProtectionAnalytics>("/api/analytics/protection"),
  tools: () => req<{ tools: ToolConfig[] }>("/api/tools"),
  updateTool: (key: string, body: { enabled?: boolean; settings?: Record<string, string> }) =>
    req<ToolConfig>(`/api/tools/${key}`, { method: "PUT", body: JSON.stringify(body) }),

  // onboarding (Phase 6)
  onboardingProfile: () => req<BusinessProfile>("/api/onboarding/profile"),
  saveOnboardingProfile: (body: BusinessProfile) =>
    req<BusinessProfile>("/api/onboarding/profile", { method: "PUT", body: JSON.stringify(body) }),
  sectors: () => req<SectorPack[]>("/api/onboarding/sectors"),
  applySector: (key: string) =>
    req<BusinessProfile>(`/api/onboarding/sectors/${key}/apply`, { method: "POST" }),
  openers: () => req<Openers>("/api/onboarding/openers"),
  onboardingSources: () =>
    req<{ org_id: string; sources: OnboardingSource[] }>("/api/onboarding/sources"),
  deleteSource: (id: string) => req<void>(`/api/onboarding/sources/${id}`, { method: "DELETE" }),
  knowledgeFetch: (query: string, topK = 4) =>
    req<KnowledgeFetchResult>("/api/knowledge/fetch", {
      method: "POST",
      body: JSON.stringify({ query, top_k: topK }),
    }),
  ingestText: (label: string, text: string) =>
    req<OnboardingSource>("/api/onboarding/ingest/text", {
      method: "POST",
      body: JSON.stringify({ label, text }),
    }),
  ingestUrl: (url: string) =>
    req<OnboardingSource>("/api/onboarding/ingest/url", { method: "POST", body: JSON.stringify({ url }) }),
  ingestPdf: (filename: string, contentB64: string) =>
    req<OnboardingSource>("/api/onboarding/ingest/pdf", {
      method: "POST",
      body: JSON.stringify({ filename, content_b64: stripDataUrl(contentB64) }),
    }),
  ingestImage: (filename: string, contentB64: string, mediaType: string) =>
    req<OnboardingSource>("/api/onboarding/ingest/image", {
      method: "POST",
      body: JSON.stringify({ filename, content_b64: stripDataUrl(contentB64), media_type: mediaType }),
    }),

  // playground sandbox chat (Phase 6) — history gives the agent conversation memory
  playgroundChat: (text: string, history: { role: string; content: string }[] = []) =>
    req<PlaygroundReply>("/api/playground/chat", {
      method: "POST",
      body: JSON.stringify({ text, history }),
    }),

  // buy-intent tuning (Phase 6; PUT is admin-only server-side)
  buyIntentConfig: () => req<BuyIntentConfig>("/api/buy-intent/config"),
  saveBuyIntentThreshold: (threshold: number) =>
    req<BuyIntentConfig>("/api/buy-intent/config", { method: "PUT", body: JSON.stringify({ threshold }) }),
  buyIntentScore: (text: string) =>
    req<BuyIntentScoreResult>("/api/buy-intent/score", { method: "POST", body: JSON.stringify({ text }) }),

  // team management (Phase 6; mutations are admin-only server-side)
  teamMembers: () => req<TeamMemberAccount[]>("/api/team/members"),
  inviteMember: (body: InviteMemberBody) =>
    req<TeamMemberAccount>("/api/team/members", { method: "POST", body: JSON.stringify(body) }),
  updateMember: (id: string, body: UpdateMemberBody) =>
    req<TeamMemberAccount>(`/api/team/members/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteMember: (id: string) => req<void>(`/api/team/members/${id}`, { method: "DELETE" }),

  // smart triggers (When→Then automations; mutations are admin-only server-side)
  automations: () => req<Automation[]>("/api/automations"),
  automationsMeta: () => req<AutomationMeta>("/api/automations/meta"),
  createAutomation: (body: AutomationBody) =>
    req<Automation>("/api/automations", { method: "POST", body: JSON.stringify(body) }),
  toggleAutomation: (id: string, enabled: boolean) =>
    req<Automation>(`/api/automations/${id}/toggle`, { method: "POST", body: JSON.stringify({ enabled }) }),
  deleteAutomation: (id: string) => req<void>(`/api/automations/${id}`, { method: "DELETE" }),
  scenarioPacks: () => req<ScenarioPack[]>("/api/scenario-packs"),
  enableScenarioPack: (key: string) =>
    req<{ pack: string; enabled: boolean }>(`/api/scenario-packs/${key}/enable`, { method: "POST" }),

  // mutations
  takeover: (id: string) => req<ConversationDetail>(`/api/conversations/${id}/takeover`, { method: "POST" }),
  reply: (id: string, body: ReplyBody) =>
    req<ReplyResult>(`/api/conversations/${id}/reply`, { method: "POST", body: JSON.stringify(body) }),
  setAi: (id: string, enabled: boolean) =>
    req<ConversationDetail>(`/api/conversations/${id}/ai`, { method: "POST", body: JSON.stringify({ enabled }) }),
  handback: (id: string) =>
    req<ConversationDetail>(`/api/conversations/${id}/handback`, { method: "POST" }),
  setStage: (id: string, stage: string) =>
    req<ConversationDetail>(`/api/conversations/${id}/stage`, { method: "POST", body: JSON.stringify({ stage }) }),
  assignMember: (id: string, member: string | null) =>
    req<ConversationDetail>(`/api/conversations/${id}/assign`, { method: "POST", body: JSON.stringify({ member }) }),
  createLead: (body: { name: string; phone: string; vertical?: string | null }) =>
    req<ConversationDetail>("/api/leads", { method: "POST", body: JSON.stringify(body) }),
  importLeads: (rows: { name: string; phone: string }[]) =>
    req<{ created: number }>("/api/leads/import", { method: "POST", body: JSON.stringify({ rows }) }),
  typing: (id: string, state: "on" | "off") =>
    req<void>(`/api/conversations/${id}/typing`, { method: "POST", body: JSON.stringify({ state }) }),
  pauseNumber: (id: string) => req<NumberOut>(`/api/numbers/${id}/pause`, { method: "POST" }),
  resumeNumber: (id: string) => req<NumberOut>(`/api/numbers/${id}/resume`, { method: "POST" }),
  pauseBroadcast: (id: string) => req<BroadcastOut>(`/api/broadcasts/${id}/pause`, { method: "POST" }),
  stopEnrollment: (id: string) => req<EnrollmentOut>(`/api/enrollments/${id}/stop`, { method: "POST" }),
  createBroadcast: (body: CreateBroadcastBody) =>
    req<BroadcastOut>("/api/broadcasts", { method: "POST", body: JSON.stringify(body) }),
  createSequence: (body: CreateSequenceBody) =>
    req<SequenceOut>("/api/sequences", { method: "POST", body: JSON.stringify(body) }),
  enrollCategory: (seqId: string, category: string) =>
    req<EnrollCategoryResult>(
      `/api/sequences/${seqId}/enroll-category?category=${encodeURIComponent(category)}`,
      { method: "POST" },
    ),
  createTemplate: (body: CreateTemplateBody) =>
    req<TemplateOut>("/api/templates", { method: "POST", body: JSON.stringify(body) }),

  // MOCK simulators (dev/demo)
  simInbound: (convId: string, text: string) =>
    req(`/api/mock/conversations/${convId}/inbound`, { method: "POST", body: JSON.stringify({ text }) }),
  simQualityDip: (numId: string) => req<NumberOut>(`/api/mock/numbers/${numId}/quality-dip`, { method: "POST" }),
  simBlockSpike: (bId: string) => req<BroadcastOut>(`/api/mock/broadcasts/${bId}/block-spike`, { method: "POST" }),
};
