<script setup lang="ts">
import { ref } from 'vue';
import { api } from '@/api/client';
import type { CrowdMember } from '@/types/api';

const choices = { approve: '通过', reject: '拒绝', risk: '标记风险' };
const search = ref('');
const filter = ref('');
const items = ref<CrowdMember[]>([]);
const more = ref(false);
const offset = ref(0);
const busy = ref(false);
const confirming = ref('');
const error = ref('');

async function load(page: number, id = filter.value) {
  if (busy.value) return;
  busy.value = true;
  error.value = confirming.value = '';
  try {
    const data = await api.getCrowdMembers(id, page);
    items.value = data.items;
    more.value = data.has_more;
    offset.value = page;
    filter.value = id;
  } catch {
    error.value = '查询失败，请检查超级管理员登录状态后重试。';
  } finally {
    busy.value = false;
  }
}

async function update(member: CrowdMember) {
  if (busy.value || confirming.value !== member.alias) return;
  busy.value = true;
  error.value = '';
  try {
    await api.restrictCrowdMember(member.alias, !member.banned);
    member.banned = !member.banned;
  } catch {
    error.value = '操作失败，请刷新后重试。';
  } finally {
    confirming.value = '';
    busy.value = false;
  }
}
</script>

<template>
  <details class="card" @toggle="($event.target as HTMLDetailsElement).open && load(0)">
    <summary>管理审史员</summary>
    <p>仅超级管理员可查看。暂停某个匿名身份后，该身份已投票但尚未结案的稿件将转人工仲裁。</p>
    <form @submit.prevent="load(0, search.trim())">
      <input v-model="search" class="input" aria-label="按投稿 ID 查询投票人" maxlength="64" placeholder="输入投稿 ID，留空查看全部审史员" />
      <button class="btn" :disabled="busy">查询</button>
    </form>
    <p v-if="filter">当前投稿 · {{ filter }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="busy" role="status">处理中…</p>
    <p v-else-if="!items.length">暂无投票记录。</p>
    <ul>
      <li v-for="member in items" :key="member.alias">
        <div>
          <strong>{{ member.alias }}</strong>
          <span v-if="member.decision" class="badge">{{ choices[member.decision] }}</span>
          <span v-if="member.banned" class="badge badge-danger">已暂停</span>
          <p>已投 {{ member.votes }} 票 · 与结论一致 {{ member.matched }} 次 · 不一致 {{ member.missed }} 次</p>
        </div>
        <div v-if="confirming === member.alias">
          <button type="button" class="btn btn-sm" :disabled="busy" @click="confirming = ''">取消</button>
          <button type="button" class="btn btn-sm btn-primary" :disabled="busy" @click="update(member)">确认{{ member.banned ? '恢复' : '暂停' }}</button>
        </div>
        <button v-else type="button" class="btn btn-sm" :disabled="busy" @click="confirming = member.alias">{{ member.banned ? '恢复' : '暂停' }}投票</button>
      </li>
    </ul>
    <button v-if="offset" type="button" class="btn btn-sm" :disabled="busy" @click="load(offset - 20)">上一页</button>
    <button v-if="more" type="button" class="btn btn-sm" :disabled="busy" @click="load(offset + 20)">下一页</button>
  </details>
</template>

<style scoped>
details { padding: 18px; margin-bottom: 16px; overflow-wrap: anywhere; }
summary { cursor: pointer; font-weight: 650; }
p { margin: 6px 0; font-size: 14px; color: var(--text-secondary); }
ul { list-style: none; padding: 0; margin: 0; }
form, li { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; justify-content: space-between; padding: 10px 0; }
input { flex: 1 1 240px; min-width: 0; }
li { border-top: 1px solid var(--border); }
button + button, span { margin-left: 6px; }
</style>
