<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useApi } from '../api/api'
import type { Job } from '../api/api'
import { ApiError } from '../api/http'
import { useData } from '../lib/data'
import JobCard from '../models/JobCard.vue'
import JobDialog from '../models/JobDialog.vue'
import { JOBS } from '../models/jobs'
import RetryButton from '../ui/RetryButton.vue'
import { toast } from '../ui/toast'

const POLL_MS = 2000
const api = useApi()
const { data: settings, error, restart } = useData('settings')
const { data: status, error: statusError, restart: check } = useData('status')
const target = shallowRef(JOBS[0])
const editing = ref(false)

// Looks again only while a download runs. A failed look stops it; Retry goes on.
let timer: ReturnType<typeof setTimeout> | undefined
watch(status, (now, before) => {
  clearTimeout(timer)
  if (now?.downloading) timer = setTimeout(check, POLL_MS)
  const ended = !now?.downloading && before?.downloading
  if (!ended) return
  const { label } = JOBS.find(({ id }) => id === ended)!
  if (now?.ready[ended]) toast(`The model for ${label} is ready.`, 'positive')
  else toast(`The download for ${label} ended, but the model is not ready. Look in the service log or try again.`, 'error')
}, { immediate: true })
onBeforeUnmount(() => clearTimeout(timer))

async function download(job: Job) {
  try {
    await api.download(job)
  } catch (caught) {
    // Another download runs already: the new state shows it.
    if (!(caught instanceof ApiError && caught.status === 409)) throw caught
  }
  await check()
}
function edit(job: typeof JOBS[number]) {
  target.value = job
  editing.value = true
}
</script>

<template>
  <div class="page">
    <h2 class="sr-only">Models</h2>
    <p v-if="error" class="error" role="alert">{{ error }} <RetryButton :retry="restart" /></p>
    <p v-else-if="statusError" class="error" role="alert">{{ statusError }} <RetryButton :retry="check" /></p>
    <div class="grid cards">
      <template v-if="settings">
        <JobCard v-for="job in JOBS" :key="job.id" :job="job" :settings="settings" :status="status" :failed="!!statusError" :download="() => download(job.id)" @edit="edit(job)" />
      </template>
      <template v-else-if="!error">
        <div v-for="n in 3" :key="n" class="skeleton" />
        <p class="sr-only" role="status">Loading models…</p>
      </template>
    </div>
    <JobDialog v-if="settings" v-model:open="editing" :job="target" :settings="settings" />
  </div>
</template>

<style scoped>
.cards { grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); grid-auto-rows: minmax(320px, auto); }
</style>
