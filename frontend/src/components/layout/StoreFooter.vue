<script setup>
import { computed, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { mapEmbedUrl } from '../../utils/mapEmbed'

// The site footer while a store's page is open. Everything comes from the store's public
// profile (buy_in_minutes/storefront.py); anything the store has not filled in is left out.
const props = defineProps({
  store: { type: Object, required: true },
})

const year = new Date().getFullYear()
const route = useRoute()
const router = useRouter()

const companyName = computed(() => props.store.companyName || props.store.name)
// Supplier Website Profile details come first; the Supplier Store ones fill any gaps.
const contact = computed(() => {
  const profile = props.store.contact || {}
  const service = props.store.service || {}
  const { area, openingTime, closingTime } = props.store
  const phone = profile.phone || service.supportPhone || ''
  const email = profile.email || service.supportEmail || ''

  return {
    address: profile.address || area || '',
    hours: profile.businessHours || (openingTime && closingTime ? `${openingTime} – ${closingTime}` : ''),
    phone,
    phoneUrl: `tel:${String(phone).replace(/[^\d+]/g, '')}`,
    email,
    whatsappUrl: whatsappUrl(profile.whatsapp || service.supportWhatsapp),
  }
})

// wa.me needs the full international number, digits only.
function whatsappUrl(number) {
  const digits = String(number || '').replace(/\D/g, '').replace(/^00/, '').replace(/^0(?=5\d{8}$)/, '971')
  return digits ? `https://wa.me/${digits}` : ''
}

const mapUrl = computed(() => props.store.social?.googleMap || '')
const mapEmbed = computed(() => mapEmbedUrl(mapUrl.value, props.store.contact?.address))

const socialLinks = computed(() => {
  const social = props.store.social || {}

  return [
    { key: 'facebook', label: 'Facebook', href: social.facebook },
    { key: 'instagram', label: 'Instagram', href: social.instagram },
    { key: 'linkedin', label: 'LinkedIn', href: social.linkedin },
  ].filter((link) => link.href)
})

const menu = computed(() => [
  { label: 'Home', target: '' },
  { label: 'About Us', target: 'sfp-about' },
  { label: 'Categories', target: 'sfp-categories-title', hidden: !props.store.categories?.length },
  { label: 'Products', target: 'sfp-all-products' },
  { label: 'Contact Us', target: 'bfs-contact' },
].filter((item) => !item.hidden))

// A filtered product list hides some sections, so go back to the plain store page first.
async function openSection(target) {
  if (Object.keys(route.query).length) {
    await router.push({ path: route.path })
    await nextTick()
  }

  if (target) {
    // The product list can be longer than the screen, so show its start.
    const block = target === 'sfp-all-products' ? 'start' : 'center'
    document.getElementById(target)?.scrollIntoView({ behavior: 'smooth', block })
  } else {
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
}
</script>

<template>
  <footer class="bf bf-store" @touchstart.passive="() => {}">
    <div class="bfs-main">
      <section id="bfs-contact" class="bfs-column is-contact">
        <h2>Contact Us</h2>
        <p class="bfs-company">{{ companyName }}</p>
        <p v-if="contact.address" class="bfs-address">{{ contact.address }}</p>
        <p v-if="contact.phone">
          <a :href="contact.phoneUrl">
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor"><path d="M6.6 10.8a15 15 0 0 0 6.6 6.6l2.2-2.2c.3-.3.7-.4 1-.2 1.2.4 2.4.6 3.6.6.6 0 1 .4 1 1V20c0 .6-.4 1-1 1A17 17 0 0 1 3 4c0-.6.4-1 1-1h3.5c.6 0 1 .4 1 1 0 1.2.2 2.4.6 3.6.1.3 0 .7-.2 1Z" /></svg>
            {{ contact.phone }}
          </a>
        </p>
        <p v-if="contact.whatsappUrl">
          <a :href="contact.whatsappUrl" target="_blank" rel="noopener noreferrer">
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M12 3.5a8.5 8.5 0 0 0-7.3 12.8L3.5 20.5l4.3-1.1A8.5 8.5 0 1 0 12 3.5Z" /></svg>
            WhatsApp
          </a>
        </p>
        <p v-if="contact.email">
          <a :href="`mailto:${contact.email}`">
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3.5 7.5 8.5 6 8.5-6" /></svg>
            {{ contact.email }}
          </a>
        </p>
        <p v-if="contact.hours" class="bfs-address">Hours: {{ contact.hours }}</p>
      </section>

      <section class="bfs-column is-about">
        <h2>About Us</h2>
        <template v-if="store.description">
          <p class="bfs-about">{{ store.description }}</p>
          <button class="bfs-more" type="button" @click="openSection('sfp-about')">Read More</button>
        </template>
        <div v-if="socialLinks.length" class="bfs-social">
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
              <g v-else fill="none" stroke="currentColor" stroke-width="2">
                <rect x="3.5" y="3.5" width="17" height="17" rx="5" />
                <circle cx="12" cy="12" r="4" />
                <circle cx="17" cy="7" r="0.6" />
              </g>
            </svg>
          </a>
        </div>
      </section>

      <section v-if="mapUrl" class="bfs-column is-location">
        <h2>Location</h2>
        <iframe
          v-if="mapEmbed"
          :src="mapEmbed"
          :title="`Map showing ${store.name}`"
          loading="lazy"
          referrerpolicy="no-referrer-when-downgrade"
          allowfullscreen
        ></iframe>
        <p v-else><a :href="mapUrl" target="_blank" rel="noopener noreferrer">View on Google Maps</a></p>
      </section>
    </div>

    <div class="bfs-policy">
      <RouterLink :to="{ name: 'privacy-policy' }">Privacy Policy <span aria-hidden="true">›</span></RouterLink>
    </div>

    <div class="bfs-bottom">
      <span>© {{ year }} {{ companyName }}. All Rights Reserved.</span>
      <nav aria-label="Store footer navigation">
        <button v-for="item in menu" :key="item.label" type="button" @click="openSection(item.target)">{{ item.label }}</button>
      </nav>
    </div>
  </footer>
</template>
