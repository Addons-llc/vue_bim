<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeCategoryName } from '../../../utils/storeCategoryName'

// Top of a category's page: breadcrumb, title, and picture cards to switch category.
const props = defineProps({
  categories: { type: Array, default: () => [] },
  active: { type: String, required: true },
  storeName: { type: String, required: true },
})
const emit = defineEmits(['select', 'home'])

const strip = ref(null)
const failedImages = ref(new Set())
const title = computed(() => storeCategoryName(props.active))

function markFailed(image) {
  failedImages.value = new Set([...failedImages.value, image])
}

// Moves only the strip, never the page.
async function showActiveCard() {
  await nextTick()
  const list = strip.value
  const card = list?.querySelector('.is-active')

  if (card) {
    list.scrollLeft += card.getBoundingClientRect().left - list.getBoundingClientRect().left
      - (list.clientWidth - card.offsetWidth) / 2
  }
}

// The strip has no scrollbar. Touch and trackpads scroll it as usual; a mouse drags it.
const DRAG_THRESHOLD = 5
let drag = null
let hasDragged = false

function startDrag(event) {
  hasDragged = false

  if (event.pointerType === 'mouse' && event.button === 0) {
    drag = { x: event.clientX, scrollLeft: strip.value.scrollLeft }
    window.addEventListener('pointermove', moveDrag)
    window.addEventListener('pointerup', endDrag)
    window.addEventListener('pointercancel', endDrag)
  }
}

function moveDrag(event) {
  const distance = event.clientX - drag.x

  if (Math.abs(distance) > DRAG_THRESHOLD) {
    hasDragged = true
  }
  if (hasDragged && strip.value) {
    strip.value.scrollLeft = drag.scrollLeft - distance
  }
}

function endDrag() {
  drag = null
  window.removeEventListener('pointermove', moveDrag)
  window.removeEventListener('pointerup', endDrag)
  window.removeEventListener('pointercancel', endDrag)
}

// Letting go over a card after a drag must not open it. Keyboard clicks have detail 0.
function blockClickAfterDrag(event) {
  if (hasDragged && event.detail > 0) {
    event.preventDefault()
    event.stopPropagation()
  }
  hasDragged = false
}

watch(() => props.active, showActiveCard)
onMounted(showActiveCard)
onBeforeUnmount(endDrag)
</script>

<template>
  <div class="sfp-cathead">
    <header class="sfp-cathead-band">
      <div class="sfp-cathead-inner">
        <nav class="sfp-crumbs" aria-label="Breadcrumb">
          <button type="button" @click="emit('home')">Home</button>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
          <span aria-current="page">{{ title }}</span>
        </nav>
        <div class="sfp-cathead-title">
          <div>
            <p class="sfp-cathead-label">{{ storeName }} collection</p>
            <h2>{{ title }}</h2>
          </div>
          <p>Explore the latest {{ title }} from {{ storeName }}.</p>
        </div>
      </div>
    </header>

    <nav v-if="categories.length > 1" class="sfp-cathead-inner sfp-catstrip" aria-label="Switch category">
      <p class="sfp-cathead-label">Categories</p>
      <ul
        ref="strip"
        class="sfp-catstrip-list"
        @pointerdown="startDrag"
        @click.capture="blockClickAfterDrag"
        @dragstart.prevent
      >
        <li v-for="category in categories" :key="category.name">
          <button
            class="sfp-catstrip-card"
            :class="{ 'is-active': category.name === active }"
            type="button"
            :aria-current="category.name === active ? 'true' : undefined"
            @click="emit('select', category.name)"
          >
            <span class="sfp-catstrip-image">
              <img
                v-if="category.image && !failedImages.has(category.image)"
                :src="category.image"
                alt=""
                width="92"
                height="92"
                loading="lazy"
                decoding="async"
                @error="markFailed(category.image)"
              />
            </span>
            <span class="sfp-catstrip-name">{{ storeCategoryName(category.name) }}</span>
          </button>
        </li>
      </ul>
    </nav>
  </div>
</template>
