<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  categories: { type: Array, default: () => [] },
})
const emit = defineEmits(['select'])

const PREVIEW_COUNT = 8
const isShowingAll = ref(false)
const failedImages = ref(new Set())
const visibleCategories = computed(() =>
  isShowingAll.value ? props.categories : props.categories.slice(0, PREVIEW_COUNT),
)

function initials(name) {
  return String(name || '').split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part.charAt(0).toUpperCase()).join('')
}

function markFailed(image) {
  failedImages.value = new Set([...failedImages.value, image])
}
</script>

<template>
  <section class="sfp-section sfp-categories" aria-labelledby="sfp-categories-title">
    <div class="sfp-section-head">
      <h2 id="sfp-categories-title">Shop by Category</h2>
      <button
        v-if="categories.length > PREVIEW_COUNT"
        class="sfp-link"
        type="button"
        :aria-expanded="isShowingAll"
        @click="isShowingAll = !isShowingAll"
      >
        {{ isShowingAll ? 'Show less' : 'View all' }}
      </button>
    </div>

    <ul class="sfp-category-grid">
      <li v-for="category in visibleCategories" :key="category.name">
        <button class="sfp-category-card" type="button" @click="emit('select', category.name)">
          <span class="sfp-category-image">
            <img
              v-if="category.image && !failedImages.has(category.image)"
              :src="category.image"
              alt=""
              width="300"
              height="300"
              loading="lazy"
              decoding="async"
              @error="markFailed(category.image)"
            />
            <span v-else aria-hidden="true">{{ initials(category.name) }}</span>
          </span>
          <span class="sfp-category-name">{{ category.name }}</span>
        </button>
      </li>
    </ul>
  </section>
</template>
