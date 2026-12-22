import { createApp, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/api/client';
import type { HubMetaResponse, MemeItem } from '@/types/api';
import BlockRenderer from '@/components/BlockRenderer.vue';
import SubmitView from '@/views/SubmitView.vue';
import { validateClip, videoLimits, videoSharePage } from '@/utils/video';

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

function clip(size = 4000, magic = 'ftyp') {
  const file = new File([], 'sample.mp4', { type: 'video/mp4' });
  Object.defineProperties(file, {
    size: { value: size },
    slice: { value: () => ({ text: async () => magic }) },
  });
  return file;
}

function metadata(duration: number) {
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL() { return 'blob:clip'; }
    static revokeObjectURL() {}
  });
  vi.spyOn(HTMLMediaElement.prototype, 'src', 'set').mockImplementation(function (this: HTMLVideoElement) {
    Object.defineProperties(this, {
      duration: { value: duration }, videoWidth: { value: 1280 }, videoHeight: { value: 720 },
    });
    queueMicrotask(() => this.dispatchEvent(new Event('loadedmetadata')));
  });
}

describe('短视频', () => {
  it('checks magic, size, and duration before upload', async () => {
    const limits = videoLimits();
    expect(limits).toEqual({ bytes: 8388608, seconds: 15 });
    await expect(validateClip(clip(limits.bytes + 1), limits)).rejects.toThrow('MiB');
    await expect(validateClip(clip(1, 'oops'), limits)).rejects.toThrow('MP4');
    metadata(15.01);
    await expect(validateClip(clip(), limits)).rejects.toThrow('15 秒');
  });

  it('uses the signed media URL only for playback and the page for sharing', () => {
    const item: MemeItem = {
      id: 'm1', tags: [], nsfw_level: 1, blocks: [
        { type: 'video_file', url: '/api/v1/admin/media/m1?exp=42&sig=test', play_page_url: 'https://test.example/m/m1' },
        { type: 'video_file', url: 'javascript:bad' },
      ],
    };
    const root = document.createElement('div');
    const app = createApp(BlockRenderer, { blocks: item.blocks, adminContext: true });
    app.mount(root);
    try {
      expect(root.querySelectorAll('video')).toHaveLength(1);
      const video = root.querySelector('video')!;
      expect(video.controls).toBe(true);
      expect(video.preload).toBe('none');
      expect(video.getAttribute('src')).toMatch(/\/api\/v1\/admin\/media\/m1\?exp=42&sig=test$/);
      expect(videoSharePage(item)).toBe('https://test.example/m/m1');
    } finally {
      app.unmount();
    }
  });

  it('enables the tab via metadata and exchanges separate tokens for upload and submission', async () => {
    vi.stubEnv('VITE_TURNSTILE_SITE_KEY', 'test-site');
    let verified!: (token: string) => void;
    const turnstile: NonNullable<Window['turnstile']> = {
      render(_el, opts) {
        verified = opts.callback!;
        verified('first');
        return 'test';
      },
      reset: vi.fn(),
      remove: vi.fn(),
    };
    vi.stubGlobal('turnstile', turnstile);
    vi.spyOn(api, 'getMeta').mockResolvedValue({
      capabilities: { video_file: true }, limits: { max_video_bytes: 5242880, max_video_seconds: 10 },
    } as HubMetaResponse);
    const upload = vi.spyOn(api, 'uploadSubmissionMedia').mockResolvedValue({
      duplicate: false, media_id: 'm1', mime: 'video/mp4',
    });
    const submit = vi.spyOn(api, 'createSubmission').mockResolvedValue({ submission_id: 's1', status: 'pending' });
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/', component: SubmitView }],
    });
    await router.push('/');
    const root = document.createElement('div');
    const app = createApp(SubmitView).use(router);
    app.mount(root);
    try {
      expect(root.textContent).not.toContain('MP4 短视频');
      await vi.waitFor(() => expect(root.textContent).toContain('MP4 短视频'));
      Array.from(root.querySelectorAll<HTMLButtonElement>('.mode-tab'))
        .find(btn => btn.textContent?.includes('MP4'))!.click();
      await nextTick();
      expect(root.textContent).toContain('10 秒');
      expect(root.textContent).toContain('5 MiB');
      metadata(10);
      const input = root.querySelector('input[type=file]')!;
      const file = clip();
      Object.defineProperty(input, 'files', { value: [file] });
      input.dispatchEvent(new Event('change'));
      await vi.waitFor(() => expect(upload).toHaveBeenCalledWith(file, 'first'));
      expect(turnstile.reset).toHaveBeenCalledOnce();
      const byline = root.querySelector<HTMLInputElement>('input[placeholder="匿名网友"]')!;
      byline.value = '署名测试';
      byline.dispatchEvent(new Event('input'));
      root.querySelector<HTMLButtonElement>('.submit-footer button')!.click();
      await nextTick();
      expect(submit).not.toHaveBeenCalled();
      verified('second');
      await vi.waitFor(() => expect(submit).toHaveBeenCalledWith(expect.objectContaining({
        blocks: [{ type: 'video_file', media_id: 'm1' }],
        turnstile_token: 'second',
        attribution: { submitter_name: '署名测试', origin_label: 'Web 投稿' },
      })));
    } finally {
      app.unmount();
    }
  });
});
