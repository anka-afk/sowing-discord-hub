<script setup lang="ts">
import { ref } from 'vue';
import { api, ApiError } from '@/api/client';
import type { CrowdSubmission } from '@/types/api';

const labels = { pending: '待审核', approved: '已发布', rejected: '已拒绝', pending_recheck: '人工复核中', takedown: '已下架' };
const items = ref<CrowdSubmission[]>([]);
const more = ref(false);
const offset = ref(0);
const busy = ref(false);
const error = ref('');

async function load(page: number) {
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    const data = await api.myCrowdSubmissions(page);
    items.value = data.items;
    more.value = data.has_more;
    offset.value = page;
  } catch {
    error.value = '暂时无法查询，请确认已允许浏览器保存 Cookie，稍后重试。';
  } finally {
    busy.value = false;
  }
}

async function appeal(item: CrowdSubmission) {
  if (busy.value || !item.can_appeal) return;
  busy.value = true;
  error.value = '';
  try {
    await api.appealCrowdSubmission(item.id);
    item.can_appeal = false;
    item.status = 'pending_recheck';
  } catch (err) {
    error.value = err instanceof ApiError && err.status === 409 ? err.message : '申请复核失败，请刷新后重试。';
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <details @toggle="($event.target as HTMLDetailsElement).open && load(0)">
    <summary>我的众审投稿与申诉</summary>
    <p>仅显示本浏览器参与众审的投稿。众审自动拒稿后，七天内可申请一次人工复核。</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="!items.length && !busy">这里还没有投稿。</p>
    <ul aria-live="polite">
      <li v-for="item in items" :key="item.id">
        <strong>{{ item.title || '无标题' }}</strong>
        <small>{{ new Date(item.created_at).toLocaleDateString('zh-CN') }} · {{ item.id.slice(-6) }} · {{ labels[item.status] }}</small>
        <button v-if="item.can_appeal" type="button" class="btn btn-sm" :disabled="busy" @click="appeal(item)">申请人工复核</button>
      </li>
    </ul>
    <div>
      <button type="button" class="btn btn-sm" :disabled="busy" @click="load(offset)">{{ busy ? '查询中…' : '刷新' }}</button>
      <button v-if="offset" type="button" class="btn btn-sm" :disabled="busy" @click="load(offset - 10)">上一页</button>
      <button v-if="more" type="button" class="btn btn-sm" :disabled="busy" @click="load(offset + 10)">下一页</button>
    </div>
  </details>
</template>

<style scoped>
details { border-top: 1px solid var(--border); margin-top: 16px; padding-top: 14px; font-size: 14px; }
summary { cursor: pointer; color: var(--accent); font-weight: 600; }
p, small { color: var(--text-secondary); line-height: 1.6; }
ul { list-style: none; padding: 0; }
li { display: grid; gap: 6px; padding: 10px 0; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
button { justify-self: start; margin-right: 6px; }
</style>
