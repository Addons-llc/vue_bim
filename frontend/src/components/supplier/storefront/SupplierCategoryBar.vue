<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { storeCategoryName } from '../../../utils/storeCategoryName'

// The store's biggest categories in one line above the banner; the rest open under "More".
const props = defineProps({
  categories: { type: Array, default: () => [] },
  active: { type: String, default: '' },
})
const emit = defineEmits(['select'])

const VISIBLE_COUNT = 6
const root = ref(null)
const moreButton = ref(null)
const isOpen = ref(false)
const visible = computed(() => props.categories.slice(0, VISIBLE_COUNT))
const remaining = computed(() => props.categories.slice(VISIBLE_COUNT))
const isActiveInMore = computed(() => remaining.value.some((category) => category.name === props.active))

function select(category) {
  isOpen.value = false
  emit('select', category.name)
}

async function closeAndRefocus() {
  if (isOpen.value) {
    isOpen.value = false
    await nextTick()
    moreButton.value?.focus()
  }
}

function closeFromOutside(event) {
  if (isOpen.value && !root.value?.contains(event.target)) {
    isOpen.value = false
  }
}

onMounted(() => {
  document.addEventListener('pointerdown', closeFromOutside)
  document.addEventListener('focusin', closeFromOutside)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', closeFromOutside)
  document.removeEventListener('focusin', closeFromOutside)
})
</script>

<template>
  <nav ref="root" class="sfp-catbar" aria-label="Store categories" @keydown.esc="closeAndRefocus">
    <div class="sfp-catbar-inner">
      <ul class="sfp-catbar-list">
        <li v-for="category in visible" :key="category.name">
          <button
            class="sfp-catbar-item"
            :class="{ 'is-active': category.name === active }"
            type="button"
            :aria-current="category.name === active ? 'true' : undefined"
            @click="select(category)"
          >
            {{ storeCategoryName(category.name) }}
          </button>
        </li>
      </ul>

      <div v-if="remaining.length" class="sfp-catbar-more">
        <button
          ref="moreButton"
          class="sfp-catbar-item"
          :class="{ 'is-active': isActiveInMore }"
          type="button"
          :aria-expanded="isOpen"
          aria-controls="sfp-catbar-menu"
          @click="isOpen = !isOpen"
        >
          More
          <svg :class="{ 'is-open': isOpen }" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
        </button>
        <ul v-show="isOpen" id="sfp-catbar-menu" class="sfp-catbar-menu">
          <li v-for="category in remaining" :key="category.name">
            <button
              class="sfp-catbar-option"
              :class="{ 'is-active': category.name === active }"
              type="button"
              :aria-current="category.name === active ? 'true' : undefined"
              @click="select(category)"
            >
              {{ storeCategoryName(category.name) }}
            </button>
          </li>
        </ul>
      </div>
    </div>
  </nav>
</template>
