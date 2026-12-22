import type { HubLimits, MemeItem } from '@/types/api';
import { safeHttpUrl } from '@/utils/format';

const MAX_BYTES = 8 * 1024 * 1024;
const MAX_SECONDS = 15;

export function videoLimits(limits?: HubLimits) {
  return {
    bytes: Math.min(limits?.max_video_bytes ?? MAX_BYTES, MAX_BYTES),
    seconds: Math.min(limits?.max_video_seconds ?? MAX_SECONDS, MAX_SECONDS),
  };
}

export function videoSharePage(item: MemeItem): string | null {
  const block = item.blocks.find(b => b.type === 'video_file');
  return safeHttpUrl(block?.play_page_url);
}

// The browser can check the container and duration. The Hub verifies codecs and streams.
export async function validateClip(file: File, limits: ReturnType<typeof videoLimits>) {
  if (file.size > limits.bytes) {
    throw new Error(`文件超过 ${limits.bytes / 1024 / 1024} MiB`);
  }
  if (!/\.mp4$/i.test(file.name) || (file.type && file.type !== 'video/mp4')
      || await file.slice(4, 8).text() !== 'ftyp') {
    throw new Error('请上传 MP4 格式的视频');
  }
  const video = document.createElement('video');
  const src = URL.createObjectURL(file);
  try {
    await new Promise<void>((resolve, reject) => {
      const fail = () => reject(new Error('无法读取视频信息，请检查是否为 H.264 MP4'));
      const timer = window.setTimeout(fail, 10000);
      video.onloadedmetadata = () => {
        window.clearTimeout(timer);
        if (!video.videoWidth || !video.videoHeight || !Number.isFinite(video.duration) || video.duration <= 0) {
          fail();
        } else if (video.duration > limits.seconds) {
          reject(new Error(`时长不得超过 ${limits.seconds} 秒`));
        } else {
          resolve();
        }
      };
      video.onerror = () => {
        window.clearTimeout(timer);
        fail();
      };
      video.preload = 'metadata';
      video.src = src;
    });
  } finally {
    video.onloadedmetadata = video.onerror = null;
    video.removeAttribute('src');
    URL.revokeObjectURL(src);
  }
}
