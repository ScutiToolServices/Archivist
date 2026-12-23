import { computed, ref } from 'vue'

/** The page in view of a list. A refresh can shorten the list below that page. */
export function usePages(total: () => number, size: number) {
  const wanted = ref(0)
  const page = computed({
    get: () => Math.min(wanted.value, Math.max(0, Math.ceil(total() / size) - 1)),
    set: (next) => { wanted.value = next },
  })
  return { page, offset: computed(() => page.value * size) }
}
