import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApp, nextTick, type App } from 'vue';
import { api, ApiError } from '@/api/client';
import { RouterLink } from 'vue-router';
import { useAuth } from '@/composables/useAuth';
import AdminView from '@/views/AdminView.vue';

let app: App;
const root = document.createElement('div');

async function flush() {
  await Promise.resolve();
  await nextTick();
  await nextTick();
}

async function mount(role: 'moderator' | 'auditor') {
  useAuth().setSession({
    access_token: 'test-only', token_type: 'bearer',
    admin: { id: 'test', username: 'test', role },
  });
  vi.spyOn(api, 'getMeta').mockRejectedValue(new Error('offline'));
  vi.spyOn(api, 'getAdminStats').mockResolvedValue({});
  vi.spyOn(api, 'getAdminQueue').mockResolvedValue({
    items: [{
      id: 'card', review_epoch: 2, title: '待审核稿件', tags: [], nsfw_level: 0,
      blocks: [{ type: 'text', text: '内容' }],
    }],
  });
  vi.spyOn(api, 'getAuditLogs').mockResolvedValue({
    scope: role === 'auditor' ? 'team' : 'personal', has_more: true,
    items: [{
      id: 'audit', admin_id: 'test', admin_username: 'test', action: 'review_reject',
      target_id: 'item', target_type: 'item', detail: { reason: 'duplicate' },
      created_at: '2026-11-01T01:01:01Z',
    }],
  });
  app = createApp(AdminView);
  app.component('RouterLink', RouterLink);
  app.mount(root);
  await flush();
}

afterEach(() => {
  app.unmount();
  useAuth().clearSession();
  vi.restoreAllMocks();
});

describe('audit workspace', () => {
  it('shows only audit records to auditors and paginates filtered results', async () => {
    await mount('auditor');
    expect(api.getAdminQueue).not.toHaveBeenCalled();
    expect(api.getAdminStats).not.toHaveBeenCalled();
    expect(root.textContent).toContain('团队审计记录');
    expect(root.textContent).toContain('重复');
    expect(root.textContent).not.toContain('Kill Switch');
    const username = root.querySelector('input')!;
    username.value = 'alice';
    username.dispatchEvent(new Event('input'));
    root.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
    await flush();
    expect(api.getAuditLogs).toHaveBeenLastCalledWith(expect.objectContaining({ username: 'alice', offset: 0 }));
    root.querySelector<HTMLButtonElement>('footer button:last-child')!.click();
    await flush();
    expect(api.getAuditLogs).toHaveBeenLastCalledWith(expect.objectContaining({ username: 'alice', offset: 20 }));
  });

  it('does not dispatch review shortcuts while moderators view personal history', async () => {
    await mount('moderator');
    const review = vi.spyOn(api, 'reviewItem');
    Array.from(root.querySelectorAll('button')).find((btn) => btn.textContent?.includes('审计'))!.click();
    await flush();
    expect(root.textContent).toContain('我的审核记录');
    expect(root.textContent).not.toContain('Kill Switch');
    expect(root.querySelector('input[placeholder="完整账号"]')).toBeNull();
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a' }));
    expect(review).not.toHaveBeenCalled();
  });

  it('submits the review epoch and drops a stale card on conflict', async () => {
    await mount('moderator');
    const review = vi.spyOn(api, 'reviewItem').mockRejectedValue(new ApiError('changed', 409));
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a' }));
    await flush();
    expect(review).toHaveBeenCalledWith('card', expect.objectContaining({ expected_review_epoch: 2 }));
    expect(root.textContent).toContain('当前队列已全部清空');
  });
});
