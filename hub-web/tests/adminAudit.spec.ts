import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApp, nextTick, type App } from 'vue';
import { api, ApiError } from '@/api/client';
import { RouterLink } from 'vue-router';
import { useAuth } from '@/composables/useAuth';
import AdminView from '@/views/AdminView.vue';
import type { AdminQueueItem } from '@/types/api';

let app: App;
const root = document.createElement('div');

async function flush() {
  await Promise.resolve();
  await nextTick();
  await nextTick();
}

async function mount(role: 'moderator' | 'auditor' | 'super_admin', auditLogs = true, extra: Partial<AdminQueueItem> = {}) {
  useAuth().setSession({
    access_token: 'test-only', token_type: 'bearer',
    admin: { id: 'test', username: 'test', role },
  });
  vi.spyOn(api, 'getMeta').mockResolvedValue({
    capabilities: { video_file: false, feedback: true, audit_logs: auditLogs, crowd_review: auditLogs }, tags: [],
    hub_id: 'test', hub_name: 'Test Hub', schema_version: '1.0',
    limits: {
      max_image_bytes: 10485760, max_gif_bytes: 5242880, max_images_per_submission: 20,
      max_chat_nodes: 50, max_chat_depth: 3,
    },
  });
  vi.spyOn(api, 'getAdminStats').mockResolvedValue({});
  vi.spyOn(api, 'getAdminQueue').mockResolvedValue({
    items: [{
      id: 'card', review_epoch: 2, title: '待审核稿件', tags: [], nsfw_level: 0,
      blocks: [{ type: 'text', text: '内容' }],
      ...extra,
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
  it('requires a super administrator to confirm suspension before changing voting access', async () => {
    await mount('super_admin');
    const button = (text: string) => Array.from(root.querySelectorAll('button')).find(btn => btn.textContent?.includes(text))!;
    const load = vi.spyOn(api, 'getCrowdMembers').mockResolvedValue({
      items: [{ alias: '审史员-A', matched: 3, missed: 4, votes: 7, decision: null, banned: false }], has_more: false,
    });
    const restrict = vi.spyOn(api, 'restrictCrowdMember').mockResolvedValue({ ok: true });
    button('审计').click();
    await flush();
    root.querySelector('summary')!.click();
    await vi.waitFor(() => expect(load).toHaveBeenCalledWith('', 0));
    button('暂停投票').click();
    await flush();
    expect(restrict).not.toHaveBeenCalled();
    button('确认暂停').click();
    await flush();
    expect(restrict).toHaveBeenCalledWith('审史员-A', true);
    expect(root.textContent).toContain('恢复投票');
  });

  it('shows the arbitration counts and risk warning to trusted moderators', async () => {
    await mount('moderator', true, { crowd: { state: 'arbitration', approve: 1, reject: 0, risk: 1 } });
    expect(root.textContent).toContain('众审转交仲裁');
    expect(root.textContent).toContain('风险 1');
    expect(root.textContent).toContain('请先核查隐私');
  });

  it('announces a submission appeal without showing past votes', async () => {
    await mount('moderator', true, {
      status: 'pending_recheck', crowd_appeal: true,
      crowd: { state: 'resolved', approve: 0, reject: 3, risk: 0 },
    });
    expect(root.textContent).toContain('众审申诉');
    expect(root.textContent).not.toContain('拒绝 3');
  });

  it('keeps moderation available without showing audit on a legacy server', async () => {
    await mount('moderator', false);
    expect(Array.from(root.querySelectorAll('input')).some(el => el.value === '待审核稿件')).toBe(true);
    expect(root.textContent).not.toContain('审计');
    expect(api.getAuditLogs).not.toHaveBeenCalled();
  });

  it('shows only audit records to auditors and paginates filtered results', async () => {
    await mount('auditor');
    expect(api.getAdminQueue).not.toHaveBeenCalled();
    expect(api.getAdminStats).not.toHaveBeenCalled();
    expect(root.textContent).toContain('团队审计记录');
    expect(root.textContent).not.toContain('管理审史员');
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
    expect(root.textContent).not.toContain('管理审史员');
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
