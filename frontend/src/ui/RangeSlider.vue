<script setup lang="ts">
import { computed } from 'vue'

/** Attributes such as `id` and `aria-label` go to the input. */
defineOptions({ inheritAttrs: false })
const props = withDefaults(defineProps<{ min?: number; max?: number; step?: number }>(), { min: 0, max: 100, step: 1 })
const value = defineModel<number>({ required: true })
const at = computed(() => props.max > props.min ? Math.min(1, Math.max(0, (value.value - props.min) / (props.max - props.min))) : 0)
const set = (event: Event) => { value.value = (event.target as HTMLInputElement).valueAsNumber }
</script>

<template>
  <span class="range" :style="{ '--at': at }">
    <span class="done" /><span class="rest" />
    <input v-bind="$attrs" type="range" :min="min" :max="max" :step="step" :value="value" @input="set">
  </span>
</template>

<style scoped>
.range { --thumb: 4px; --gap: 5px; --x: calc(var(--at) * (100% - var(--thumb))); position: relative; display: block; width: 100%; min-width: 0; height: 32px; }
.range:has(:disabled) { opacity: .5; }
.done, .rest { position: absolute; inset-block: 8px; pointer-events: none; }
.done { inset-inline-start: 0; width: max(0px, var(--x) - var(--gap)); border-radius: 999px 0 0 999px; background: var(--accent); }
.rest { inset-inline: calc(var(--x) + var(--thumb) + var(--gap)) 0; border-radius: 0 999px 999px 0; background: var(--edge); overflow: clip; }
.rest::after { content: ""; position: absolute; inset-block-start: calc(50% - 2px); inset-inline-end: 6px; width: 4px; height: 4px; border-radius: 50%; background: var(--accent); }
.range > input[type=range] { appearance: none; position: absolute; inset: 0; width: 100%; height: 100%; min-height: 0; margin: 0; padding: 0; border: 0; background: none; opacity: 1; cursor: pointer; touch-action: pan-y; }
.range > input:disabled { cursor: not-allowed; }
/* Both engines need their own rule: one unknown selector drops the whole list. */
.range > input::-webkit-slider-runnable-track { height: 100%; }
.range > input::-webkit-slider-thumb { appearance: none; width: var(--thumb); height: 26px; margin-block-start: 3px; border: 0; border-radius: 999px; background: var(--accent); transition: transform .12s; }
.range > input::-moz-range-thumb { width: var(--thumb); height: 26px; border: 0; border-radius: 999px; background: var(--accent); transition: transform .12s; }
.range > input:active::-webkit-slider-thumb { transform: scaleY(1.2); }
.range > input:active::-moz-range-thumb { transform: scaleY(1.2); }
@media (max-width: 767px) { .range { height: 44px; } .done, .rest { inset-block: 14px; } .range > input::-webkit-slider-thumb { margin-block-start: 9px; } }
</style>
