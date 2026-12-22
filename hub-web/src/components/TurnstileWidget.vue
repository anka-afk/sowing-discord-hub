<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { ShieldCheck } from 'lucide-vue-next';

declare global {
  interface Window {
    turnstile?: {
      render: (
        el: HTMLElement,
        opts: {
          sitekey: string;
          callback?: (token: string) => void;
          'expired-callback'?: () => void;
          'error-callback'?: () => void;
          theme?: 'light' | 'dark' | 'auto';
        },
      ) => string;
      reset: (widgetId?: string) => void;
      remove: (widgetId?: string) => void;
    };
  }
}

const props = defineProps<{
  siteKey?: string;
}>();

const resolvedSiteKey = props.siteKey ?? (import.meta.env.VITE_TURNSTILE_SITE_KEY || '').trim();
const isDevBypass = !resolvedSiteKey;
const containerRef = ref<HTMLElement | null>(null);
const widgetId = ref<string | null>(null);
const statusText = ref(isDevBypass ? '开发环境未配置 SiteKey，已自动降级放行' : '正在加载人机验证…');

function loadTurnstileScript(): Promise<void> {
  if (window.turnstile) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>('script[data-cf-turnstile="1"]');
    if (existing) {
      existing.addEventListener('load', () => resolve(), { once: true });
      existing.addEventListener('error', () => reject(new Error('Turnstile 加载失败')), { once: true });
      return;
    }
    const script = document.createElement('script');
    script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
    script.async = true;
    script.defer = true;
    script.dataset.cfTurnstile = '1';
    script.onload = () => resolve();
    script.onerror = () => reject(new Error('Turnstile 脚本加载失败'));
    document.head.appendChild(script);
  });
}

let token = '';
let loadFailed = false;
let pending: { resolve: () => void; reject: (err: Error) => void } | undefined;

function invalidate() {
  token = '';
  pending?.reject(new Error('人机验证未完成，请重新验证'));
}

// Each upload and the final submission are verified separately. Never reuse a
// token, even on a network failure where the server may have consumed it.
async function takeToken(): Promise<string> {
  if (isDevBypass) return 'dev-bypass-token';
  if (loadFailed) throw new Error(statusText.value);
  if (pending) throw new Error('请等待上一次验证结束');
  if (!token) {
    containerRef.value?.scrollIntoView?.({ block: 'nearest' });
    const timeout = window.setTimeout(invalidate, 90000);
    try {
      await new Promise<void>((resolve, reject) => { pending = { resolve, reject }; });
    } finally {
      window.clearTimeout(timeout);
      pending = undefined;
    }
  }
  if (!token) throw new Error('人机验证已过期');
  const result = token;
  token = '';
  return result;
}

function reset() {
  if (widgetId.value && window.turnstile) {
    token = '';
    window.turnstile.reset(widgetId.value);
  }
}

defineExpose({ takeToken, reset });

onMounted(async () => {
  if (isDevBypass) return;
  try {
    await loadTurnstileScript();
    if (containerRef.value && window.turnstile) {
      statusText.value = '';
      widgetId.value = window.turnstile.render(containerRef.value, {
        sitekey: resolvedSiteKey,
        theme: 'auto',
        callback: (value: string) => {
          statusText.value = '';
          token = value;
          pending?.resolve();
        },
        'expired-callback': invalidate,
        'error-callback': () => {
          statusText.value = '验证加载失败，请刷新重试';
          invalidate();
        },
      });
    }
  } catch {
    loadFailed = true;
    statusText.value = 'Turnstile 脚本不可达，请检查网络或配置';
    invalidate();
  }
});

onBeforeUnmount(() => {
  invalidate();
  if (widgetId.value && window.turnstile) {
    try {
      window.turnstile.remove(widgetId.value);
      widgetId.value = null;
    } catch {
      // ignore
    }
  }
});
</script>

<template>
  <div class="turnstile-box">
    <div v-if="isDevBypass" class="dev-bypass">
      <ShieldCheck :size="16" class="dev-icon" />
      <span>Cloudflare Turnstile（开发模式自动放行）</span>
    </div>
    <template v-else>
      <div ref="containerRef" />
      <p v-if="statusText" class="muted status-text">{{ statusText }}</p>
    </template>
  </div>
</template>

<style scoped>
.turnstile-box {
  display: inline-flex;
  flex-direction: column;
  gap: 6px;
}

.dev-bypass {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  border: 1px dashed var(--border-strong);
  background: var(--bg-subtle);
  font-size: 13px;
  color: var(--text-secondary);
}

.dev-icon {
  color: var(--success);
}

.status-text {
  margin: 0;
  font-size: 12.5px;
}
</style>
