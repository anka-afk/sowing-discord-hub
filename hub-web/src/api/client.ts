import type {
  AdminAuditPage,
  AuditAction,
  AdminLoginResponse,
  AdminQueueItem,
  AdminQueueResponse,
  AdminReviewRequest,
  AdminReviewResponse,
  AdminStatsResponse,
  AdminTakedownResponse,
  CrowdDecision,
  CrowdMember,
  CrowdSubmission,
  CrowdProfile,
  CrowdTask,
  FeedResponse,
  HubMetaResponse,
  LeaderboardPeriod,
  LeaderboardResponse,
  MediaUploadResponse,
  MemeItem,
  NsfwLevel,
  SubmissionCreateRequest,
  SubmissionCreateResponse,
} from '@/types/api';

const TOKEN_STORAGE_KEY = 'sowing_hub_admin_token';
const ADMIN_USER_KEY = 'sowing_hub_admin_user';

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export interface ApiClientConfig {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  getToken?: () => string | null;
}

export class HubApiClient {
  readonly baseUrl: string;
  private readonly fetchImpl: typeof fetch;
  private readonly getTokenFn: () => string | null;

  constructor(config: ApiClientConfig = {}) {
    const envBase =
      typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL
        ? String(import.meta.env.VITE_API_BASE_URL)
        : '';
    this.baseUrl = (config.baseUrl ?? envBase).replace(/\/+$/, '');
    this.fetchImpl = config.fetchImpl ?? ((...args) => globalThis.fetch(...args));
    this.getTokenFn =
      config.getToken ??
      (() => {
        try {
          return globalThis.localStorage?.getItem(TOKEN_STORAGE_KEY) ?? null;
        } catch {
          return null;
        }
      });
  }

  buildUrl(path: string, params?: Record<string, string | number | boolean | undefined | null>): string {
    const normalizedPath = path.startsWith('/') ? path : `/${path}`;
    const full = `${this.baseUrl}${normalizedPath}`;
    if (!params) return full;

    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value === undefined || value === null || value === '') continue;
      search.set(key, String(value));
    }
    const qs = search.toString();
    return qs ? `${full}?${qs}` : full;
  }

  private getExpectedApiOrigin(): string | null {
    try {
      const base = this.baseUrl || (typeof window !== 'undefined' ? window.location.origin : '');
      if (!base) return null;
      return new URL(base, typeof window !== 'undefined' ? window.location.origin : 'http://localhost').origin;
    } catch {
      return null;
    }
  }

  private isTrustedApiUrl(rawUrl: string): boolean {
    const trimmed = rawUrl.trim();
    if (!trimmed || /[\u0000-\u001f\u007f\\]/.test(trimmed) || trimmed.startsWith('//')) {
      return false;
    }
    const expectedOrigin = this.getExpectedApiOrigin();
    if (!expectedOrigin) return false;
    try {
      const fallbackBase =
        typeof window !== 'undefined' ? window.location.origin : expectedOrigin;
      const parsed = new URL(trimmed, fallbackBase);
      if (parsed.username || parsed.password) return false;
      return (
        (parsed.protocol === 'http:' || parsed.protocol === 'https:') &&
        parsed.origin === expectedOrigin
      );
    } catch {
      return false;
    }
  }

  resolveMediaUrl(urlOrPath?: string | null, mediaId?: string | null, isAdminContext = false): string {
    if (urlOrPath) {
      const trimmed = urlOrPath.trim();
      if (!trimmed || /[\u0000-\u001f\u007f\\]/.test(trimmed) || trimmed.startsWith('//')) {
        return '';
      }
      // Never pass through data:, javascript:, or other unsafe schemes; never inject JWT into URL query strings
      if (/^blob:/i.test(trimmed)) {
        return trimmed;
      }
      if (/^https?:\/\//i.test(trimmed)) {
        try {
          const parsed = new URL(trimmed);
          if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || parsed.username || parsed.password) {
            return '';
          }
          return parsed.href;
        } catch {
          return '';
        }
      }
      if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed)) {
        return '';
      }
      return `${this.baseUrl}${trimmed.startsWith('/') ? '' : '/'}${trimmed}`;
    }
    if (mediaId) {
      if (isAdminContext) {
        return this.buildUrl(`/api/v1/admin/media/${encodeURIComponent(mediaId)}`);
      }
      return this.buildUrl(`/media/public/${encodeURIComponent(mediaId)}`);
    }
    return '';
  }

  private async request<T>(
    path: string,
    options: {
      method?: string;
      params?: Record<string, string | number | boolean | undefined | null>;
      body?: unknown;
      formData?: FormData;
      auth?: boolean;
      crowd?: boolean;
      headers?: Record<string, string>;
    } = {},
  ): Promise<T> {
    const url = this.buildUrl(path, options.params);
    const headers: Record<string, string> = { ...(options.headers ?? {}) };

    if (options.auth) {
      const token = this.getTokenFn();
      if (token) {
        headers.Authorization = `Bearer ${token}`;
      }
    }

    let bodyPayload: BodyInit | undefined;
    if (options.formData) {
      bodyPayload = options.formData;
    } else if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json';
      bodyPayload = JSON.stringify(options.body);
    }

    const res = await this.fetchImpl(url, {
      method: options.method ?? 'GET',
      headers,
      body: bodyPayload,
      // The anonymous review cookie lives on the API host, separate from admin JWTs.
      ...(options.crowd ? { credentials: 'include', cache: 'no-store', redirect: 'error' } as const : {}),
    });

    if (!res.ok) {
      let detail: unknown = undefined;
      let message = `请求失败 (${res.status})`;
      try {
        const errJson = await res.json();
        detail = errJson;
        if (typeof errJson?.detail === 'string') {
          message = errJson.detail;
        } else if (Array.isArray(errJson?.detail) && errJson.detail[0]?.msg) {
          message = errJson.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join('; ');
        } else if (typeof errJson?.message === 'string') {
          message = errJson.message;
        }
      } catch {
        const text = await res.text().catch(() => '');
        if (text) message = text.slice(0, 200);
      }
      throw new ApiError(message, res.status, detail);
    }

    if (res.status === 204) {
      return undefined as T;
    }
    return (await res.json()) as T;
  }

  // --- Public Endpoints ---

  private pendingMeta?: Promise<HubMetaResponse>;

  getMeta(): Promise<HubMetaResponse> {
    // The navigation and current route mount together. Share only the in-flight request.
    this.pendingMeta ??= this.request<HubMetaResponse>('/api/v1/meta')
      .finally(() => { this.pendingMeta = undefined; });
    return this.pendingMeta;
  }

  async getFeed(params: {
    after_seq?: number;
    before_seq?: number;
    limit?: number;
    tags?: string[];
    exclude_tags?: string[];
    max_nsfw?: NsfwLevel;
  } = {}): Promise<FeedResponse> {
    return this.request<FeedResponse>('/api/v1/feed', {
      params: {
        after_seq: params.after_seq,
        before_seq: params.before_seq,
        limit: params.limit ?? 20,
        tags: params.tags?.length ? params.tags.join(',') : undefined,
        exclude_tags: params.exclude_tags?.length ? params.exclude_tags.join(',') : undefined,
        max_nsfw: params.max_nsfw ?? 1,
      },
    });
  }

  async getLeaderboard(period: LeaderboardPeriod, maxNsfw: NsfwLevel = 1): Promise<LeaderboardResponse> {
    return this.request<LeaderboardResponse>('/api/v1/leaderboard', {
      params: { period, max_nsfw: maxNsfw },
    });
  }

  async getRandom(params: {
    limit?: number;
    tags?: string[];
    max_nsfw?: NsfwLevel;
  } = {}): Promise<{ items: MemeItem[] }> {
    return this.request<{ items: MemeItem[] }>('/api/v1/random', {
      params: {
        limit: params.limit ?? 12,
        tags: params.tags?.length ? params.tags.join(',') : undefined,
        max_nsfw: params.max_nsfw ?? 1,
      },
    });
  }

  async getItem(id: string): Promise<MemeItem> {
    return this.request<MemeItem>(`/api/v1/items/${encodeURIComponent(id)}`);
  }

  // --- Submissions ---

  async uploadSubmissionMedia(file: File | Blob, turnstileToken?: string, filename?: string): Promise<MediaUploadResponse> {
    const formData = new FormData();
    const resolvedName = filename ?? (file instanceof File ? file.name : 'upload.webp');
    formData.append('file', file, resolvedName);
    if (turnstileToken) {
      formData.append('turnstile_token', turnstileToken);
    }
    return this.request<MediaUploadResponse>('/api/v1/submissions/media', {
      method: 'POST',
      formData,
    });
  }

  async createSubmission(payload: SubmissionCreateRequest): Promise<SubmissionCreateResponse> {
    return this.request<SubmissionCreateResponse>('/api/v1/submissions', {
      method: 'POST',
      body: payload,
      crowd: payload.crowd_review === true,
    });
  }

  getCrowdProfile(): Promise<CrowdProfile> {
    return this.request('/api/v1/crowd/me', { crowd: true });
  }

  getCrowdTask(rich = false): Promise<{ task: CrowdTask | null }> {
    return this.request('/api/v1/crowd/next', { method: 'POST', crowd: true, body: rich ? { rich } : {} });
  }

  async crowdMedia(ticket: string, slot: number, signal: AbortSignal): Promise<Blob> {
    const res = await this.fetchImpl(this.buildUrl('/api/v1/crowd/media'), {
      method: 'POST', credentials: 'include', redirect: 'error', cache: 'no-store', signal,
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ticket, slot }),
    });
    if (!res.ok) throw new ApiError('预览不可用', res.status);
    return res.blob();
  }

  voteCrowd(ticket: string, decision: CrowdDecision): Promise<{ ok: true }> {
    return this.request('/api/v1/crowd/vote', { method: 'POST', crowd: true, body: { ticket, decision } });
  }

  // --- Admin Endpoints ---

  async adminLogin(username: string, password: string): Promise<AdminLoginResponse> {
    return this.request<AdminLoginResponse>('/api/v1/admin/login', {
      method: 'POST',
      body: { username, password },
    });
  }

  async getAdminQueue(params: {
    status?: string;
    limit?: number;
    offset?: number;
  } = {}): Promise<AdminQueueResponse> {
    const raw = await this.request<AdminQueueResponse | AdminQueueItem[]>('/api/v1/admin/queue', {
      auth: true,
      params: {
        status: params.status ?? 'pending',
        limit: params.limit ?? 20,
        offset: params.offset ?? 0,
      },
    });
    if (Array.isArray(raw)) {
      return { items: raw, total: raw.length };
    }
    return raw;
  }

  async uploadAdminMedia(blob: Blob, filename = 'chat_slice.webp'): Promise<MediaUploadResponse> {
    const formData = new FormData();
    formData.append('file', blob, filename);
    return this.request<MediaUploadResponse>('/api/v1/admin/media', {
      method: 'POST',
      auth: true,
      formData,
    });
  }

  async reviewItem(itemId: string, payload: AdminReviewRequest): Promise<AdminReviewResponse> {
    return this.request<AdminReviewResponse>(`/api/v1/admin/items/${encodeURIComponent(itemId)}/review`, {
      method: 'POST',
      auth: true,
      body: payload,
    });
  }

  async takedownItem(itemId: string, reason: string): Promise<AdminTakedownResponse> {
    return this.request<AdminTakedownResponse>(`/api/v1/admin/items/${encodeURIComponent(itemId)}/takedown`, {
      method: 'POST',
      auth: true,
      body: { reason },
    });
  }

  async getAuditLogs(params: {
    action?: AuditAction;
    username?: string;
    target_id?: string;
    limit?: number;
    offset?: number;
  } = {}): Promise<AdminAuditPage> {
    return this.request<AdminAuditPage>('/api/v1/admin/audit-logs', { auth: true, params });
  }

  async getAdminStats(): Promise<AdminStatsResponse> {
    return this.request<AdminStatsResponse>('/api/v1/admin/stats', {
      auth: true,
    });
  }

  myCrowdSubmissions(offset = 0) {
    return this.request<{ items: CrowdSubmission[]; has_more: boolean }>(
      '/api/v1/crowd/submissions', { crowd: true, params: { offset } },
    );
  }

  appealCrowdSubmission(id: string) {
    return this.request<{ ok: boolean }>(
      `/api/v1/crowd/submissions/${encodeURIComponent(id)}/appeal`, { crowd: true, method: 'POST', body: {} },
    );
  }

  getCrowdMembers(itemId: string, offset: number) {
    return this.request<{ items: CrowdMember[]; has_more: boolean }>(
      '/api/v1/admin/crowd/members', { auth: true, params: { item_id: itemId || undefined, offset } },
    );
  }

  restrictCrowdMember(alias: string, banned: boolean) {
    return this.request<{ ok: boolean }>(
      `/api/v1/admin/crowd/members/${encodeURIComponent(alias)}`, { auth: true, method: 'POST', body: { banned } },
    );
  }

  async fetchBlobWithAuth(url: string): Promise<Blob> {
    const headers: Record<string, string> = {};
    // Only attach Admin Bearer JWT when the target origin strictly matches the configured Hub API origin
    if (this.isTrustedApiUrl(url)) {
      const token = this.getTokenFn();
      if (token) {
        headers.Authorization = `Bearer ${token}`;
      }
    }
    const res = await this.fetchImpl(url, { headers });
    if (!res.ok) {
      throw new ApiError(`加载媒体失败 (${res.status})`, res.status);
    }
    return await res.blob();
  }
}

export const api = new HubApiClient();

export { TOKEN_STORAGE_KEY, ADMIN_USER_KEY };
