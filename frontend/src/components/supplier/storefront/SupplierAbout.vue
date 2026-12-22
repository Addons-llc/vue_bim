<script setup>
import { computed, ref } from 'vue'

// The store's public profile. Contact details come from the store's own public fields,
// never from the private Supplier record.
const props = defineProps({
  store: { type: Object, required: true },
})

const DESCRIPTION_PREVIEW = 220
const isExpanded = ref(false)
const isLong = computed(() => props.store.description.length > DESCRIPTION_PREVIEW)
const websiteUrl = computed(() => {
  const website = String(props.store.website || '').trim()
  if (!website) return ''
  return /^https?:\/\//i.test(website) ? website : `https://${website}`
})
const websiteLabel = computed(() => websiteUrl.value.replace(/^https?:\/\//i, '').replace(/\/$/, ''))
const sellerSince = computed(() => {
  const value = props.store.sellerSince
  const date = value ? new Date(value) : null
  return date && !Number.isNaN(date.getTime())
    ? date.toLocaleDateString('en-AE', { month: 'long', year: 'numeric' })
    : value
})
const facts = computed(() => [
  { label: 'Store', value: props.store.storeName },
  { label: 'Category', value: props.store.storeType },
  { label: 'Area', value: props.store.area },
  { label: 'Hours', value: props.store.openingTime && props.store.closingTime ? `${props.store.openingTime} – ${props.store.closingTime}` : '' },
  { label: 'Phone', value: props.store.service.supportPhone, href: `tel:${props.store.service.supportPhone}` },
  { label: 'Email', value: props.store.service.supportEmail, href: `mailto:${props.store.service.supportEmail}` },
  { label: 'Website', value: websiteLabel.value, href: websiteUrl.value, external: true },
  { label: 'Seller since', value: sellerSince.value },
].filter((fact) => fact.value))
</script>

<template>
  <section
    v-if="store.description || facts.length"
    id="sfp-about"
    class="sfp-section sfp-about"
    aria-labelledby="sfp-about-title"
  >
    <div class="sfp-about-text">
      <p class="sfp-eyebrow">About the store</p>
      <h2 id="sfp-about-title">About {{ store.name }}</h2>
      <p v-if="store.description" class="sfp-about-description" :class="{ 'is-collapsed': isLong && !isExpanded }">
        {{ store.description }}
      </p>
      <button v-if="isLong" class="sfp-link" type="button" :aria-expanded="isExpanded" @click="isExpanded = !isExpanded">
        {{ isExpanded ? 'Read less' : 'Read more' }}
      </button>
    </div>
    <dl v-if="facts.length" class="sfp-about-facts">
      <div v-for="fact in facts" :key="fact.label">
        <dt>{{ fact.label }}</dt>
        <dd>
          <a
            v-if="fact.href"
            :href="fact.href"
            :target="fact.external ? '_blank' : undefined"
            :rel="fact.external ? 'noopener noreferrer' : undefined"
          >{{ fact.value }}</a>
          <template v-else>{{ fact.value }}</template>
        </dd>
      </div>
    </dl>
  </section>
</template>
