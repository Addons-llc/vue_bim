<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import SupplierProductCard from './SupplierProductCard.vue'

// A titled product section: a grid (Featured Products) or one row with arrows that swipes
// on mobile (Store Picks).
const props = defineProps({
  sectionId: { type: String, required: true },
  eyebrow: { type: String, default: '' },
  title: { type: String, required: true },
  products: { type: Array, default: () => [] },
  layout: { type: String, default: 'grid' },
  soft: { type: Boolean, default: false },
  error: { type: Boolean, default: false },
})
const emit = defineEmits(['select', 'retry'])

const rowRef = ref(null)
const canScrollBack = ref(false)
const canScrollForward = ref(false)
let resizeObserver = null

function updateArrows() {
  const row = rowRef.value

  if (!row) {
    return
  }

  canScrollBack.value = row.scrollLeft > 4
  canScrollForward.value = row.scrollLeft + row.clientWidth < row.scrollWidth - 4
}

function scrollRow(direction) {
  const row = rowRef.value

  if (row) {
    row.scrollBy({ left: direction * row.clientWidth * 0.9, behavior: 'smooth' })
  }
}

watch(() => props.products, async () => {
  await nextTick()
  updateArrows()
})

onMounted(() => {
  updateArrows()

  if (typeof ResizeObserver !== 'undefined' && rowRef.value) {
    resizeObserver = new ResizeObserver(updateArrows)
    resizeObserver.observe(rowRef.value)
  }
})

onBeforeUnmount(() => resizeObserver?.disconnect())
</script>

<template>
  <section class="sfp-section" :class="{ 'is-soft': soft }" :aria-labelledby="`${sectionId}-title`">
    <div class="sfp-section-head">
      <div>
        <p v-if="eyebrow" class="sfp-eyebrow">{{ eyebrow }}</p>
        <h2 :id="`${sectionId}-title`">{{ title }}</h2>
      </div>
      <div v-if="layout === 'row' && !error" class="sfp-row-arrows">
        <button
          class="sfp-icon-btn"
          type="button"
          aria-label="Scroll back"
          :disabled="!canScrollBack"
          @click="scrollRow(-1)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 5-7 7 7 7" /></svg>
        </button>
        <button
          class="sfp-icon-btn"
          type="button"
          aria-label="Scroll forward"
          :disabled="!canScrollForward"
          @click="scrollRow(1)"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7" /></svg>
        </button>
      </div>
    </div>

    <div v-if="error" class="sfp-inline-error" role="alert">
      <p>We couldn't load these products.</p>
      <button class="sfp-btn is-outline" type="button" @click="emit('retry')">Try again</button>
    </div>
    <ul
      v-else
      ref="rowRef"
      :class="layout === 'row' ? 'sfp-product-row' : 'sfp-product-grid'"
      @scroll.passive="updateArrows"
    >
      <li v-for="product in products" :key="product.id">
        <SupplierProductCard :product="product" @select="emit('select', $event)" />
      </li>
    </ul>
  </section>
</template>
