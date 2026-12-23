<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useApi } from '../api/api'
import type { Doc } from '../api/api'
import { usePoll } from '../lib/usePoll'
import ConfirmDialog from '../ui/ConfirmDialog.vue'
import Icon from '../ui/Icon.vue'
import PageNav from '../ui/PageNav.vue'
import RetryButton from '../ui/RetryButton.vue'
import { usePages } from '../ui/usePages'
import { documentsChanged, documentsVersion, work } from './work'

const PAGE_SIZE = 50
const props = defineProps<{ collection: string }>()
const api = useApi()
const { data: documents, error, restart } = usePoll((signal) => api.listDocuments(props.collection, signal))
/** The first documents are on their way: skeletons, not the empty text. */
const filling = ref(false)
watch(documentsVersion, async () => {
  filling.value = !documents.value?.length
  await restart()
  filling.value = false
})

const { page, offset } = usePages(() => documents.value?.length ?? 0, PAGE_SIZE)
const shown = computed(() => filling.value ? undefined : documents.value?.slice(offset.value, offset.value + PAGE_SIZE))

const target = ref<Doc>()
const deleting = ref(false)
function ask(doc: Doc) {
  target.value = doc
  deleting.value = true
}
async function remove() {
  const { id } = target.value!
  await api.deleteDocument(id)
  documents.value = documents.value?.filter((doc) => doc.id !== id)
  documentsChanged(api)
}
</script>

<template>
  <p v-if="error" class="error" role="alert">{{ error }} <RetryButton :retry="restart" /></p>
  <p v-if="documents && !documents.length && !filling" class="muted">No documents yet. Add files or text to search them.</p>
  <div v-else-if="documents || !error" class="table-wrap" role="region" aria-label="Documents" :aria-busy="!shown || undefined" tabindex="0">
    <table>
      <thead><tr><th scope="col">Document</th><th scope="col" class="count">Passages</th><th scope="col" class="action"><span class="sr-only">Actions</span></th></tr></thead>
      <tbody v-if="shown">
        <tr v-for="doc in shown" :key="doc.id">
          <td><strong>{{ doc.title }}</strong><div v-if="doc.source !== doc.title" class="muted small">{{ doc.source || 'Added as text' }}</div></td>
          <td class="count">{{ doc.chunks.toLocaleString() }}</td>
          <td class="action"><button class="icon-button error" type="button" aria-haspopup="dialog" :aria-label="`Delete ${doc.title}`" title="Delete" :disabled="!!work" @click="ask(doc)"><Icon name="trash" /></button></td>
        </tr>
      </tbody>
      <tbody v-else aria-hidden="true">
        <tr v-for="n in 5" :key="n"><td><span class="skeleton-value wide" /></td><td class="count"><span class="skeleton-value" /></td><td class="action" /></tr>
      </tbody>
    </table>
  </div>
  <PageNav v-model:page="page" :total="documents?.length ?? 0" :size="PAGE_SIZE" />
  <p class="sr-only" role="status">{{ documents || error ? '' : 'Loading documents…' }}</p>
  <ConfirmDialog v-model:open="deleting" title="Delete this document?" action="Delete" :work="remove">
    “{{ target?.title }}” and its passages are removed at once. This cannot be undone.
  </ConfirmDialog>
</template>

<style scoped>
td { vertical-align: middle; height: 48px; overflow-wrap: anywhere; }
.count { width: 100px; text-align: end; white-space: nowrap; }
.action { width: 56px; text-align: end; }
</style>
