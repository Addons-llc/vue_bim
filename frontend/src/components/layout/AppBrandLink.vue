<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { storefrontBrand } from '../../data/storefrontBrand'

const appBase = import.meta.env.BASE_URL
const route = useRoute()
const failedLogo = ref('')

// On a store page the header carries the store's own logo and links to the store's top.
const storeBrand = computed(() => {
  const brand = storefrontBrand.value
  return route.name === 'supplier-details' ? brand : null
})
const showsLogo = computed(() => Boolean(storeBrand.value?.logo) && storeBrand.value.logo !== failedLogo.value)

watch(() => storefrontBrand.value?.logo, () => {
  failedLogo.value = ''
})
</script>

<template>
  <RouterLink
    v-if="storeBrand"
    class="brand is-store"
    :to="storeBrand.path || route.path"
    :aria-label="storeBrand.name ? `${storeBrand.name} store` : 'Store'"
  >
    <img v-if="showsLogo" class="brand-logo" :src="storeBrand.logo" alt="" @error="failedLogo = storeBrand.logo" />
    <span v-else class="brand-store-name">{{ storeBrand.name }}</span>
  </RouterLink>
  <RouterLink v-else class="brand" :to="{ name: 'home' }" aria-label="Buy in Minutes home">
    <img class="brand-logo" :src="`${appBase}bim.jpeg`" alt="" />
  </RouterLink>
</template>
