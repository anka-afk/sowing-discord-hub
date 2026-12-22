<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { ChevronLeft, ChevronRight, RefreshCw, Search } from 'lucide-vue-next';
import { api, ApiError } from '@/api/client';
import type { AdminAuditEntry, AdminAuditPage, AuditAction } from '@/types/api';

const props = defineProps<{ team: boolean }>();
const emit = defineEmits<{ (event: 'unauthorized'): void }>();
const labels: Record<AuditAction, string> = {
  review_approve: '通过',
  review_reject: '拒绝',
  takedown: '下架',
  crowd_appeal: '众审申诉',
  crowd_ban: '暂停投票',
  crowd_unban: '恢复投票',
};
const reasons = new Map([
  ['duplicate', '重复'],
  ['policy_violation', '违反规则或涉及隐私'],
  ['low_quality', '质量低'],
  ['crowd_reject', '社区众审一致拒绝'],
]);
const limit = 20;
const offset = ref(0);
const loading = ref(false);
const error = ref('');
const page = ref<AdminAuditPage>();
const action = ref<AuditAction | ''>('');
const username = ref('');
const target = ref('');
let filters: Parameters<typeof api.getAuditLogs>[0] = {};
let active = true;

function summary(entry: AdminAuditEntry): string {
  if (entry.action === 'crowd_appeal') return '投稿人申请人工复核';
  if (entry.action === 'crowd_ban') return '暂停该匿名身份的投票资格';
  if (entry.action === 'crowd_unban') return '恢复该匿名身份的投票资格';
  const detail = entry.detail;
  if (entry.action === 'review_approve') {
    return [`发布 #${detail.seq}`, `分级 ${detail.nsfw_level}`, ...(detail.tags ?? []).map(tag => '#' + tag)].join(' · ');
  }
  const reason = detail.reason || '未填写原因';
  if (entry.action === 'takedown') return `${reason} · 移除媒体 ${detail.deleted_media_count ?? 0} 件`;
  return reasons.get(reason) ?? reason;
}

async function load(next: number) {
  if (loading.value) return;
  loading.value = true;
  error.value = '';
  offset.value = next;
  try {
    const result = await api.getAuditLogs({ ...filters, limit, offset: next });
    if (active) page.value = result;
  } catch (err) {
    if (!active) return;
    if (err instanceof ApiError && err.status === 401) emit('unauthorized');
    else error.value = '审计记录加载失败，请稍后重试。';
  } finally {
    loading.value = false;
  }
}

function search() {
  if (loading.value) return;
  filters = {
    action: action.value || undefined,
    username: props.team ? username.value.trim() : undefined,
    target_id: target.value.trim(),
  };
  load(0);
}

function reset() {
  username.value = '';
  target.value = '';
  action.value = '';
  search();
}

onMounted(search);
onBeforeUnmount(() => { active = false; });
</script>

<template>
  <section class="audit card" aria-labelledby="audit-title" :aria-busy="loading">
    <header>
      <h2 id="audit-title">{{ team ? '团队审计记录' : '我的审核记录' }}</h2>
      <button type="button" class="btn btn-sm" :disabled="loading" @click="load(0)">
        <RefreshCw :size="14" /> 刷新
      </button>
    </header>
    <form @submit.prevent="search">
      <label>操作
        <select v-model="action" class="select">
          <option value="">全部操作</option>
          <option value="review_approve">通过</option>
          <option value="review_reject">拒绝</option>
          <option v-if="team" value="takedown">下架</option>
          <option v-if="team" value="crowd_appeal">众审申诉</option>
          <option v-if="team" value="crowd_ban">暂停投票</option>
          <option v-if="team" value="crowd_unban">恢复投票</option>
        </select>
      </label>
      <label v-if="team">操作员
        <input v-model="username" class="input" maxlength="64" placeholder="完整账号" />
      </label>
      <label class="target">条目 ID
        <input v-model="target" class="input mono" maxlength="64" placeholder="完整条目 ID" />
      </label>
      <button class="btn btn-primary" :disabled="loading"><Search :size="15" /> 查询</button>
      <button class="btn" type="button" :disabled="loading" @click="reset">重置</button>
    </form>
    <p v-if="loading" role="status">正在加载记录…</p>
    <p v-else-if="error" role="alert">{{ error }}
      <button class="btn btn-sm" type="button" @click="load(offset)">重试</button>
    </p>
    <p v-else-if="!page?.items.length" role="status">没有符合条件的操作记录。</p>
    <ol v-else>
      <li v-for="entry in page.items" :key="entry.id">
        <span class="badge" :class="{
          'badge-success': entry.action === 'review_approve',
          'badge-warning': entry.action === 'review_reject',
          'badge-danger': entry.action === 'takedown',
        }">{{ labels[entry.action] || entry.action }}</span>
        <strong>{{ entry.admin_id === 'system:crowd' ? '社区众审' : entry.admin_id === 'system:author' ? '投稿人' : entry.admin_username || '已注销' }}</strong>
        <div>
          <code>{{ entry.target_id }}</code>
          <div class="summary">{{ summary(entry) }}</div>
        </div>
        <time :datetime="entry.created_at">{{ new Date(entry.created_at).toLocaleString('zh-CN', { hour12: false }) }}</time>
      </li>
    </ol>
    <footer v-if="!loading && !error && (offset || page?.has_more)">
      <button type="button" class="btn btn-sm" :disabled="offset === 0" @click="load(offset - limit)">
        <ChevronLeft :size="14" /> 上一页
      </button>
      <span>第 {{ offset / limit + 1 }} 页</span>
      <button type="button" class="btn btn-sm" :disabled="!page?.has_more" @click="load(offset + limit)">
        下一页 <ChevronRight :size="14" />
      </button>
    </footer>
  </section>
</template>

<style scoped>
.audit { padding: clamp(14px, 3vw, 26px); }
header, footer, form { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
header { justify-content: space-between; }
h2 { margin: 0; font-size: 18px; }
form { align-items: flex-end; margin: 18px 0; }
label { display: grid; gap: 4px; font-size: 13px; color: var(--text-secondary); min-width: 0; flex: 1 1 125px; }
.target { flex: 2 1 245px; }
ol { margin: 0; padding: 0; }
li { display: grid; align-items: center; grid-template-columns: auto minmax(80px, 15%) 1fr auto;
  gap: 6px 18px; padding: 14px 0; border-top: 1px solid var(--border); overflow-wrap: anywhere; }
code { font: 13px var(--font-mono); }
.summary, time, footer { font-size: 13px; color: var(--text-secondary); }
footer { justify-content: center; margin-top: 14px; }
p { text-align: center; padding: 28px 0; }
@media (max-width: 740px) {
  li { grid-template-columns: auto 1fr auto; gap: 8px; }
  li > div { grid-column: 1 / -1; }
  time { grid-column: 3; grid-row: 1; font-size: 11px; }
}
</style>
