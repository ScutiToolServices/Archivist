<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, shallowRef, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { SearchResult } from '../api/api'
import { useData } from '../lib/data'
import { errorText } from '../lib/format'
import AlertBox from '../ui/AlertBox.vue'
import RangeSlider from '../ui/RangeSlider.vue'
import SelectMenu from '../ui/SelectMenu.vue'

const api = useApi()
const id = useId()
const { data: collections } = useData('collections')
const form = reactive({ query: '', scope: '', count: 5 })
const scopes = computed(() => [
  { value: '', label: 'All collections' },
  ...collections.value?.map((one) => ({ value: one.id, label: `${one.name} (${one.owner || 'operator'})`, group: 1 })) ?? [],
])
const result = shallowRef<SearchResult>()
const missing = ref('')
const failure = ref('')
const searching = ref(false)
const summary = computed(() => {
  const { hits = [], reranked = false } = result.value ?? {}
  return hits.length ? `${hits.length} ${hits.length === 1 ? 'passage' : 'passages'}${reranked ? ', reranked' : ''}` : 'Nothing found.'
})
let request: AbortController | undefined

/** An edit drops results that no longer belong to the form. */
function clear() {
  request?.abort()
  request = undefined
  result.value = undefined
  missing.value = failure.value = ''
  searching.value = false
}
watch(form, clear, { flush: 'sync' }) // before a press that follows at once
onBeforeUnmount(clear)

async function search() {
  if (searching.value) return
  clear()
  const query = form.query.trim()
  if (!query) {
    missing.value = 'Enter what to search for.'
    return
  }
  const mine = request = new AbortController()
  searching.value = true
  try {
    const answer = await api.search({ query, top_k: form.count, ...(form.scope && { collection_id: form.scope }) }, mine.signal)
    if (request === mine) result.value = answer
  } catch (error) {
    if (request === mine) failure.value = errorText(error)
  } finally {
    if (request === mine) searching.value = false
  }
}
</script>

<template>
  <div class="page">
    <h2 class="sr-only">Search</h2>
    <form class="panel" role="search" novalidate @submit.prevent="search">
      <div class="field">
        <label :for="`${id}-query`">Search for</label>
        <div class="row query">
          <input :id="`${id}-query`" v-model="form.query" type="search" maxlength="4000" autocomplete="off" placeholder="What does the leave policy say?" :aria-invalid="!!missing" :aria-describedby="`${id}-error`">
          <button class="primary" type="submit" :aria-disabled="searching || undefined" :aria-busy="searching"><span :class="{ unseen: searching }">Search</span><span v-if="searching" class="spinner" /></button>
        </div>
        <p :id="`${id}-error`" class="field-error" role="alert">{{ missing }}</p>
      </div>
      <div class="field-row">
        <div class="field">
          <span class="label">Search in</span>
          <SelectMenu v-model:value="form.scope" label="Search in" :options="scopes" />
        </div>
        <div class="field">
          <label class="row spread" :for="`${id}-count`"><span>Most results</span><span class="number">{{ form.count }}</span></label>
          <RangeSlider :id="`${id}-count`" v-model="form.count" :min="1" :max="50" />
        </div>
      </div>
    </form>

    <AlertBox v-if="failure" tone="error">{{ failure }}</AlertBox>
    <template v-if="searching">
      <div v-for="n in 3" :key="n" class="skeleton" />
    </template>
    <template v-else-if="result">
      <AlertBox v-for="warning in result.warnings" :key="warning" tone="warning">{{ warning }}</AlertBox>
      <p class="muted">{{ summary }}</p>
      <!-- Document text is untrusted: only ever shown as text. -->
      <article v-for="(hit, index) in result.hits" :key="index" class="panel hit">
        <header class="head">
          <h3>{{ hit.title || 'Untitled' }}</h3>
          <p class="small muted number">{{ hit.collection }}<template v-if="hit.page != null"> · Page {{ hit.page }}</template><template v-if="hit.score != null"> · Score {{ hit.score.toFixed(4) }}</template></p>
        </header>
        <p class="text">{{ hit.text }}</p>
      </article>
    </template>
    <p class="sr-only" role="status">{{ searching ? 'Searching…' : result ? summary : '' }}</p>
  </div>
</template>

<style scoped>
.query > input { flex: 1; }
.query > .primary { display: grid; place-items: center; min-height: 36px; padding-inline: 20px; }
.query > .primary > * { grid-area: 1 / 1; }
.unseen { visibility: hidden; }
.hit { gap: 8px; }
.hit h3 { overflow-wrap: anywhere; }
.text { white-space: pre-wrap; overflow-wrap: anywhere; }
.skeleton { height: 128px; }
@media (max-width: 767px) { .query > .primary { min-height: 44px; } }
</style>
