<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Settings, Status } from '../api/api'
import Icon from '../ui/Icon.vue'
import { press } from '../ui/usePress'
import { MODES, isProvider, isServer } from './jobs'
import type { JobInfo } from './jobs'

const props = defineProps<{ job: JobInfo; settings: Settings; status?: Status; failed?: boolean; download: () => Promise<void> }>()
const emit = defineEmits<{ edit: [] }>()

const mode = computed(() => props.settings[`${props.job.id}_mode`])
const loading = computed(() => props.status?.downloading === props.job.id)
const ready = computed(() => props.status?.ready[props.job.id])
const state = computed(() => {
  if (mode.value === 'off') return { tone: '', text: 'Off', message: 'This step is skipped.' }
  if (loading.value) return { tone: '', text: 'Downloading', message: 'This can take several minutes. You can leave this page.' }
  if (!props.status) return props.failed ? { tone: 'error', text: 'Unknown', message: 'The state could not be read.' } : { tone: '', text: 'Checking', message: 'Asking for its state.' }
  if (ready.value) return { tone: 'positive', text: 'Ready', message: 'Ready to use.' }
  return mode.value === 'builtin'
    ? { tone: 'error', text: 'Not ready', message: 'Download the model before you use it.' }
    : { tone: 'error', text: 'Not ready', message: 'The server did not answer. Check its address, key and model.' }
})
const facts = computed(() => {
  const { job: { id, builtin }, settings } = props
  if (!isServer(mode.value)) return [['Model', mode.value === 'off' ? 'None' : builtin]]
  return [
    ['Address', settings[`${id}_url`] || (isProvider(mode.value) ? "The provider's own" : 'Not set')],
    ['Model', settings[`${id}_model`] || "The server's own"],
    ['Key', settings[`${id}_token_set`] ? 'Saved' : 'Not saved'],
  ]
})
const button = ref<HTMLButtonElement>()
const start = () => press(button.value!, props.download, { lazy: true, loading: 'Starting', done: 'Started' })
</script>

<template>
  <article class="panel card">
    <header class="row">
      <div class="grow titles">
        <h3>{{ job.label }}</h3>
        <p class="small muted">{{ job.about }}</p>
      </div>
      <button class="icon-button" type="button" aria-haspopup="dialog" :aria-label="`Edit ${job.label}`" title="Edit" @click="emit('edit')"><Icon name="edit" /></button>
    </header>
    <dl>
      <div><dt>Runs on</dt><dd>{{ MODES[mode] }}</dd></div>
      <div v-for="[name, value] in facts" :key="name"><dt>{{ name }}</dt><dd :title="value">{{ value }}</dd></div>
    </dl>
    <footer>
      <progress v-if="loading" class="progress" :aria-label="`Downloading ${job.builtin}`" />
      <div class="row spread foot">
        <div role="status">
          <p class="state" :class="state.tone">{{ state.text }}</p>
          <p class="small muted">{{ state.message }}</p>
        </div>
        <button v-if="mode === 'builtin'" ref="button" class="secondary" type="button" :aria-label="`Download ${job.builtin}`" :data-widest="'Starting...\nFailed'" :disabled="!status || !!status.downloading" @click="start">Download</button>
      </div>
    </footer>
  </article>
</template>

<style scoped>
.card { grid-template-rows: auto 1fr auto; }
header { align-items: flex-start; }
.titles { min-width: 0; }
dl { display: grid; gap: 12px; margin: 0; align-content: start; }
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; }
footer { position: relative; padding-block-start: 12px; border-block-start: 1px solid var(--line); }
/* On the line, so it moves nothing. */
.progress { position: absolute; inset: -3px 0 auto; }
/* Room for two lines of message. */
.foot { min-height: calc(3lh + 2px); }
</style>
