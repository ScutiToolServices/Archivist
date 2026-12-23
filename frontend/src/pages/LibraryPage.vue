<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useData } from '../lib/data'
import CollectionView from '../library/CollectionView.vue'
import NewCollectionDialog from '../library/NewCollectionDialog.vue'
import { documentsVersion, work } from '../library/work'
import Icon from '../ui/Icon.vue'
import RetryButton from '../ui/RetryButton.vue'
import { press } from '../ui/usePress'

const route = useRoute()
const router = useRouter()
const { data: collections, error, restart } = useData('collections')
const id = computed(() => String(route.params.id ?? ''))
const selected = computed(() => collections.value?.find((one) => one.id === id.value))
const totals = computed(() => {
  const all = collections.value ?? []
  const sum = (key: 'documents' | 'chunks') => all.reduce((total, one) => total + one[key], 0).toLocaleString()
  return `${sum('documents')} documents, ${sum('chunks')} passages`
})
const adding = ref(false)

const reload = (event: MouseEvent) => press(event.currentTarget as HTMLElement, async () => {
  documentsVersion.value++
  if (!await restart()) throw new Error('The list was not refreshed.')
}, { lazy: true, tip: 'Refreshed' })
</script>

<template>
  <div class="page split" :class="{ open: id }">
    <h2 class="sr-only">Library</h2>
    <section class="panel split-list" aria-label="Collections">
      <header class="split-head">
        <h3 class="grow">Collections</h3>
        <button class="icon-button" type="button" aria-label="Refresh" title="Refresh" @click="reload"><Icon name="refresh" /></button>
        <button class="icon-button" type="button" aria-haspopup="dialog" aria-label="New collection" title="New collection" @click="adding = true"><Icon name="plus" /></button>
      </header>
      <div class="split-body list-body">
        <p v-if="error" class="error" role="alert">{{ error }} <RetryButton :retry="restart" /></p>
        <ul v-if="collections?.length">
          <li v-for="one in collections" :key="one.id">
            <RouterLink :to="`/library/${one.id}`" :aria-current="one.id === id ? 'page' : undefined">
              <span class="row spread"><strong>{{ one.name }}</strong><span v-if="work?.collection === one.id" class="spinner" role="img" aria-label="Working" /><span v-else class="small muted number">{{ one.documents.toLocaleString() }}</span></span>
              <span class="row spread small muted"><span>{{ one.owner || 'operator' }}</span><span>{{ one.shared ? 'Shared' : 'Private' }}</span></span>
            </RouterLink>
          </li>
        </ul>
        <div v-else-if="collections" class="split-empty">
          <p>No collections yet.</p>
          <button class="primary" type="button" aria-haspopup="dialog" @click="adding = true">New collection</button>
        </div>
        <div v-else-if="!error" class="loading"><div v-for="n in 6" :key="n" class="skeleton" /><p class="sr-only" role="status">Loading collections…</p></div>
      </div>
    </section>
    <section class="panel split-detail" aria-label="Collection">
      <CollectionView v-if="selected" :key="id" :collection="selected" />
      <template v-else-if="id">
        <header class="split-head">
          <RouterLink class="icon-button split-back" to="/library" aria-label="Back to the list" title="Back to the list"><Icon name="chevron" /></RouterLink>
          <h3>Collection</h3>
        </header>
        <p v-if="collections" class="split-empty">This collection does not exist any more.</p>
        <p v-else-if="error" class="split-empty error">{{ error }}</p>
        <div v-else class="split-body loading"><div v-for="n in 5" :key="n" class="skeleton" /></div>
      </template>
      <div v-else class="split-empty"><Icon name="archive" /><p>Choose a collection to see its documents.</p><p v-if="collections" class="small number">{{ totals }}</p></div>
    </section>
    <NewCollectionDialog v-model:open="adding" @created="router.push(`/library/${$event.id}`)" />
  </div>
</template>

<style scoped>
.list-body { display: flex; flex-direction: column; }
.list-body > ul, .loading { padding-block-start: 12px; }
.loading { display: grid; gap: 8px; align-content: start; }
.skeleton { height: 62px; background: var(--hover); }
</style>
