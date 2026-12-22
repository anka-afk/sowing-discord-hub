<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import { Crown, FileText, RefreshCw, ThumbsDown, ThumbsUp, Trophy } from 'lucide-vue-next';
import { api, ApiError } from '@/api/client';
import type { LeaderboardResponse, MemeItem, NsfwLevel } from '@/types/api';
import { nsfwMeta } from '@/utils/format';

const route = useRoute();
const period = computed(() => route.query.period === 'week' ? 'week' : 'day');
const level = ref<NsfwLevel>(1);
const board = ref<LeaderboardResponse | null>(null);
const error = ref('');
const refresh = ref(0);
const loading = computed(() => !board.value && !error.value);

watch([period, level, refresh], async ([p, max], _, onCleanup) => {
  let current = true;
  onCleanup(() => { current = false; });
  board.value = null;
  error.value = '';
  try {
    const result = await api.getLeaderboard(p, max);
    if (current) board.value = result;
  } catch (err) {
    if (current) error.value = err instanceof ApiError && err.status === 404
      ? '本站尚未启用排行榜'
      : err instanceof Error ? err.message : '请稍后重试';
  }
}, { immediate: true });

function title(item: MemeItem) {
  const text = item.blocks.find(b => b.type === 'text');
  return item.title || item.summary || text?.text || `史料 #${item.seq}`;
}

function thumbnail(item: MemeItem) {
  for (const block of item.blocks) {
    if (block.type === 'image' || block.type === 'gif') return api.resolveMediaUrl(block.url);
    if (block.type === 'chat_record') return api.resolveMediaUrl(block.rendered_images?.[0]?.url);
    if (block.type === 'video_link') return api.resolveMediaUrl(block.cover_url);
  }
  return '';
}

const rows = computed(() => board.value?.entries.map(entry => ({
  ...entry,
  name: title(entry.item),
  image: thumbnail(entry.item),
  rating: nsfwMeta(entry.item.nsfw_level),
})) ?? []);
</script>

<template>
  <div class="container-narrow board">
    <header class="heading">
      <h1><Trophy :size="28" aria-hidden="true" />史王排行榜</h1>
      <nav aria-label="榜单周期">
        <RouterLink to="/leaderboard" :aria-current="period === 'day' ? 'page' : undefined">日榜</RouterLink>
        <RouterLink to="/leaderboard?period=week" :aria-current="period === 'week' ? 'page' : undefined">周榜</RouterLink>
      </nav>
    </header>
    <p>
      北京时间{{ period === 'day' ? '今天' : '本周一' }}零点起，至少获一赞即可上榜。
      按本期赞踩的 Wilson 分排序，兼顾好评率和票数，展示前 20 名。
    </p>
    <div class="toolbar">
      <select v-model.number="level" class="select" aria-label="分级上限">
        <option :value="0">仅全年龄 (L0)</option>
        <option :value="1">含轻度敏感 (≤L1)</option>
        <option :value="2">含高能预警 (≤L2)</option>
      </select>
      <span v-if="board" class="muted">截至 {{ board.as_of.slice(11, 16) }}</span>
      <button type="button" class="btn btn-sm" :disabled="loading" @click="refresh++">
        <RefreshCw :size="14" />刷新
      </button>
    </div>
    <div v-if="loading" class="card message" role="status">正在加载榜单…</div>
    <div v-else-if="error" class="alert alert-danger" role="alert">榜单加载失败，{{ error }}</div>
    <div v-else-if="!rows.length" class="card message" role="status">
      <Trophy :size="36" />
      <strong>{{ period === 'day' ? '今日' : '本周' }}还没有符合当前分级的上榜史料</strong>
      <RouterLink to="/" class="btn btn-primary">去广场逛逛</RouterLink>
    </div>
    <ol v-else class="card">
      <li v-for="(entry, index) in rows" :key="entry.item.id">
        <RouterLink :to="{ name: 'detail', params: { id: entry.item.id } }" class="row">
          <strong class="place" :aria-label="`第 ${index + 1} 名`">
            <Crown v-if="index === 0" :size="16" aria-hidden="true" />
            {{ index + 1 }}
          </strong>
          <span class="preview">
            <img v-if="entry.image" :src="entry.image" alt="" loading="lazy" />
            <FileText v-else :size="22" />
          </span>
          <span class="copy">
            <strong :title="entry.name">{{ entry.name }}</strong>
            <span class="votes">
              <span class="badge" :class="entry.rating.badgeClass">{{ entry.rating.shortLabel }}</span>
              <ThumbsUp :size="14" aria-label="点赞" />{{ entry.likes }}
              <ThumbsDown :size="14" aria-label="点踩" />{{ entry.dislikes }}
            </span>
          </span>
          <span class="score">
            <strong>{{ entry.score.toFixed(2) }}</strong>
            <span class="track" aria-hidden="true"><i :style="{ width: entry.score + '%' }" /></span>
          </span>
        </RouterLink>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.board { padding-block: 32px 48px; }
.heading, h1, nav, .toolbar, .votes {
  display: flex;
  align-items: center;
  gap: 10px;
}
.heading { justify-content: space-between; }
h1 { margin: 0; font-size: 26px; letter-spacing: -0.03em; }
h1 svg, .message svg { color: var(--accent); }
nav {
  background: var(--bg-subtle);
  border-radius: var(--radius-full);
  padding: 4px;
  gap: 0;
}
nav a { padding: 5px 18px; font-size: 14px; border-radius: inherit; }
nav a[aria-current="page"] {
  color: var(--accent);
  background: var(--bg-elevated);
  font-weight: 700;
  box-shadow: var(--shadow-xs);
}
p { margin: 12px 0 20px; color: var(--text-secondary); font-size: 14px; }
.toolbar { margin-bottom: 12px; font-size: 13px; flex-wrap: wrap; }
.select { width: auto; height: 34px; padding: 0 8px; font-size: inherit; margin-right: auto; }
.message { display: grid; justify-items: center; text-align: center; padding: 52px 16px; gap: 15px; }
ol { margin: 0; padding: 0; list-style: none; }
li + li { border-top: 1px solid var(--border); }
.row {
  display: grid;
  grid-template-columns: 32px 60px minmax(0, 1fr) 90px;
  gap: 16px;
  align-items: center;
  padding: 16px 20px;
}
li:first-child .row {
  background: linear-gradient(105deg, var(--warning-soft), transparent 65%);
  border-radius: var(--radius-md) var(--radius-md) 0 0;
}
.row:hover .copy strong { color: var(--accent); }
.place, .score { font-family: var(--font-mono); font-size: 18px; }
.place { color: var(--text-muted); display: grid; justify-items: center; }
li:first-child .place { color: var(--warning); }
li:nth-child(2) .place { color: var(--text-secondary); }
li:nth-child(3) .place { color: #c87950; }
.preview {
  display: grid;
  place-items: center;
  aspect-ratio: 1;
  border-radius: var(--radius-sm);
  background: var(--bg-subtle);
  color: var(--text-muted);
  overflow: hidden;
}
.preview img { width: 100%; height: 100%; object-fit: cover; }
.copy strong { display: block; text-overflow: ellipsis; overflow: hidden; white-space: nowrap; }
.votes { gap: 5px; margin-top: 6px; color: var(--text-secondary); font-size: 13px; }
.votes svg { margin-left: 6px; flex-shrink: 0; }
.score { text-align: right; color: var(--accent); }
.track, i { display: block; border-radius: var(--radius-full); height: 5px; }
.track { background: var(--accent-soft); margin-top: 6px; }
i { background: currentColor; }
@media (max-width: 540px) {
  .board { padding-block: 18px 24px; }
  h1 { font-size: 20px; gap: 6px; }
  nav a { padding: 5px 10px; }
  .row { padding: 12px 10px; gap: 9px; grid-template-columns: 22px 42px minmax(0, 1fr) 56px; }
  .place, .score { font-size: 15px; }
  .votes { gap: 3px; flex-wrap: wrap; }
  .votes svg { margin-left: 2px; }
}
@media (max-width: 380px) {
  .preview, .toolbar span { display: none; }
  .row { grid-template-columns: 22px minmax(0, 1fr) 56px; }
}
</style>
