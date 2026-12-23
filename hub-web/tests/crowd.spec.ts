import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApp, nextTick, type App, type Component } from 'vue';
import { api, ApiError, HubApiClient } from '@/api/client';
import type { CrowdProfile, CrowdTask, HubMetaResponse } from '@/types/api';
import CrowdView from '@/views/CrowdView.vue';
import SubmitView from '@/views/SubmitView.vue';

const root = document.createElement('div');
let app: App | undefined;
const profile: CrowdProfile = {
  alias: '审史员-A', points: 10, weight: 1.3, votes: 7, accuracy: 0.8,
  leaders: [{ alias: '审史员-B', points: 100, votes: 50 }],
};
function exampleTask(): CrowdTask {
  return {
    ticket: 'test-ticket', expires_at: new Date(Date.now() + 600000).toISOString(),
    title: '一份投稿', text: '<img src="https://example.org">', tags: ['测试'],
  };
}
async function settle() {
  await nextTick();
  await Promise.resolve();
  await nextTick();
  await nextTick();
}
async function mount(component: Component, enabled = true, automatic = true, rich = false) {
  vi.spyOn(api, 'getMeta').mockResolvedValue({
    capabilities: { crowd_review: enabled, crowd_auto_resolve: automatic, crowd_all_submissions: rich },
    hub_id: 'test',
  } as HubMetaResponse);
  app = createApp(component);
  app.component('RouterLink', { template: '<a><slot /></a>' });
  document.body.append(root);
  app.mount(root);
  await settle();
}
function button(label: string) {
  const found = Array.from(root.querySelectorAll('button')).find(b => b.textContent?.includes(label));
  if (!found) throw new Error('Button not found: ' + label);
  return found;
}
async function edit(selector: string, value: string) {
  const el = root.querySelector<HTMLInputElement>(selector)!;
  el.value = value;
  el.dispatchEvent(new Event('input'));
  await settle();
}

afterEach(() => {
  app?.unmount();
  root.remove();
  window.history.replaceState(null, '', '/');
  app = undefined;
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('community review', () => {
  it('shows the full-pool notice for all submissions and binds the author cookie', async () => {
    const submit = vi.spyOn(api, 'createSubmission').mockResolvedValue({
      submission_id: 'new', status: 'pending', crowd_review: true,
    });
    await mount(SubmitView, true, true, true);
    expect(root.textContent).toContain('投稿将进入社区众审');
    expect(root.querySelector('.crowd-consent input')).toBeNull();
    button('纯文本').click();
    await settle();
    await edit('textarea', '一条匿名文字稿');
    button('提交至审核队列').click();
    await settle();
    expect(submit).toHaveBeenCalledWith(expect.objectContaining({ crowd_review: true }));
  });

  it('loads protected attachments before voting, then revokes the object URL', async () => {
    vi.spyOn(api, 'getCrowdProfile').mockResolvedValue(profile);
    const claim = vi.spyOn(api, 'getCrowdTask').mockResolvedValue({task: {
      ...exampleTask(), parts: [{kind: 'speaker', text: '群友1'}, {kind: 'image', slot: 0}],
      staff_final: true,
    }});
    const fetch = vi.spyOn(api, 'crowdMedia').mockResolvedValue(new Blob(['preview']));
    vi.spyOn(api, 'voteCrowd').mockResolvedValue({ok: true});
    const revoke = vi.fn();
    vi.stubGlobal('URL', class extends URL {
      static createObjectURL = () => 'blob:test';
      static revokeObjectURL = revoke;
    });
    try {
      await mount(CrowdView, true, true, true);
      button('随机领取').click();
      await settle();
      expect(claim).toHaveBeenCalledWith(true);
      expect(fetch).toHaveBeenCalledWith('test-ticket', 0, expect.any(AbortSignal));
      expect(button('通过').disabled).toBe(true);
      expect(root.textContent).toContain('群友1');
      root.querySelector('article img')!.dispatchEvent(new Event('load'));
      await settle();
      expect(button('通过').disabled).toBe(false);
      button('通过').click();
      await settle();
      expect(revoke).toHaveBeenCalledWith('blob:test');
    } finally {
      vi.unstubAllGlobals();
    }
  });
  it('sends only the anonymous cookie, never a privileged JWT or a ticket in URLs', async () => {
    const fetchImpl = vi.fn(async (_url: RequestInfo | URL, _options?: RequestInit) => new Response('{}'));
    const client = new HubApiClient({ baseUrl: 'https://api.example', fetchImpl, getToken: () => 'admin' });
    await client.getCrowdProfile();
    await client.getCrowdTask();
    await client.voteCrowd('test-ticket', 'approve');
    await client.createSubmission({ blocks: [], crowd_review: true });
    expect(fetchImpl.mock.calls.map(([url]) => url)).toEqual([
      'https://api.example/api/v1/crowd/me', 'https://api.example/api/v1/crowd/next',
      'https://api.example/api/v1/crowd/vote', 'https://api.example/api/v1/submissions',
    ]);
    for (const [, init] of fetchImpl.mock.calls) {
      expect(init).toMatchObject({ credentials: 'include', cache: 'no-store', redirect: 'error' });
      expect(init?.headers).not.toHaveProperty('Authorization');
    }
    expect(fetchImpl.mock.calls[1][1]).toMatchObject({ method: 'POST', body: '{}' });
    expect(JSON.parse(String(fetchImpl.mock.calls[2][1]?.body))).toEqual({ ticket: 'test-ticket', decision: 'approve' });
    await client.createSubmission({ blocks: [] });
    expect(fetchImpl.mock.calls[4][1]?.credentials).toBeUndefined();
  });

  it('does not create review identities or claim drafts on a legacy server', async () => {
    const me = vi.spyOn(api, 'getCrowdProfile');
    const claim = vi.spyOn(api, 'getCrowdTask');
    await mount(CrowdView, false);
    expect(root.textContent).toContain('暂未开放');
    expect(me).not.toHaveBeenCalled();
    expect(claim).not.toHaveBeenCalled();
  });

  it.each([
    ['通过', 'approve'], ['拒绝', 'reject'], ['跳过', 'skip'], ['风险转交', 'risk'],
  ])('submits %s exactly once and clears the unpublished draft', async (label, decision) => {
    const me = vi.spyOn(api, 'getCrowdProfile').mockResolvedValue(profile);
    const task = { ...exampleTask(), other_votes: 'never show', attribution: 'hidden identity' };
    const claim = vi.spyOn(api, 'getCrowdTask').mockResolvedValue({ task });
    const vote = vi.spyOn(api, 'voteCrowd').mockResolvedValue({ ok: true });
    await mount(CrowdView);
    expect(root.textContent).toContain('热心审史员');
    expect(root.textContent).toContain('审史员-B');
    expect(claim).not.toHaveBeenCalled();
    button('随机领取').click();
    await settle();
    expect(root.textContent).toContain(task.text);
    expect(root.querySelector('article img')).toBeNull();
    expect(root.innerHTML).not.toMatch(/test-ticket|never show|hidden identity/);
    const btn = button(label);
    btn.click();
    btn.click();
    await settle();
    expect(vote).toHaveBeenCalledTimes(1);
    expect(vote).toHaveBeenCalledWith(task.ticket, decision);
    expect(root.textContent).not.toContain(task.text);
    expect(root.textContent).toContain('再领一条');
    expect(me).toHaveBeenCalledTimes(2);
  });

  it('discards a stale ticket, shows an empty queue and honors manual-only mode', async () => {
    vi.spyOn(api, 'getCrowdProfile').mockResolvedValue(profile);
    vi.spyOn(api, 'getCrowdTask').mockResolvedValueOnce({ task: exampleTask() }).mockResolvedValue({ task: null });
    vi.spyOn(api, 'voteCrowd').mockRejectedValue(new ApiError('gone', 409));
    await mount(CrowdView, true, false);
    expect(root.textContent).toContain('管理员决定是否发布');
    expect(root.textContent).not.toContain('自动通过');
    button('随机领取').click();
    await settle();
    button('通过').click();
    await settle();
    expect(root.querySelector('article')).toBeNull();
    expect(root.querySelector('[role=alert]')?.textContent).toContain('过期');
    button('随机领取').click();
    await settle();
    expect(root.textContent).toContain('暂时没有');
  });

  it('removes an expired preview without voting', async () => {
    vi.useFakeTimers();
    vi.spyOn(api, 'getCrowdProfile').mockResolvedValue(profile);
    vi.spyOn(api, 'getCrowdTask').mockResolvedValue({ task: exampleTask() });
    const vote = vi.spyOn(api, 'voteCrowd');
    await mount(CrowdView);
    button('随机领取').click();
    await settle();
    expect(root.querySelector('article')).not.toBeNull();
    vi.advanceTimersByTime(600000);
    await settle();
    expect(root.querySelector('article')).toBeNull();
    expect(root.textContent).toContain('到期');
    expect(vote).not.toHaveBeenCalled();
  });

  it('shows suspended reviewers their own profile but no claim button', async () => {
    vi.spyOn(api, 'getCrowdProfile').mockResolvedValue({ ...profile, banned: true });
    await mount(CrowdView);
    expect(root.textContent).toContain('暂停领取');
    expect(root.textContent).toContain(profile.alias);
    expect(root.querySelector('.work button')).toBeNull();
  });

  it('opens the author appeal from the submission link without claiming any draft', async () => {
    window.history.replaceState(null, '', '/crowd#appeals');
    vi.spyOn(api, 'getCrowdProfile').mockResolvedValue(profile);
    const claim = vi.spyOn(api, 'getCrowdTask');
    const load = vi.spyOn(api, 'myCrowdSubmissions').mockResolvedValue({
      items: [{
        id: 'test-post', title: '原投稿', status: 'rejected', can_appeal: true,
        created_at: '2026-12-22T00:00:00Z',
      }], has_more: false,
    });
    const appeal = vi.spyOn(api, 'appealCrowdSubmission').mockResolvedValue({ ok: true });
    await mount(CrowdView);
    expect(root.querySelector<HTMLDetailsElement>('#appeals details')?.open).toBe(true);
    await vi.waitFor(() => expect(load).toHaveBeenCalledWith(0));
    button('申请人工复核').click();
    await settle();
    expect(appeal).toHaveBeenCalledWith('test-post');
    expect(root.textContent).toContain('人工复核中');
    expect(claim).not.toHaveBeenCalled();
  });

  it('requires separate consent for each anonymous plain-text draft', async () => {
    const submit = vi.spyOn(api, 'createSubmission').mockResolvedValue({
      submission_id: 'abc', status: 'pending', crowd_review: true,
    });
    await mount(SubmitView);
    const consent = () => root.querySelector<HTMLInputElement>('.crowd-consent input');
    expect(consent()).toBeNull();
    button('纯文本').click();
    await settle();
    expect(consent()?.checked).toBe(false);
    consent()!.click();
    await settle();
    await edit('input[placeholder="匿名网友"]', '一个名字');
    expect(consent()?.disabled).toBe(true);
    await edit('input[placeholder="匿名网友"]', '');
    expect(consent()?.checked).toBe(false);
    await edit('textarea', '一条原创段子');
    consent()!.click();
    await settle();
    button('提交至审核队列').click();
    await settle();
    expect(submit).toHaveBeenCalledWith(expect.objectContaining({ crowd_review: true }));
    expect(root.textContent).toContain('社区成员将独立审核');
    expect(root.textContent).toContain('查看投稿与申诉');
    button('再投一条').click();
    await settle();
    expect(consent()?.checked).toBe(false);
  });
});
