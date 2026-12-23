<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { api } from '@/api/client';
import type { CrowdTask } from '@/types/api';

const props = defineProps<{ task: CrowdTask }>();
const emit = defineEmits<{ ready: [value: boolean] }>();
const urls = ref<Record<number, string>>({});
const loaded = ref(new Set<number>());
const failed = ref(false);
const slots = (props.task.parts ?? []).flatMap(p => 'slot' in p ? [p.slot] : []);
let controller: AbortController | undefined;

function release() {
  controller?.abort();
  for (const url of Object.values(urls.value)) URL.revokeObjectURL(url);
  urls.value = {};
  loaded.value.clear();
}

function decoded(slot: number) {
  loaded.value.add(slot);
  if (!failed.value && loaded.value.size === slots.length) emit('ready', true);
}

function unavailable() {
  failed.value = true;
  emit('ready', false);
}

async function load() {
  release();
  if (!slots.length) return;
  failed.value = false;
  emit('ready', false);
  controller = new AbortController();
  const { signal } = controller;
  try {
    for (const slot of slots) {
      const blob = await api.crowdMedia(props.task.ticket, slot, signal);
      if (signal.aborted) return;
      urls.value[slot] = URL.createObjectURL(blob);
    }
  } catch {
    if (!signal.aborted) unavailable();
  }
}

onMounted(load);
onBeforeUnmount(release);
</script>

<template>
  <div class="review-parts">
    <template v-for="(part, i) in task.parts" :key="i">
      <template v-if="'slot' in part">
        <video v-if="urls[part.slot] && part.kind === 'video'" :src="urls[part.slot]" controls
          preload="metadata" playsinline @loadedmetadata="decoded(part.slot)" @error="unavailable" />
        <img v-else-if="urls[part.slot]" :src="urls[part.slot]" :alt="'待审图片 ' + (part.slot + 1)"
          referrerpolicy="no-referrer" @load="decoded(part.slot)" @error="unavailable" />
      </template>
      <strong v-else-if="part.kind === 'speaker'">{{ part.text }}</strong>
      <p v-else>{{ part.text }}</p>
    </template>
    <div v-if="failed" role="alert">
      附件未能完整加载。可重试、跳过或转交管理员。
      <button class="btn btn-sm" type="button" @click="load">重试</button>
    </div>
    <small v-else-if="slots.length > loaded.size" role="status">加载附件中 · {{ loaded.size }} / {{ slots.length }}</small>
  </div>
</template>

<style scoped>
.review-parts { display: grid; gap: 10px; min-width: 0; margin-block: 12px; }
.review-parts > * { min-width: 0; }
p { margin: 0; white-space: pre-wrap; line-height: 1.7; overflow-wrap: anywhere; color: var(--text); }
strong { color: var(--accent); font-size: 14px; margin-top: 6px; }
img, video { max-width: 100%; height: auto; border-radius: 10px; justify-self: center; }
small { color: var(--text-secondary); }
</style>
