<script setup lang="ts">
import { computed, reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import type { Mode, Settings, SettingsChange } from '../api/api'
import { change, refresh } from '../lib/data'
import { errorText } from '../lib/format'
import AppDialog from '../ui/AppDialog.vue'
import PasswordField from '../ui/PasswordField.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import { press } from '../ui/usePress'
import { MODES, isProvider, isServer } from './jobs'
import type { JobInfo } from './jobs'

const props = defineProps<{ job: JobInfo; settings: Settings }>()
const open = defineModel<boolean>('open', { required: true })
const api = useApi()
const id = useId()
const form = reactive({ mode: 'builtin' as Mode, url: '', model: '', token: '', forget: false })
const errors = reactive({ url: '', model: '', server: '' })
const busy = ref(false)
const submit = ref<HTMLButtonElement>()
const clearErrors = () => Object.assign(errors, { url: '', model: '', server: '' })

const saved = computed(() => ({
  mode: props.settings[`${props.job.id}_mode`],
  url: props.settings[`${props.job.id}_url`],
  model: props.settings[`${props.job.id}_model`],
  hasToken: props.settings[`${props.job.id}_token_set`],
}))
/** The server drops a key when the job changes to another API. */
const keepsToken = computed(() => saved.value.hasToken && form.mode === saved.value.mode)
/** An OCR server chooses its own model. */
const hasModel = computed(() => props.job.id !== 'ocr' || isProvider(form.mode))

watch(open, (now) => {
  if (!now) return
  const { mode, url, model } = saved.value
  Object.assign(form, { mode, url, model, token: '', forget: false })
  clearErrors()
})
watch(() => form.mode, clearErrors)

function fields(): SettingsChange | undefined {
  const { id: job } = props.job
  if (!isServer(form.mode)) return { [`${job}_mode`]: form.mode }
  const url = form.url.trim()
  const model = form.model.trim()
  errors.url = /^https?:\/\/\S+$/i.test(url) || (!url && isProvider(form.mode)) ? '' : 'Enter an address that starts with http:// or https://.'
  errors.model = model || !isProvider(form.mode) ? '' : 'Enter a model name.'
  if (errors.url || errors.model) return
  const token = form.token.trim()
  return {
    [`${job}_mode`]: form.mode, [`${job}_url`]: url, [`${job}_model`]: model,
    ...((token || (keepsToken.value && form.forget)) && { [`${job}_token`]: form.forget ? '' : token }),
  }
}

async function save() {
  if (busy.value) return
  clearErrors()
  const next = fields()
  if (!next) return
  busy.value = true
  const result = await press(submit.value!, async () => {
    const settings = await api.saveSettings(next)
    await change(api, 'settings', () => settings)
    refresh(api, 'status').catch(() => {}) // the page shows its own load error
    open.value = false
  }, { lazy: true, loading: 'Saving', done: 'Saved' })
  if (result && !result.ok) errors.server = errorText(result.error)
  busy.value = false
}
</script>

<template>
  <AppDialog v-model:open="open" :labelledby="`${id}-title`" :dismissible="!busy" data-size="medium">
    <form novalidate @submit.prevent="save">
      <h2 :id="`${id}-title`">{{ job.label }}</h2>
      <div class="dialog-body">
        <div class="field">
          <span class="label">Runs on</span>
          <SelectMenu :value="form.mode" label="Runs on" :disabled="busy" :options="job.modes.map((value) => ({ value, label: MODES[value] }))" @update:value="form.mode = $event as Mode" />
          <p v-if="form.mode === 'builtin'" class="hint">{{ job.builtin }}, inside this service. Save, then download it once.</p>
          <p v-else-if="form.mode === 'off'" class="hint">This step is skipped.</p>
        </div>
        <template v-if="isServer(form.mode)">
          <div class="field">
            <label :for="`${id}-url`">Address{{ isProvider(form.mode) ? ' (optional)' : '' }}</label>
            <input :id="`${id}-url`" v-model="form.url" type="url" autocomplete="off" spellcheck="false" :placeholder="isProvider(form.mode) ? 'The provider\'s own address' : 'http://host.docker.internal:PORT'" :aria-invalid="!!errors.url" :aria-describedby="`${id}-url-error`">
            <p :id="`${id}-url-error`" class="field-error">{{ errors.url }}</p>
          </div>
          <div v-if="hasModel" class="field">
            <label :for="`${id}-model`">Model{{ isProvider(form.mode) ? '' : ' (optional)' }}</label>
            <input :id="`${id}-model`" v-model="form.model" autocomplete="off" spellcheck="false" :placeholder="isProvider(form.mode) ? 'Model name from your provider' : 'The server\'s own model'" :aria-invalid="!!errors.model" :aria-describedby="`${id}-model-error`">
            <p :id="`${id}-model-error`" class="field-error">{{ errors.model }}</p>
          </div>
          <div class="field">
            <label :for="`${id}-token`">Key{{ isProvider(form.mode) ? '' : ' (optional)' }}</label>
            <PasswordField :id="`${id}-token`" v-model="form.token" secret="key" autocomplete="off" maxlength="500" :disabled="form.forget" :placeholder="keepsToken ? 'Saved. Type to replace it.' : 'Paste the key'" />
          </div>
          <label v-if="keepsToken" class="switch"><span>Remove the saved key</span><input v-model="form.forget" type="checkbox" role="switch"></label>
        </template>
      </div>
      <p class="field-error" role="alert">{{ errors.server }}</p>
      <div class="dialog-actions">
        <button class="secondary" type="button" data-close :disabled="busy" @click="open = false">Cancel</button>
        <button ref="submit" class="primary" type="submit" autofocus :data-widest="'Saving...\nFailed'">Save</button>
      </div>
    </form>
  </AppDialog>
</template>

<style scoped>
.dialog-actions { margin-top: 8px; }
</style>
