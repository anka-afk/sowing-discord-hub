<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import {
  Check, CircleCheck, Clock3, Flag, RefreshCw, Shuffle, SkipForward, Trophy, Vote, X,
} from 'lucide-vue-next';
import { api, ApiError } from '@/api/client';
import CrowdAppeals from '@/components/CrowdAppeals.vue';
import CrowdContent from '@/components/CrowdContent.vue';
import type { CrowdDecision, CrowdProfile, CrowdTask } from '@/types/api';

const enabled = ref<boolean>();
const automatic = ref(false);
const rich = ref(false);
const profile = ref<CrowdProfile>();
const task = ref<CrowdTask>();
const mediaReady = ref(false);
const busy = ref<'profile' | 'claim' | 'vote'>();
const error = ref('');
const notice = ref('');
const cardTitle = ref<HTMLElement>();
const appeals = ref<HTMLElement>();
const openAppeals = window.location.hash === '#appeals';
const remaining = ref(0);
const countdown = computed(() => Math.floor(remaining.value / 60) + ':' + String(remaining.value % 60).padStart(2, '0'));
let timer: number | undefined;
let active = true;

function honor(points: number) {
  if (points >= 100) return '史库守望者';
  if (points >= 50) return '资深审史员';
  if (points >= 10) return '热心审史员';
  return '审史员';
}

const decisions: Record<CrowdDecision, string> = {
  approve: '已投通过票',
  reject: '已投拒绝票',
  risk: '已转交管理员核查',
  skip: '已跳过，不计入投票',
};

function discardTask() {
  window.clearInterval(timer);
  task.value = undefined;
}

function updateClock() {
  if (!task.value) return;
  remaining.value = Math.ceil((Date.parse(task.value.expires_at) - Date.now()) / 1000);
  if (!(remaining.value > 0)) {
    discardTask();
    notice.value = '本次审核已到期，请重新领取';
  }
}

function explain(err: unknown) {
  if (err instanceof ApiError) {
    if (err.status === 401) return '无法识别匿名身份，请允许本站使用 Cookie 后刷新。';
    if (err.status === 403) return '当前访问受限，请从本站打开众审并刷新资料。';
    if (err.status === 429) return '操作过于频繁，请稍后再试。';
    if (err.status === 404 || err.status === 503) return '本站暂未开放社区众审。';
  }
  return '请求失败，请检查网络后重试。';
}

async function refresh() {
  if (busy.value) return;
  busy.value = 'profile';
  error.value = '';
  try {
    if (enabled.value !== true) {
      const { capabilities } = await api.getMeta();
      enabled.value = capabilities?.crowd_review === true;
      rich.value = capabilities?.crowd_all_submissions === true;
      automatic.value = capabilities?.crowd_auto_resolve !== false;
    }
    // Complete the first cookie handshake before requesting a task.
    if (active && enabled.value) {
      const previous = profile.value;
      profile.value = await api.getCrowdProfile();
      if (profile.value.banned || (previous && previous.alias !== profile.value.alias)) discardTask();
      if (!previous && openAppeals) {
        await nextTick();
        appeals.value?.focus();
      }
    }
  } catch (err) {
    error.value = explain(err);
  } finally {
    busy.value = undefined;
  }
}

async function focusCard() {
  await nextTick();
  cardTitle.value?.focus();
}

async function claim() {
  if (busy.value || task.value || !profile.value || profile.value.banned) return;
  busy.value = 'claim';
  error.value = '';
  notice.value = '';
  try {
    const result = await api.getCrowdTask(rich.value);
    if (!active) return;
    if (result.task) {
      mediaReady.value = !result.task.parts?.some(part => 'slot' in part);
      task.value = result.task;
      timer = window.setInterval(updateClock, 1000);
      updateClock();
    } else {
      notice.value = '暂时没有可审的稿件，稍后再来吧';
    }
  } catch (err) {
    error.value = explain(err);
  } finally {
    busy.value = undefined;
    if (active) await focusCard();
  }
}

async function vote(decision: CrowdDecision) {
  if (!task.value || busy.value) return;
  if (!mediaReady.value && (decision === 'approve' || decision === 'reject')) return;
  busy.value = 'vote';
  error.value = '';
  try {
    await api.voteCrowd(task.value.ticket, decision);
    discardTask();
    notice.value = decisions[decision];
  } catch (err) {
    if (err instanceof ApiError && [401, 403, 409, 410].includes(err.status)) discardTask();
    error.value = err instanceof ApiError && [409, 410].includes(err.status)
      ? '这条稿件已处理或领取已过期，请重新领取。'
      : explain(err);
    return;
  } finally {
    busy.value = undefined;
    if (active && !task.value) await focusCard();
  }
  if (active) await refresh();
}

onMounted(() => {
  window.addEventListener('pagehide', discardTask);
  document.addEventListener('visibilitychange', updateClock);
  refresh();
});
onBeforeUnmount(() => {
  active = false;
  window.removeEventListener('pagehide', discardTask);
  document.removeEventListener('visibilitychange', updateClock);
  discardTask();
});
</script>

<template>
  <div class="container crowd">
    <header>
      <h1><Vote :size="28" aria-hidden="true" />社区众审</h1>
      <p>无需注册，任何人都能参与。每次随机领取一份投稿，独立判断是否适合公开。</p>
    </header>
    <div class="layout">
      <div class="workspace">
        <section class="card work" aria-labelledby="task-title">
          <div class="bar">
            <h2 id="task-title" ref="cardTitle" tabindex="-1">
              {{ task ? '待审稿件' : '随机审稿' }}
            </h2>
            <span v-if="task" class="badge" role="timer">
              <Clock3 :size="14" aria-hidden="true" />剩余 {{ countdown }}
            </span>
            <span v-else-if="enabled" class="badge badge-accent">匿名投票</span>
          </div>

          <template v-if="task">
            <article dir="auto">
              <h3 v-if="task.title">{{ task.title }}</h3>
              <CrowdContent v-if="task.parts" :key="task.ticket" :task="task" @ready="mediaReady = $event" />
              <p v-else class="body">{{ task.text }}</p>
              <p v-if="task.masked" class="note">部分内容已隐藏。请仅评价可见部分，管理员将复核原稿。</p>
              <p v-else-if="task.staff_final" class="note">这篇稿件需要管理员终审，你的投票会提供参考。</p>
              <div v-if="task.tags.length" class="tags">
                <span v-for="(tag, index) in task.tags" :key="index" class="badge">#{{ tag }}</span>
              </div>
            </article>
            <p class="note">遇到个人信息或违规内容，请转交管理员。拿不准可以跳过，跳过不计票。</p>
            <div class="actions">
              <button type="button" class="btn approve" :disabled="!!busy || !mediaReady" @click="vote('approve')">
                <Check :size="18" aria-hidden="true" />通过
              </button>
              <button type="button" class="btn reject" :disabled="!!busy || !mediaReady" @click="vote('reject')">
                <X :size="18" aria-hidden="true" />拒绝
              </button>
              <button type="button" class="btn" :disabled="!!busy" @click="vote('risk')">
                <Flag :size="16" aria-hidden="true" />风险转交
              </button>
              <button type="button" class="btn" :disabled="!!busy" @click="vote('skip')">
                <SkipForward :size="16" aria-hidden="true" />跳过
              </button>
            </div>
            <p v-if="busy === 'vote'" role="status">正在提交…</p>
          </template>
          <p v-else-if="profile?.banned" role="status" class="alert alert-warning">
            当前身份已暂停领取稿件。你仍可查看自己的投稿和申诉记录。
          </p>
          <div v-else class="start">
            <CircleCheck v-if="notice" :size="36" aria-hidden="true" />
            <Shuffle v-else :size="36" aria-hidden="true" />
            <h3 role="status">
              {{ notice || (enabled === false ? '本站暂未开放社区众审' : '一起挑选值得分享的好史') }}
            </h3>
            <template v-if="profile">
              <p>稿件尚未公开，请勿截图或转发。每次领取后有 10 分钟审阅时间。</p>
              <button type="button" class="btn btn-lg btn-primary" :disabled="!!busy" @click="claim">
                <Shuffle :size="16" aria-hidden="true" />
                {{ busy === 'claim' ? '正在分配…' : notice ? '再领一条' : '随机领取一条' }}
              </button>
            </template>
            <p v-else-if="busy" role="status">正在加载众审资料…</p>
            <button v-else type="button" class="btn" @click="refresh">重新检查</button>
          </div>
          <p v-if="error" class="alert alert-danger" role="alert">{{ error }}</p>
        </section>

        <section v-if="enabled" class="card rules" aria-labelledby="rules-title">
          <h2 id="rules-title">如何判断一条投稿？</h2>
          <p>内容完整、有趣且适合全年龄读者，投通过票。重复、广告或无实质内容，投拒绝票。</p>
          <p v-if="automatic">三票一致且总权重达到 3，普通文字和图片稿自动通过或拒绝。聊天记录、视频、分歧和风险稿件交管理员决定。</p>
          <p v-else>社区投票为管理员提供参考，所有稿件仍由管理员决定是否发布。</p>
        </section>
      </div>

      <aside v-if="profile" aria-label="众审贡献">
        <section class="card personal">
          <div class="bar">
            <h2>我的众审</h2>
            <button type="button" class="btn btn-ghost" aria-label="刷新众审资料" :disabled="!!busy" @click="refresh">
              <RefreshCw :size="16" aria-hidden="true" />
            </button>
          </div>
          <strong class="alias">{{ profile.alias }}</strong>
          <span class="badge badge-accent">{{ honor(profile.points) }}</span>
          <dl>
            <div><dt>积分</dt><dd>{{ profile.points }}</dd></div>
            <div><dt>投票</dt><dd>{{ profile.votes }}</dd></div>
            <div><dt>信誉权重</dt><dd>{{ profile.weight.toFixed(1) }}</dd></div>
            <div><dt>准确率</dt><dd>{{ profile.accuracy == null ? '—' : Math.round(profile.accuracy * 100) + '%' }}</dd></div>
          </dl>
          <details>
            <summary>积分和信誉怎么算？</summary>
            <p>只统计已结案的通过票和拒绝票。每次与结论一致计 2 分，不一致扣 1 分，最低显示 0 分。初始权重为 1，每次一致增加 0.1，不一致减少 0.1，范围为 0.5 到 1.5。</p>
            <p>积分达到 10、50、100 分，分别获得热心审史员、资深审史员、史库守望者称号。</p>
            <p>匿名身份保存在本浏览器的 Cookie 中，清除后无法恢复。</p>
          </details>
          <div id="appeals" ref="appeals" tabindex="-1">
            <CrowdAppeals :open="openAppeals" />
          </div>
        </section>
        <section class="card leaders">
          <h2><Trophy :size="18" aria-hidden="true" />匿名贡献榜</h2>
          <ol v-if="profile.leaders.length">
            <li v-for="(leader, i) in profile.leaders" :key="leader.alias">
              <span>{{ i + 1 }}</span>
              <strong>
                {{ leader.alias }}{{ leader.alias === profile.alias ? '（我）' : '' }}
                <small v-if="!i">{{ honor(leader.points) }}</small>
              </strong>
              <span>{{ leader.points }} 分</span>
            </li>
          </ol>
          <p v-else>还没有人上榜，等你来审第一条。</p>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.crowd { max-width: 1080px; padding-block: 30px 42px; }
h1, h2, h3, p, dl, dd, ol { margin: 0; }
h1, h2, .bar, .tags { display: flex; align-items: center; gap: 9px; }
h1 { font-size: 26px; letter-spacing: -0.03em; }
h2 { font-size: 17px; scroll-margin-top: 84px; }
h3 { font-size: 20px; }
h1 svg, h2 svg, .start > svg, .alias { color: var(--accent); }
p { color: var(--text-secondary); font-size: 14px; }
header p { margin-top: 6px; }
.layout, .workspace, aside { display: grid; gap: 16px; align-items: start; }
.layout { grid-template-columns: minmax(0, 1fr) 316px; margin-top: 20px; }
.workspace, aside { grid-template-columns: minmax(0, 1fr); }
.card { padding: 20px; }
.bar { justify-content: space-between; }
.bar button { padding: 0 10px; }
.start { display: grid; justify-items: center; text-align: center; gap: 12px; padding: 40px 0; }
.start > svg { margin-bottom: 5px; }
.start button { margin-top: 12px; }
article { overflow-wrap: anywhere; padding-block: 24px; }
.body { font-size: 17px; line-height: 1.9; color: var(--text); white-space: pre-wrap; }
article h3 { margin-bottom: 8px; }
.tags { flex-wrap: wrap; margin-top: 16px; }
.tags span { max-width: 100%; overflow-wrap: anywhere; }
.note { padding: 12px; font-size: 13px; border-radius: var(--radius-sm); background: var(--bg-subtle); }
.actions { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-top: 14px; }
.actions button { height: 44px; padding: 0 4px; }
.actions .approve { background: var(--success-soft); border-color: var(--success); }
.actions .reject { background: var(--danger-soft); border-color: var(--danger); }
.rules p, .leaders p, .work p[role], details p { margin-top: 10px; }
.alias { display: block; margin-block: 8px; overflow-wrap: anywhere; }
#appeals { scroll-margin-top: 84px; }
dl { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; padding: 14px; margin-top: 12px; background: var(--bg-subtle); border-radius: var(--radius-sm); }
dt, summary, details p { color: var(--text-secondary); font-size: 13px; }
dd { font: 600 20px var(--font-mono); }
summary { cursor: pointer; margin-top: 14px; }
ol { list-style: none; padding: 0; margin-top: 10px; }
li { display: grid; align-items: center; grid-template-columns: 20px 1fr auto; gap: 6px; padding: 10px 0; font-size: 13px; }
li + li { border-top: 1px solid var(--border); }
li:first-child > span:first-child { color: var(--warning); }
li strong { overflow-wrap: anywhere; }
small { display: block; color: var(--text-secondary); }
@media (max-width: 860px) {
  .layout { grid-template-columns: minmax(0, 1fr); }
  .crowd { max-width: 720px; padding: 18px 14px 24px; }
  h1 { font-size: 22px; }
  .card { padding: 16px; }
  .start { padding: 20px 0; }
}
@media (max-width: 530px) {
  .actions { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  h3, dd { font-size: 18px; }
}
</style>
