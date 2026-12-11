export const WORKSPACE_ID = "00000000-0000-4000-8000-000000000001";
export const AGENT_ID = "00000000-0000-4000-8000-000000000101";

export interface Conversation {
  conversation_id: string;
  workspace_id: string;
  agent_id: string;
  title: string | null;
  created_at: string;
}

export interface Message {
  message_id: string;
  conversation_id: string;
  role: "USER" | "ASSISTANT";
  status: string;
  content: string | null;
  created_at: string;
  completed_at?: string | null;
  error?: { code?: string; message?: string } | null;
}

export interface Attachment {
  attachment_id: string;
  filename: string;
  media_type: string;
  content_chars: number;
  created_at?: string;
}

export interface Lineage {
  parent: Conversation | null;
  children: Conversation[];
}

export interface Evidence {
  generated_at: string;
  trace_id: string;
  panel_id: number;
  panel_title: string;
  panel_description: string;
  panel_observation?: string;
  trace_observation?: string;
  dashboard_uid?: string;
  dashboard_url?: string;
  trace_explore_url?: string;
  from_ms: number;
  to_ms: number;
  metrics_url: string;
  trace_url: string;
}

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) {
    let detail = await response.text();
    try {
      const problem = JSON.parse(detail) as { detail?: string; title?: string };
      detail = problem.detail || problem.title || detail;
    } catch {
      // keep raw text
    }
    throw new Error(detail || `${response.status}`);
  }
  return response.json() as Promise<T>;
}

function jsonHeaders(idempotent = false): HeadersInit {
  return {
    "Content-Type": "application/json",
    ...(idempotent ? { "Idempotency-Key": crypto.randomUUID() } : {}),
  };
}

export const api = {
  listConversations(params: { trash: boolean; q: string; pageToken: string | null }) {
    const query = new URLSearchParams({ workspace_id: WORKSPACE_ID, limit: "20" });
    if (params.trash) query.set("trash", "true");
    if (params.q.trim()) query.set("q", params.q.trim());
    if (params.pageToken) query.set("page_token", params.pageToken);
    return request<{ items: Conversation[]; next_page_token: string | null }>(`/v1/conversations?${query}`);
  },
  createConversation(title?: string) {
    return request<Conversation>("/v1/conversations", {
      method: "POST",
      headers: jsonHeaders(true),
      body: JSON.stringify({ workspace_id: WORKSPACE_ID, agent_id: AGENT_ID, ...(title ? { title } : {}) }),
    });
  },
  deleteConversation(id: string) {
    return request<void>(`/v1/conversations/${id}`, { method: "DELETE" });
  },
  restoreConversation(id: string) {
    return request<void>(`/v1/conversations/${id}/restore`, { method: "POST" });
  },
  messages(id: string) {
    return request<{ items: Message[] }>(`/v1/conversations/${id}/messages?page_size=100`);
  },
  sendMessage(id: string, content: string, signal?: AbortSignal) {
    return request<{ assistant_message: Message }>(`/v1/conversations/${id}/messages`, {
      method: "POST",
      headers: jsonHeaders(true),
      body: JSON.stringify({ content }),
      signal,
    });
  },
  lineage(id: string) {
    return request<Lineage>(`/v1/conversations/${id}/lineage`);
  },
  fork(id: string, messageId: string) {
    return request<Conversation>(`/v1/conversations/${id}/fork`, {
      method: "POST",
      headers: jsonHeaders(),
      body: JSON.stringify({ through_message_id: messageId }),
    });
  },
  attachments(id: string) {
    return request<{ items: Attachment[] }>(`/v1/conversations/${id}/attachments`);
  },
  searchAttachments(id: string, q: string) {
    return request<{ items: Array<{ filename: string; snippet: string }> }>(
      `/v1/conversations/${id}/attachments/search?q=${encodeURIComponent(q)}&limit=5`,
    );
  },
  attachment(id: string, attachmentId: string) {
    return request<{ filename: string; content: string }>(`/v1/conversations/${id}/attachments/${attachmentId}`);
  },
  uploadAttachment(id: string, file: File) {
    return file.text().then((content) => {
      if (content.length > 4000) throw new Error("첨부는 4,000자 이하만 가능합니다");
      if (!content.trim()) throw new Error("빈 파일은 첨부할 수 없습니다");
      const media_type = file.name.toLowerCase().endsWith(".md") ? "text/markdown" : "text/plain";
      return request<void>(`/v1/conversations/${id}/attachments`, {
        method: "POST",
        headers: jsonHeaders(),
        body: JSON.stringify({ filename: file.name, media_type, content }),
      });
    });
  },
  deleteAttachment(id: string, attachmentId: string) {
    return request<void>(`/v1/conversations/${id}/attachments/${attachmentId}`, { method: "DELETE" });
  },
  exportConversation(id: string) {
    return request<unknown>(`/v1/conversations/${id}/export`);
  },
  importConversation(document: Record<string, unknown>) {
    return request<Conversation>("/v1/conversations/import", {
      method: "POST",
      headers: jsonHeaders(),
      body: JSON.stringify(document),
    });
  },
  latestEvidence(from?: string, to?: string) {
    const query = new URLSearchParams();
    if (from) query.set("from", from);
    if (to) query.set("to", to);
    return request<Evidence>(`/v1/evidence/latest?${query}`);
  },
};

export function evidenceSrc(url?: string): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url, window.location.origin);
    const marker = parsed.pathname.indexOf("/v1/evidence/");
    return marker >= 0 ? parsed.pathname.slice(marker) : null;
  } catch {
    return null;
  }
}

export const MESSAGE_MAX_CHARS = 8000;
const TITLE_MAX_CHARS = 40;

/** 첫 메시지의 첫 줄을 대화 제목으로 사용. 서버는 생성 시점에만 제목을 받는다. */
export function titleFrom(content: string): string {
  const line = content.trim().split(/\r?\n/, 1)[0].replace(/\s+/g, " ");
  return line.length > TITLE_MAX_CHARS ? `${line.slice(0, TITLE_MAX_CHARS - 1)}…` : line;
}

export function formatDateTime(value: string | number): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("ko-KR", { dateStyle: "medium", timeStyle: "medium" });
}

export function formatLocal(epochMs: number): string {
  const date = new Date(epochMs);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
