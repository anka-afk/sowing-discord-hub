import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApp, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';
import { api, HubApiClient } from '@/api/client';
import AppHeader from '@/components/AppHeader.vue';
import type { HubMetaResponse, LeaderboardResponse } from '@/types/api';
import LeaderboardView from '@/views/LeaderboardView.vue';

afterEach(() => vi.restoreAllMocks());

describe('史王排行榜', () => {
  it.each([undefined, true])('gates both navigation menus on server capability %s', async (leaderboard) => {
    vi.spyOn(api, 'getMeta').mockResolvedValue({
      capabilities: { leaderboard, crowd_review: leaderboard },
    } as HubMetaResponse);
    const router = createRouter({
      history: createMemoryHistory(),
      routes: ['/', '/leaderboard', '/crowd', '/admin', '/submit'].map(path => ({ path, component: AppHeader })),
    });
    await router.push('/');
    const root = document.createElement('div');
    const app = createApp(AppHeader).use(router);
    app.mount(root);
    try {
      await nextTick();
      await nextTick();
      expect(root.querySelectorAll('a[href="/leaderboard"]')).toHaveLength(leaderboard ? 2 : 0);
      expect(root.querySelectorAll('a[href="/crowd"]')).toHaveLength(leaderboard ? 2 : 0);
      expect(root.querySelectorAll('a[href="/submit"]')).toHaveLength(2);
    } finally {
      app.unmount();
    }
  });

  it('requests the correct public endpoint, including a level of zero', async () => {
    const fetchImpl = vi.fn(async (_url: RequestInfo | URL, _options?: RequestInit) =>
      new Response(JSON.stringify({ entries: [] })),
    );
    const client = new HubApiClient({ baseUrl: 'https://test.example', fetchImpl });
    await client.getLeaderboard('week', 0);
    const [url, options] = fetchImpl.mock.calls[0];
    expect(url).toBe('https://test.example/api/v1/leaderboard?period=week&max_nsfw=0');
    expect(options?.headers).toEqual({});
  });

  it('shows period scores, handles rating changes, and ignores a late day response', async () => {
    const week: LeaderboardResponse = {
      period: 'week',
      starts_at: '2026-12-21T00:00:00+08:00',
      as_of: '2026-12-23T00:30:00+08:00',
      entries: [{
        item: { id: 'm1', title: '本周之星', tags: [], nsfw_level: 1, score: 98, blocks: [] },
        likes: 4, dislikes: 0, score: 51.01,
      }],
    };
    let resolveDay!: (data: LeaderboardResponse) => void;
    const request = vi.spyOn(api, 'getLeaderboard')
      .mockImplementationOnce(() => new Promise(resolve => { resolveDay = resolve; }))
      .mockResolvedValueOnce(week)
      .mockRejectedValueOnce(new Error('网络错误'))
      .mockResolvedValueOnce({ ...week, entries: [] });
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/leaderboard', component: LeaderboardView },
        { path: '/m/:id', name: 'detail', component: { template: '<div />' } },
        { path: '/', component: { template: '<div />' } },
      ],
    });
    await router.push('/leaderboard');
    const root = document.createElement('div');
    const app = createApp(LeaderboardView).use(router);
    app.mount(root);
    try {
      expect(request).toHaveBeenCalledWith('day', 1);
      expect(root.querySelectorAll('nav [aria-current="page"]')).toHaveLength(1);
      await router.push('/leaderboard?period=week');
      resolveDay({ ...week, period: 'day', entries: [] });
      await nextTick();
      await nextTick();
      expect(root.querySelector('nav [aria-current="page"]')?.textContent).toBe('周榜');
      expect(root.querySelector('li a')?.getAttribute('href')).toBe('/m/m1');
      expect(root.querySelector('.score')?.textContent).toBe('51.01');

      const select = root.querySelector('select')!;
      select.value = '0';
      select.dispatchEvent(new Event('change'));
      await vi.waitFor(() => expect(root.textContent).toContain('网络错误'));
      expect(request).toHaveBeenCalledWith('week', 0);
      expect(root.querySelector('li')).toBeNull();
      root.querySelector('button')!.click();
      await vi.waitFor(() => expect(root.textContent).toContain('本周还没有'));
    } finally {
      app.unmount();
    }
  });
});
