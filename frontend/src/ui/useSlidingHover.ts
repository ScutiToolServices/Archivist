import { computed, reactive } from 'vue'

/** Hover background of `.steps`: appears in place, slides between tabs, fades out where it was. */
export function useSlidingHover() {
  const hover = reactive({ on: false, slide: false, x: 0, width: 0 })
  function enter(event: PointerEvent) {
    if (event.pointerType === 'touch') return
    const tab = event.currentTarget as HTMLElement
    if (tab.matches(':disabled, [aria-disabled=true]')) {
      hover.on = false
      return
    }
    Object.assign(hover, { on: true, slide: hover.on, x: tab.offsetLeft, width: tab.offsetWidth })
  }
  const bar = computed(() => ({
    class: { hovering: hover.on, sliding: hover.slide },
    style: { '--hover-x': `${hover.x}px`, '--hover-width': `${hover.width}px` },
    onPointerleave: () => { hover.on = false },
  }))
  return { bar, enter }
}
