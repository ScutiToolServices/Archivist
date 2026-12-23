<script setup lang="ts">
import { reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Collection } from '../api/api'
import { useData } from '../lib/data'
import { errorText } from '../lib/format'
import AppDialog from '../ui/AppDialog.vue'
import FileAttach from '../ui/FileAttach.vue'
import TabSet from '../ui/TabSet.vue'
import { press } from '../ui/usePress'
import { documentsChanged, upload } from './work'

const ACCEPT = '.txt,.md,.html,.htm,.docx,.pdf,.png,.jpg,.jpeg,.webp'

const props = defineProps<{ collection?: Collection }>()
const open = defineModel<boolean>('open', { required: true })
const api = useApi()
const { data: settings } = useData('settings')
const id = useId()
const tab = ref('files')
const form = reactive({ files: [] as File[], title: '', text: '' })
const errors = reactive({ files: '', title: '', text: '', server: '' })
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
const clearErrors = () => Object.assign(errors, { files: '', title: '', text: '', server: '' })
watch(open, (now) => {
  if (!now) return
  Object.assign(form, { files: [], title: '', text: '' })
  clearErrors()
})
watch([tab, () => form.files], clearErrors)

function add() {
  if (busy.value) return
  clearErrors()
  return tab.value === 'files' ? addFiles() : addText()
}

/** Goes on behind the closed dialog; the library shows how far it is. */
function addFiles() {
  if (!form.files.length) {
    errors.files = 'Choose a file.'
    return
  }
  void upload(api, props.collection!, form.files)
  open.value = false
}

async function addText() {
  errors.title = form.title.trim() ? '' : 'Enter a title.'
  errors.text = form.text.trim() ? '' : 'Enter the text.'
  if (errors.title || errors.text) return
  busy.value = true
  const result = await press(submit.value!, async () => {
    await api.addText(props.collection!.id, form.title.trim(), form.text)
    documentsChanged(api)
    open.value = false
  }, { lazy: true, loading: 'Indexing', done: 'Added' })
  if (result && !result.ok) errors.server = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy" data-size="medium">
    <form novalidate @submit.prevent="add">
      <h2 :id="`${id}-title`" class="title">Add to {{ collection?.name }}</h2>
      <div class="dialog-body">
        <TabSet v-model="tab" label="What to add" :tabs="[{ id: 'files', label: 'Files', disabled: busy }, { id: 'text', label: 'Text', disabled: busy }]">
          <template #files>
            <FileAttach v-model="form.files" :accept="ACCEPT" :max="200" :max-size="settings?.max_file_mb ?? 100" />
            <p class="hint">Text, Markdown, HTML, Word, PDF and images<template v-if="settings">, up to {{ settings.max_file_mb }} MB each</template>.</p>
            <p class="field-error" role="alert">{{ errors.files }}</p>
          </template>
          <template #text>
            <div class="field">
              <label :for="`${id}-name`">Title</label>
              <input :id="`${id}-name`" v-model="form.title" autocomplete="off" maxlength="200" placeholder="Leave policy" :disabled="busy" :aria-invalid="!!errors.title" :aria-describedby="`${id}-name-error`">
              <p :id="`${id}-name-error`" class="field-error">{{ errors.title }}</p>
            </div>
            <div class="field">
              <label :for="`${id}-text`">Text</label>
              <textarea :id="`${id}-text`" v-model="form.text" rows="11" placeholder="Paste or type the text to index" :disabled="busy" :aria-invalid="!!errors.text" :aria-describedby="`${id}-text-error`" />
              <p :id="`${id}-text-error`" class="field-error">{{ errors.text }}</p>
            </div>
          </template>
        </TabSet>
      </div>
      <p class="field-error" role="alert">{{ errors.server }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Indexing...\nFailed'">Add</button>
      </div>
    </form>
  </AppDialog>
</template>

<style scoped>
.title { overflow-wrap: anywhere; }
.dialog-actions { margin-top: 8px; }
</style>
