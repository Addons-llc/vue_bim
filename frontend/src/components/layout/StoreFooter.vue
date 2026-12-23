<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

// The site footer while a store's page is open. Everything comes from the store's public
// profile (buy_in_minutes/storefront.py); anything the store has not filled in is left out.
const props = defineProps({
  store: { type: Object, required: true },
})

const MAX_CATEGORIES = 5
const year = new Date().getFullYear()
const route = useRoute()
const router = useRouter()
const logoFailed = ref(false)

watch(() => props.store.logo, () => {
  logoFailed.value = false
})

const service = computed(() => props.store.service || {})
// Supplier Website Profile details come first; the Supplier Store ones fill any gaps.
const profileContact = computed(() => props.store.contact || {})
const categories = computed(() => (props.store.categories || []).slice(0, MAX_CATEGORIES))

const facts = computed(() => {
  const { area, openingTime, closingTime, minimumOrder } = props.store

  return [
    { label: 'Address', value: profileContact.value.address },
    { label: 'Area', value: profileContact.value.address ? '' : area },
    {
      label: 'Hours',
      value: profileContact.value.businessHours
        || (openingTime && closingTime ? `${openingTime} – ${closingTime}` : ''),
    },
    { label: 'Delivers to', value: service.value.deliveryAreas },
    { label: 'Minimum order', value: minimumOrder ? `AED ${minimumOrder}` : '' },
    { label: 'Payment', value: (service.value.payments || []).join(', ') },
  ].filter((fact) => fact.value)
})

// wa.me needs the full international number, digits only.
function whatsappUrl(number) {
  const digits = String(number || '').replace(/\D/g, '').replace(/^00/, '').replace(/^0(?=5\d{8}$)/, '971')
  return digits ? `https://wa.me/${digits}` : ''
}

const contacts = computed(() => {
  const phone = profileContact.value.phone || service.value.supportPhone
  const email = profileContact.value.email || service.value.supportEmail
  const whatsapp = profileContact.value.whatsapp || service.value.supportWhatsapp
  const website = String(props.store.website || '').trim()
  const websiteUrl = website && !/^https?:\/\//i.test(website) ? `https://${website}` : website

  return [
    { key: 'phone', label: phone, href: phone ? `tel:${String(phone).replace(/[^\d+]/g, '')}` : '' },
    { key: 'whatsapp', label: 'WhatsApp', href: whatsappUrl(whatsapp), external: true },
    { key: 'email', label: email, href: email ? `mailto:${email}` : '' },
    { key: 'website', label: 'Website', href: websiteUrl, external: true },
  ].filter((contact) => contact.href)
})

// The store's own links from its Supplier Website Profile.
const socialLinks = computed(() => {
  const social = props.store.social || {}

  return [
    { key: 'facebook', label: 'Facebook', href: social.facebook },
    { key: 'instagram', label: 'Instagram', href: social.instagram },
    { key: 'linkedin', label: 'LinkedIn', href: social.linkedin },
    { key: 'map', label: 'Google Maps', href: social.googleMap },
  ].filter((link) => link.href)
})

function categoryLink(category) {
  return { path: route.path, query: category ? { category } : {} }
}

async function openCategory(category) {
  await router.push(categoryLink(category))
  await nextTick()
  document.getElementById('sfp-all-products')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}
</script>

<template>
  <footer class="bf" @touchstart.passive="() => {}">
    <div class="bf-main">
      <section class="bf-brand">
        <RouterLink class="bf-logo" :to="route.path" :aria-label="`${store.name} store`">
          <img v-if="store.logo && !logoFailed" :src="store.logo" alt="" @error="logoFailed = true" />
          <span>{{ store.name }}</span>
        </RouterLink>
        <p v-if="store.description" class="bf-store-text">{{ store.description }}</p>

        <dl v-if="facts.length" class="bf-store-facts">
          <div v-for="fact in facts" :key="fact.label">
            <dt>{{ fact.label }}</dt>
            <dd>{{ fact.value }}</dd>
          </div>
        </dl>

        <div v-if="socialLinks.length" class="bf-social">
          <a
            v-for="link in socialLinks"
            :key="link.key"
            :href="link.href"
            :aria-label="`${store.name} on ${link.label}`"
            :title="link.label"
            target="_blank"
            rel="noopener noreferrer"
          >
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
              <path v-if="link.key === 'facebook'" d="M13.5 21v-8h2.7l.4-3.1h-3.1v-2c0-.9.3-1.5 1.6-1.5h1.6V3.6c-.3 0-1.3-.1-2.4-.1-2.4 0-4 1.5-4 4.1v2.3H7.6V13h2.7v8h3.2Z" />
              <path v-else-if="link.key === 'linkedin'" d="M4 9h3.4v11H4V9Zm1.7-5.4a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM9.6 9h3.2v1.5h.1c.5-.9 1.6-1.8 3.2-1.8 3.4 0 4 2.2 4 5.1V20h-3.4v-5.5c0-1.3 0-3-1.8-3s-2.1 1.4-2.1 2.9V20H9.6V9Z" />
              <path v-else-if="link.key === 'map'" fill-rule="evenodd" d="M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7Zm0 9.5a2.5 2.5 0 1 1 0-5 2.5 2.5 0 0 1 0 5Z" />
              <g v-else fill="none" stroke="currentColor" stroke-width="2">
                <rect x="3.5" y="3.5" width="17" height="17" rx="5" />
                <circle cx="12" cy="12" r="4" />
                <circle cx="17" cy="7" r="0.6" />
              </g>
            </svg>
          </a>
        </div>
      </section>

      <nav class="bf-links" aria-label="Footer navigation">
        <div>
          <h2>Shop</h2>
          <a :href="router.resolve(categoryLink('')).href" @click.exact.prevent="openCategory('')">All products</a>
          <a
            v-for="category in categories"
            :key="category.name"
            :href="router.resolve(categoryLink(category.name)).href"
            @click.exact.prevent="openCategory(category.name)"
          >{{ category.name }}</a>
        </div>

        <div v-if="contacts.length">
          <h2>Contact</h2>
          <a
            v-for="contact in contacts"
            :key="contact.key"
            :href="contact.href"
            :target="contact.external ? '_blank' : undefined"
            :rel="contact.external ? 'noopener noreferrer' : undefined"
          >{{ contact.label }}</a>
        </div>

        <div>
          <h2>Support</h2>
          <RouterLink :to="{ name: 'orders' }">Track order</RouterLink>
          <RouterLink :to="{ name: 'stores' }">All stores</RouterLink>
          <RouterLink :to="{ name: 'terms-and-conditions' }">Terms &amp; Conditions</RouterLink>
        </div>
      </nav>
    </div>

    <div class="bf-bottom">
      <span>© {{ year }} {{ store.name }}</span>
      <span class="bf-bottom-tag">Powered by <RouterLink :to="{ name: 'home' }">Buy In Minutes</RouterLink></span>
    </div>
  </footer>
</template>
