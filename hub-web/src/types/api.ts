export type NsfwLevel = 0 | 1 | 2;

export type ReportReason =
  | 'nsfw_unmarked'
  | 'privacy_leak'
  | 'copyright'
  | 'broken_media'
  | 'duplicate'
  | 'other';

export interface TextBlock {
  type: 'text';
  text: string;
}

export interface ImageBlock {
  type: 'image';
  url?: string;
  media_id?: string;
  mime?: string;
  w?: number;
  h?: number;
  size_bytes?: number;
}

export interface GifBlock {
  type: 'gif';
  url?: string;
  media_id?: string;
  mime?: string;
  w?: number;
  h?: number;
  size_bytes?: number;
}

export interface ChatContentPartText {
  type: 'text';
  text: string;
}

export interface ChatContentPartImage {
  type: 'image' | 'gif';
  url?: string;
  media_id?: string;
  w?: number;
  h?: number;
}

export interface ChatContentPartForwardQuote {
  type: 'forward_quote';
  title?: string;
  messages: ChatMessageNode[];
}

export type ChatContentPart =
  | ChatContentPartText
  | ChatContentPartImage
  | ChatContentPartForwardQuote;

export interface ChatMessageNode {
  sender_alias: string;
  avatar_color_idx: number;
  time_label?: string;
  content: ChatContentPart[];
}

export interface RenderedImageMeta {
  url?: string;
  media_id?: string;
  mime?: string;
  w?: number;
  h?: number;
  size_bytes?: number;
}

export interface ChatRecordBlock {
  type: 'chat_record';
  rendered_images?: RenderedImageMeta[];
  messages: ChatMessageNode[];
}

export interface VideoLinkBlock {
  type: 'video_link';
  url: string;
  platform: string;
  title?: string;
  cover_url?: string;
  cover_media_id?: string;
  duration_sec?: number;
}

export interface VideoFileBlock {
  type: 'video_file';
  media_id?: string;
  url?: string;
  play_page_url?: string;
  duration_sec?: number;
  w?: number;
  h?: number;
}

export type ContentBlock =
  | TextBlock
  | ImageBlock
  | GifBlock
  | ChatRecordBlock
  | VideoLinkBlock
  | VideoFileBlock;

export interface MemeStats {
  likes: number;
  dislikes: number;
  reports?: number;
}

export interface MemeAttribution {
  submitter_name: string;
  origin_label: string;
}

export interface MemeItem {
  schema_version?: string;
  id: string;
  seq?: number | null;
  hub_id?: string;
  status?: 'pending' | 'approved' | 'rejected' | 'pending_recheck' | 'takedown';
  title?: string | null;
  summary?: string | null;
  tags: string[];
  nsfw_level: NsfwLevel;
  score?: number;
  stats?: MemeStats;
  attribution?: MemeAttribution;
  web_url?: string;
  published_at?: string | null;
  created_at?: string | null;
  blocks: ContentBlock[];
}

export type LeaderboardPeriod = 'day' | 'week';

export interface LeaderboardResponse {
  period: LeaderboardPeriod;
  starts_at: string;
  as_of: string;
  entries: Array<{ item: MemeItem; likes: number; dislikes: number; score: number }>;
}

export interface HubLimits {
  max_video_bytes?: number;
  max_video_seconds?: number;
  max_image_bytes: number;
  max_gif_bytes: number;
  max_images_per_submission: number;
  max_chat_nodes: number;
  max_chat_depth: number;
}

export interface HubMetaResponse {
  hub_id: string;
  hub_name: string;
  schema_version: string;
  capabilities: {
    leaderboard?: boolean;
    crowd_review?: boolean;
    crowd_all_submissions?: boolean;
    crowd_auto_resolve?: boolean;
    audit_logs?: boolean;
    video_file: boolean;
    feedback: boolean;
    turnstile?: boolean;
  };
  limits: HubLimits;
  tags: string[];
  video_whitelist_domains?: string[];
}

export interface FeedResponse {
  items: MemeItem[];
  tombstones: string[];
  next_seq: number;
  has_more: boolean;
}

export interface MediaUploadResponse {
  media_id: string;
  mime?: string;
  w?: number;
  h?: number;
  size_bytes?: number;
  preview_url?: string;
  url?: string;
  duplicate: boolean;
  match_type?: 'exact' | 'similar' | null;
  existing_status?: 'approved' | 'pending' | 'rejected' | 'takedown' | null;
  existing_item_id?: string | null;
}

export interface SubmissionCreateRequest {
  crowd_review?: boolean;
  title?: string;
  tags?: string[];
  blocks: ContentBlock[];
  turnstile_token?: string;
  attribution?: MemeAttribution;
}

export interface SubmissionCreateResponse {
  submission_id: string;
  status: string;
  crowd_review?: boolean;
}

export interface CrowdLeader {
  alias: string;
  points: number;
  votes: number;
}

export interface CrowdProfile extends CrowdLeader {
  banned?: boolean;
  weight: number;
  accuracy: number | null;
  leaders: CrowdLeader[];
}

export interface CrowdTask {
  parts?: Array<{kind: 'text' | 'speaker'; text: string} | {kind: 'image' | 'video'; slot: number}>;
  staff_final?: boolean;
  masked?: boolean;
  ticket: string;
  expires_at: string;
  title: string;
  text: string;
  tags: string[];
}

export type CrowdDecision = 'approve' | 'reject' | 'risk' | 'skip';

export interface AdminUser {
  id: string;
  username: string;
  role: 'super_admin' | 'moderator' | 'auditor' | string;
}

export interface AdminLoginResponse {
  access_token: string;
  token_type: string;
  expires_in?: number;
  admin: AdminUser;
}

export interface SimilarItemHint {
  item_id: string;
  similarity?: number;
  distance?: number;
  status?: string;
  title?: string | null;
  match_type?: string;
}

export interface SubmitterStats {
  trust_level?: number;
  approved_cnt?: number;
  rejected_cnt?: number;
  approval_rate?: number | null;
  total_submissions?: number;
  muted_until?: string | null;
}

export interface PrivacyWarning {
  kind?: string;
  type?: string;
  label?: string;
  match?: string;
  masked?: string;
  snippet?: string;
  excerpt?: string;
  block_index?: number;
}

export interface AdminQueueItem extends MemeItem {
  crowd_appeal?: boolean;
  crowd?: {
    state: 'voting' | 'arbitration' | 'resolved';
    approve: number;
    reject: number;
    risk: number;
  } | null;
  review_epoch?: number;
  source_type?: string;
  content_type?: string;
  reject_reason?: string | null;
  reports?: number;
  similar_items?: SimilarItemHint[];
  submitter_stats?: SubmitterStats | null;
  privacy_warnings?: (PrivacyWarning | string)[];
}

export interface AdminQueueResponse {
  items: AdminQueueItem[];
  total?: number;
  limit?: number;
  offset?: number;
}

export interface AdminReviewRequest {
  expected_review_epoch?: number;
  action: 'approve' | 'reject';
  title?: string;
  summary?: string;
  tags?: string[];
  nsfw_level?: NsfwLevel;
  reject_reason?: string;
  rendered_images?: { media_id: string }[];
  edited_chat_messages?: ChatMessageNode[];
  edited_text_blocks?: Record<string, string>;
}

export interface AdminReviewResponse {
  item_id?: string;
  id?: string;
  status: string;
  seq?: number | null;
}

export interface AdminTakedownResponse {
  item_id: string;
  status: string;
  tombstone_seq: number;
}

export type AuditAction = 'review_approve' | 'review_reject' | 'takedown' | 'crowd_appeal' | 'crowd_ban' | 'crowd_unban';

export interface CrowdSubmission {
  id: string;
  title: string;
  status: 'pending' | 'pending_recheck' | 'approved' | 'rejected' | 'takedown';
  created_at: string;
  can_appeal: boolean;
}

export interface CrowdMember {
  alias: string;
  votes: number;
  matched: number;
  missed: number;
  banned: boolean;
  decision: 'approve' | 'reject' | 'risk' | null;
}

export interface AdminAuditEntry {
  id: string;
  admin_id: string | null;
  admin_username: string | null;
  action: AuditAction;
  target_id: string;
  target_type: string;
  detail: {
    reason?: string;
    seq?: number;
    tags?: string[];
    nsfw_level?: number;
    tombstone_seq?: number;
    deleted_media_count?: number;
  };
  created_at: string;
}

export interface AdminAuditPage {
  items: AdminAuditEntry[];
  scope: 'personal' | 'team';
  has_more: boolean;
}

export interface AdminStatsResponse {
  pending_count?: number;
  pending_recheck_count?: number;
  approved_count?: number;
  rejected_count?: number;
  takedown_count?: number;
  total_items?: number;
  storage_bytes?: number;
  storage_used_bytes?: number;
  storage_limit_bytes?: number;
  storage_quota_bytes?: number;
  storage_usage_ratio?: number;
  storage_ratio?: number;
  active_instances?: number;
  top_items?: Array<{
    id: string;
    title?: string | null;
    summary?: string | null;
    score?: number;
    likes?: number;
    dislikes?: number;
  }>;
  recent_audit_logs?: AdminAuditEntry[];
  queue_backlog?: number;
  recheck_backlog?: number;
}
