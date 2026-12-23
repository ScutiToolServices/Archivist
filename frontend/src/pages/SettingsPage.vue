<script setup lang="ts">
import { reactive, ref, useId, watch } from 'vue'
import { useApi } from '../api/api'
import { change, useData } from '../lib/data'
import { errorText } from '../lib/format'
import { PASSWORD_RULE, passwordError } from '../lib/password'
import InputGroup from '../ui/InputGroup.vue'
import PasswordField from '../ui/PasswordField.vue'
import RetryButton from '../ui/RetryButton.vue'
import SelectMenu from '../ui/SelectMenu.vue'
import { theme } from '../ui/theme'
import type { Theme } from '../ui/theme'
import { press } from '../ui/usePress'

const THEMES = [{ value: 'system', label: 'System' }, { value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' }]

const api = useApi()
const id = useId()
const { data, error, restart } = useData('settings')
const limits = reactive({ file: '', chunks: '' })
const errors = reactive({ file: '', chunks: '', limits: '', password: '' })
const limitsButton = ref<HTMLButtonElement>()
let loaded = ''
// New data never replaces what the user is typing.
watch(data, (saved) => {
  if (!saved || (loaded && JSON.stringify(limits) !== loaded)) return
  loaded = JSON.stringify(Object.assign(limits, { file: String(saved.max_file_mb), chunks: String(saved.max_chunks) }))
}, { immediate: true })

function whole(text: string, min: number, max: number) {
  const value = Number(text)
  return /^\d+$/.test(text.trim()) && value >= min && value <= max ? '' : `Enter a whole number from ${min.toLocaleString()} to ${max.toLocaleString()}.`
}
async function saveLimits() {
  errors.file = whole(limits.file, 1, 100)
  errors.chunks = whole(limits.chunks, 1000, 5_000_000)
  errors.limits = ''
  if (errors.file || errors.chunks) return
  const result = await press(limitsButton.value!, async () => {
    const sent = JSON.stringify(limits)
    const settings = await api.saveSettings({ max_file_mb: Number(limits.file), max_chunks: Number(limits.chunks) })
    loaded = sent
    await change(api, 'settings', () => settings)
  }, { lazy: true, loading: 'Saving', done: 'Saved' })
  if (result && !result.ok) errors.limits = errorText(result.error)
}

const password = ref('')
const passwordButton = ref<HTMLButtonElement>()
async function savePassword() {
  errors.password = passwordError(password.value)
  if (errors.password) return
  const result = await press(passwordButton.value!, async () => {
    await api.changePassword(password.value)
    password.value = ''
  }, { lazy: true, loading: 'Changing', done: 'Changed' })
  if (result && !result.ok) errors.password = errorText(result.error)
}
</script>

<template>
  <div class="page">
    <h2 class="sr-only">Settings</h2>
    <p v-if="error" class="error" role="alert">{{ data ? 'Refresh failed, showing older settings.' : '' }} {{ error }} <RetryButton :retry="restart" /></p>
    <div class="grid wide">
      <form v-if="data" class="panel" novalidate @submit.prevent="saveLimits">
        <h3>Limits</h3>
        <div class="field">
          <label :for="`${id}-file`">Largest file</label>
          <InputGroup :id="`${id}-file`" v-model="limits.file" after="MB" inputmode="numeric" autocomplete="off" :aria-invalid="!!errors.file" :aria-describedby="`${id}-file-error`" />
          <p :id="`${id}-file-error`" class="field-error">{{ errors.file }}</p>
        </div>
        <div class="field">
          <label :for="`${id}-chunks`">Most passages in one collection</label>
          <InputGroup :id="`${id}-chunks`" v-model="limits.chunks" after="passages" inputmode="numeric" autocomplete="off" :aria-invalid="!!errors.chunks" :aria-describedby="`${id}-chunks-hint ${id}-chunks-error`" />
          <p :id="`${id}-chunks-hint`" class="hint">A search takes about 1 second for each 100,000 passages.</p>
          <p :id="`${id}-chunks-error`" class="field-error">{{ errors.chunks }}</p>
        </div>
        <div class="row">
          <p class="field-error grow" role="alert">{{ errors.limits }}</p>
          <button ref="limitsButton" class="primary" type="submit" :data-widest="'Saving...\nFailed'">Save</button>
        </div>
      </form>
      <div v-else-if="!error" class="skeleton"><p class="sr-only" role="status">Loading settings…</p></div>
      <form class="panel" novalidate @submit.prevent="savePassword">
        <h3>Admin password</h3>
        <div class="field">
          <label :for="`${id}-password`">New password</label>
          <PasswordField :id="`${id}-password`" v-model="password" autocomplete="new-password" :placeholder="PASSWORD_RULE" :aria-invalid="!!errors.password" :aria-describedby="`${id}-password-error`" />
          <p :id="`${id}-password-error`" class="field-error" role="alert">{{ errors.password }}</p>
        </div>
        <div class="row">
          <span class="grow" />
          <button ref="passwordButton" class="primary" type="submit" :data-widest="'Changing...\nChanged\nFailed'">Change</button>
        </div>
      </form>
      <section class="panel">
        <h3>Appearance</h3>
        <div class="field">
          <span class="label">Theme</span>
          <SelectMenu :value="theme" label="Theme" :options="THEMES" @update:value="theme = $event as Theme" />
          <p class="hint">Changes at once, only in this browser. System follows your device.</p>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.skeleton { height: 270px; }
</style>
