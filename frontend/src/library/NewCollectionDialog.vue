<script setup lang="ts">
import { reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Collection } from '../api/api'
import { refresh } from '../lib/data'
import { errorText } from '../lib/format'
import AppDialog from '../ui/AppDialog.vue'
import { press } from '../ui/usePress'

const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ created: [collection: Collection] }>()
const api = useApi()
const id = useId()
const form = reactive({ name: '', shared: false })
const errors = reactive({ name: '', server: '' })
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
watch(open, (now) => {
  if (!now) return
  Object.assign(form, { name: '', shared: false })
  Object.assign(errors, { name: '', server: '' })
})

async function create() {
  if (busy.value) return
  errors.name = form.name.trim() ? '' : 'Enter a name.'
  errors.server = ''
  if (errors.name) return
  busy.value = true
  const result = await press(submit.value!, async () => {
    const made = await api.createCollection(form.name.trim(), form.shared)
    await refresh(api, 'collections').catch(() => {}) // it is saved; the page shows its own load error
    emit('created', made)
    open.value = false
  }, { lazy: true, loading: 'Creating', done: 'Created' })
  if (result && !result.ok) errors.server = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy">
    <form novalidate @submit.prevent="create">
      <h2 :id="`${id}-title`">New collection</h2>
      <div class="field">
        <label :for="`${id}-name`">Name</label>
        <input :id="`${id}-name`" v-model="form.name" autofocus autocomplete="off" maxlength="80" placeholder="Handbook" :aria-invalid="!!errors.name" :aria-describedby="`${id}-name-error`">
        <p :id="`${id}-name-error`" class="field-error">{{ errors.name }}</p>
      </div>
      <label class="switch"><span>Shared<span class="hint">Every token can search it.</span></span><input v-model="form.shared" type="checkbox" role="switch"></label>
      <p class="field-error" role="alert">{{ errors.server }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" :data-widest="'Creating...\nFailed'">Create</button>
      </div>
    </form>
  </AppDialog>
</template>
