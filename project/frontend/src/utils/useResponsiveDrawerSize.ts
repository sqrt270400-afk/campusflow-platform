import { onBeforeUnmount, onMounted, ref } from 'vue'

export function useResponsiveDrawerSize(width: number) {
  const media = window.matchMedia(`(max-width: ${width}px)`)
  const size = ref(media.matches ? '100%' : `${width}px`)
  function update() { size.value = media.matches ? '100%' : `${width}px` }
  onMounted(() => media.addEventListener('change', update))
  onBeforeUnmount(() => media.removeEventListener('change', update))
  return size
}
