<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useApi } from '../api/api'
import type { Collection } from '../api/api'
import { change } from '../lib/data'
import AlertBox from '../ui/AlertBox.vue'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import Icon from '../ui/Icon.vue'
import AddDialog from './AddDialog.vue'
import DocumentTable from './DocumentTable.vue'
import { outcome, reindex, work } from './work'

const props = defineProps<{ collection: Collection }>()
const api = useApi()
const router = useRouter()
const adding = ref(false)
const sharing = ref(false)
const rebuilding = ref(false)
const deleting = ref(false)
const running = computed(() => work.value?.collection === props.collection.id ? work.value : undefined)
const result = computed(() => outcome.value?.collection === props.collection.id ? outcome.value : undefined)

async function share() {
  const { id, shared } = props.collection
  await api.shareCollection(id, !shared)
  await change(api, 'collections', (all) => all.map((one) => one.id === id ? { ...one, shared: !shared } : one))
}
async function rebuild() {
  void reindex(api, props.collection)
}
async function remove() {
  const { id } = props.collection
  await api.deleteCollection(id)
  await router.replace('/library')
  await change(api, 'collections', (all) => all.filter((one) => one.id !== id))
}
</script>

<template>
  <header class="split-head">
    <RouterLink class="icon-button split-back" to="/library" aria-label="Back to the list" title="Back to the list"><Icon name="chevron" /></RouterLink>
    <h3 class="grow name" :title="collection.name">{{ collection.name }}</h3>
    <button class="icon-button" type="button" aria-haspopup="dialog" :aria-label="collection.shared ? 'Make private' : 'Share'" :title="collection.shared ? 'Make private' : 'Share'" @click="sharing = true"><Icon name="share" /></button>
    <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="Reindex" title="Reindex" :disabled="!!work" @click="rebuilding = true"><Icon name="refresh" /></button>
    <button class="icon-button error" type="button" aria-haspopup="dialog" aria-label="Delete collection" title="Delete collection" :disabled="!!work" @click="deleting = true"><Icon name="trash" /></button>
  </header>
  <div class="split-body body">
    <div class="head">
      <dl>
        <div><dt>Access</dt><dd>{{ collection.shared ? 'Shared' : 'Private' }}</dd></div>
        <div><dt>Owner</dt><dd>{{ collection.owner || 'operator' }}</dd></div>
        <div><dt>Passages</dt><dd class="number">{{ collection.chunks.toLocaleString() }}</dd></div>
        <div><dt>Embedding model</dt><dd>{{ collection.embed_model || 'Not indexed' }}</dd></div>
      </dl>
      <button class="primary" type="button" aria-haspopup="dialog" :disabled="!!work" @click="adding = true">Add documents</button>
    </div>
    <div v-if="running" class="running">
      <progress class="progress" :max="running.total" :value="running.total ? running.done : undefined" aria-label="Progress" />
      <p class="small muted" role="status">{{ running.text }}</p>
    </div>
    <AlertBox v-if="result" :tone="result.tone" closable @close="outcome = undefined">
      {{ result.text }}
      <ul v-if="result.failures.length"><li v-for="failure in result.failures" :key="failure">{{ failure }}</li></ul>
    </AlertBox>
    <DocumentTable :collection="collection.id" />
  </div>
  <AddDialog v-model:open="adding" :collection="collection" />
  <ConfirmDialog v-model:open="sharing" safe :title="collection.shared ? 'Make this collection private?' : 'Share this collection?'" :action="collection.shared ? 'Make private' : 'Share'" :work="share">
    {{ collection.shared ? `Only its owner can search “${collection.name}” after this.` : `Every token can search “${collection.name}” after this.` }}
  </ConfirmDialog>
  <ConfirmDialog v-model:open="rebuilding" safe title="Reindex this collection?" action="Reindex" :work="rebuild">
    Every passage of “{{ collection.name }}” is embedded again with the current model. The old index stays until that is done.
  </ConfirmDialog>
  <ConfirmDialog v-model:open="deleting" title="Delete this collection?" action="Delete" :work="remove">
    “{{ collection.name }}” and all its documents are removed at once. This cannot be undone.
  </ConfirmDialog>
</template>

<style scoped>
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; align-content: start; }
dl { display: flex; flex-wrap: wrap; gap: 8px 24px; margin: 0; }
dt { color: var(--muted); font-size: 12px; }
dd { margin: 0; font-weight: 600; overflow-wrap: anywhere; }
.running { display: grid; gap: 8px; }
ul { margin: 4px 0 0; padding-inline-start: 18px; }
</style>
