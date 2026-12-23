<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import Icon from './Icon.vue'
import { useSlidingHover } from './useSlidingHover'

/** Tabs that swap a panel in place. Each panel is the slot named after its tab id.
 * `show` is `auto` by default: labels, and on phones only the icons of the tabs that have one. */
const props = withDefaults(defineProps<{
  label: string
  tabs: { id: string; label: string; icon?: string; disabled?: boolean }[]
  show?: 'auto' | 'label' | 'icon' | 'both'
  iconSide?: 'left' | 'right'
}>(), { show: 'auto', iconSide: 'left' })
const current = defineModel<string>({ required: true })
const id = useId()
const list = ref<HTMLElement>()
const { bar, enter } = useSlidingHover()

const enabled = computed(() => props.tabs.filter((tab) => !tab.disabled))
// Tab must reach the list even when the open tab is disabled.
const stop = computed(() => (enabled.value.find((tab) => tab.id === current.value) ?? enabled.value[0])?.id)

const STEP: Record<string, number> = { ArrowRight: 1, ArrowLeft: -1 }
function move(event: KeyboardEvent) {
  const last = enabled.value.length - 1
  const at = enabled.value.findIndex((tab) => tab.id === stop.value)
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? last : event.key in STEP ? (at + STEP[event.key] + last + 1) % (last + 1) : -1
  if (next < 0) return
  event.preventDefault()
  current.value = enabled.value[next].id
  list.value?.querySelectorAll<HTMLElement>('[role=tab]:not(:disabled)')[next].focus()
}
</script>

<template>
  <div class="tab-set">
    <div ref="list" class="steps" v-bind="bar" role="tablist" :aria-label="label" :data-show="show" :data-icon-side="iconSide" @keydown="move">
      <button v-for="tab in tabs" :id="`${id}-${tab.id}`" :key="tab.id" type="button" role="tab" :disabled="tab.disabled" :title="tab.icon && tab.label" :aria-selected="tab.id === current"
        :aria-controls="`${id}-panel`" :tabindex="tab.id === stop ? 0 : -1" @click="current = tab.id" @pointerenter="enter"><Icon v-if="tab.icon" :name="tab.icon" /><span>{{ tab.label }}</span></button>
    </div>
    <div :id="`${id}-panel`" role="tabpanel" :aria-labelledby="`${id}-${current}`" tabindex="0"><slot :name="current" /></div>
  </div>
</template>

<style scoped>
.tab-set { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
</style>
