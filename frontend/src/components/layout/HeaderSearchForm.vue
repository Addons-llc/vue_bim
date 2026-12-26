<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { storefrontProfile } from '../../data/storefrontBrand'

const route = useRoute()

const searchPlaceholderIndex = ref(0)
const searchPlaceholderCharacters = ref(0)
const isDeletingSearchPlaceholder = ref(false)
const defaultPlaceholders = ['clothes', 'vegetables', 'fruits', 'grocery', 'meat', 'fish']
const MAX_STORE_PLACEHOLDERS = 6
// A supplier's page suggests that store's own item groups ("Bolo - Hoodies" -> "Hoodies").
const searchPlaceholderCategories = computed(() => {
  if (route.name !== 'supplier-details') {
    return defaultPlaceholders
  }

  const groups = (storefrontProfile.value?.categories || [])
    .map((category) => String(category.name || '').split(' - ').pop().trim())
    .filter(Boolean)

  return groups.length ? [...new Set(groups)].slice(0, MAX_STORE_PLACEHOLDERS) : ['products']
})
const searchPlaceholderTypingDelay = 120
const searchPlaceholderDeletingDelay = 70
const searchPlaceholderWordPause = 900
const searchPlaceholderNextWordPause = 250
let searchPlaceholderTimer

const activeSearchPlaceholder = computed(
  () => searchPlaceholderCategories.value[searchPlaceholderIndex.value] || '',
)

const typedSearchPlaceholder = computed(
  () => activeSearchPlaceholder.value.slice(0, searchPlaceholderCharacters.value),
)

const animatedSearchPlaceholder = computed(
  () => `Search for "${typedSearchPlaceholder.value}"`,
)

function scheduleSearchPlaceholderFrame(delay = searchPlaceholderTypingDelay) {
  searchPlaceholderTimer = window.setTimeout(() => {
    let nextDelay = searchPlaceholderTypingDelay
    const activePlaceholder = activeSearchPlaceholder.value

    if (!isDeletingSearchPlaceholder.value) {
      if (searchPlaceholderCharacters.value < activePlaceholder.length) {
        searchPlaceholderCharacters.value += 1
      } else {
        isDeletingSearchPlaceholder.value = true
        nextDelay = searchPlaceholderWordPause
      }
    } else if (searchPlaceholderCharacters.value > 0) {
      searchPlaceholderCharacters.value -= 1
      nextDelay = searchPlaceholderDeletingDelay
    } else {
      isDeletingSearchPlaceholder.value = false
      searchPlaceholderIndex.value =
        (searchPlaceholderIndex.value + 1) % searchPlaceholderCategories.value.length
      nextDelay = searchPlaceholderNextWordPause
    }

    scheduleSearchPlaceholderFrame(nextDelay)
  }, delay)
}

// Start again from the first word when the page switches to another set of words.
watch(() => searchPlaceholderCategories.value.join('|'), () => {
  searchPlaceholderIndex.value = 0
  searchPlaceholderCharacters.value = 0
  isDeletingSearchPlaceholder.value = false
})

onMounted(() => {
  scheduleSearchPlaceholderFrame()
})

onUnmounted(() => {
  window.clearTimeout(searchPlaceholderTimer)
})
</script>

<template>
  <RouterLink class="search-form" :to="{ name: 'search' }" aria-label="Search products">
    <span class="search-icon" aria-hidden="true">⌕</span>
    <span class="search-input" aria-hidden="true">{{ animatedSearchPlaceholder }}</span>
  </RouterLink>
</template>
