<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { APP_BASE } from '../../../router/base'

// Banners with real HTML text over the image, or finished artwork (no headline), which is shown
// whole and is clickable all over. With no banner (or only broken
// images) a branded block with the store's logo and name takes its place.
const props = defineProps({
  banners: { type: Array, default: () => [] },
  storeName: { type: String, required: true },
  logo: { type: String, default: '' },
  // Optional welcome message over artwork banners: { label, headline, text, buttonLabel }.
  copy: { type: Object, default: null },
})
const emit = defineEmits(['shop'])
const router = useRouter()

const AUTOPLAY_MS = 6000
const brokenImages = ref(new Set())
const activeIndex = ref(0)
const isPaused = ref(false)
const prefersReducedMotion = ref(false)
let timer = 0
let touchStartX = null

const slides = computed(() => props.banners.filter((banner) => !brokenImages.value.has(banner.desktopImage)))
const hasControls = computed(() => slides.value.length > 1)
const isAutoplaying = computed(() => hasControls.value && !isPaused.value && !prefersReducedMotion.value)
const initials = computed(() =>
  props.storeName.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part.charAt(0).toUpperCase()).join(''),
)
const hasLogo = ref(true)
// Artwork must not be cropped, so the banner takes the shape of the first image.
const isArtwork = computed(() => slides.value.length > 0 && slides.value.every((banner) => !banner.headline))
const artworkRatio = ref(16 / 9)

function onImageLoad(event, index) {
  const { naturalWidth, naturalHeight } = event.target

  if (index === 0 && naturalWidth && naturalHeight) {
    artworkRatio.value = naturalWidth / naturalHeight
  }
}

function goTo(index) {
  const count = slides.value.length
  activeIndex.value = count ? (index + count) % count : 0
}

function restartTimer() {
  window.clearInterval(timer)

  if (isAutoplaying.value) {
    timer = window.setInterval(() => goTo(activeIndex.value + 1), AUTOPLAY_MS)
  }
}

function step(offset) {
  goTo(activeIndex.value + offset)
  restartTimer()
}

function onTouchStart(event) {
  touchStartX = event.touches[0]?.clientX ?? null
}

function onTouchEnd(event) {
  if (touchStartX === null) {
    return
  }

  const distance = (event.changedTouches[0]?.clientX ?? touchStartX) - touchStartX
  touchStartX = null

  if (Math.abs(distance) > 40) {
    step(distance < 0 ? 1 : -1)
  }
}

function markBroken(banner) {
  brokenImages.value = new Set([...brokenImages.value, banner.desktopImage])
}

function isExternal(link) {
  return /^https?:\/\//i.test(link) && !link.startsWith(window.location.origin)
}

// Banner links may be a path inside the app (with or without the /buy-in-minutes base),
// a full link, or empty (scroll to the store's products).
function openBanner(banner) {
  const link = String(banner.link || '').trim()

  if (!link) {
    emit('shop')
    return
  }

  if (isExternal(link)) {
    window.open(link, '_blank', 'noopener')
    return
  }

  const base = APP_BASE.replace(/\/$/, '')
  const path = link.replace(window.location.origin, '').replace(new RegExp(`^${base}(?=/|$)`), '') || '/'
  router.push(path)
}

watch(() => props.banners, () => {
  brokenImages.value = new Set()
  activeIndex.value = 0
  restartTimer()
})
watch(slides, () => {
  if (activeIndex.value >= slides.value.length) {
    goTo(0)
  }
  restartTimer()
})
watch(isAutoplaying, restartTimer)

onMounted(() => {
  prefersReducedMotion.value = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  restartTimer()
})

onBeforeUnmount(() => window.clearInterval(timer))
</script>

<template>
  <section
    v-if="slides.length"
    class="sfp-hero"
    :class="{ 'is-artwork': isArtwork, 'has-welcome': isArtwork && copy }"
    :style="isArtwork ? { '--sfp-hero-ratio': artworkRatio } : undefined"
    aria-roledescription="carousel"
    :aria-label="`${storeName} offers`"
    @touchstart.passive="onTouchStart"
    @touchend="onTouchEnd"
  >
    <div class="sfp-hero-track">
      <article
        v-for="(banner, index) in slides"
        :key="banner.desktopImage"
        class="sfp-hero-slide"
        :class="{ 'is-active': index === activeIndex, 'is-image-only': !banner.headline }"
        aria-roledescription="slide"
        :aria-label="`${index + 1} of ${slides.length}`"
        :aria-hidden="index !== activeIndex"
        :inert="index !== activeIndex || undefined"
      >
        <img
          v-if="!banner.headline"
          class="sfp-hero-backdrop"
          :src="banner.desktopImage"
          alt=""
          aria-hidden="true"
          :loading="index === 0 ? 'eager' : 'lazy'"
        />
        <picture class="sfp-hero-image">
          <source v-if="banner.mobileImage" media="(max-width: 767px)" :srcset="banner.mobileImage" />
          <img
            :src="banner.desktopImage"
            :alt="banner.headline ? '' : `${storeName} banner ${index + 1}`"
            width="1600"
            height="600"
            :loading="index === 0 ? 'eager' : 'lazy'"
            :fetchpriority="index === 0 ? 'high' : 'auto'"
            decoding="async"
            @load="onImageLoad($event, index)"
            @error="markBroken(banner)"
          />
        </picture>
        <button
          v-if="!banner.headline"
          class="sfp-hero-hit"
          type="button"
          :aria-label="`Shop ${storeName}`"
          @click="openBanner(banner)"
        />
        <div v-else class="sfp-hero-copy">
          <p v-if="banner.label" class="sfp-eyebrow is-light">{{ banner.label }}</p>
          <h2>{{ banner.headline }}</h2>
          <p v-if="banner.text" class="sfp-hero-text">{{ banner.text }}</p>
          <button class="sfp-btn is-light" type="button" @click="openBanner(banner)">
            {{ banner.buttonLabel || 'Shop now' }}
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6" /></svg>
          </button>
        </div>
      </article>
    </div>

    <div v-if="isArtwork && copy" class="sfp-hero-welcome">
      <p class="sfp-eyebrow is-light">{{ copy.label }}</p>
      <h2>{{ copy.headline }}</h2>
      <p v-if="copy.text">{{ copy.text }}</p>
      <button class="sfp-btn is-light" type="button" @click="emit('shop')">
        {{ copy.buttonLabel }}
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6" /></svg>
      </button>
    </div>

    <template v-if="hasControls">
      <button class="sfp-hero-arrow is-prev" type="button" aria-label="Previous banner" @click="step(-1)">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 5-7 7 7 7" /></svg>
      </button>
      <button class="sfp-hero-arrow is-next" type="button" aria-label="Next banner" @click="step(1)">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7" /></svg>
      </button>
      <div class="sfp-hero-controls">
        <button
          v-for="(banner, index) in slides"
          :key="banner.desktopImage"
          class="sfp-hero-dot"
          :class="{ 'is-active': index === activeIndex }"
          type="button"
          :aria-label="`Show banner ${index + 1}`"
          :aria-current="index === activeIndex ? 'true' : undefined"
          @click="goTo(index); restartTimer()"
        />
        <button
          class="sfp-hero-pause"
          type="button"
          :aria-label="isPaused ? 'Play banners' : 'Pause banners'"
          @click="isPaused = !isPaused"
        >
          <svg v-if="isPaused" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14l11-7Z" /></svg>
          <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5v14M15 5v14" /></svg>
        </button>
      </div>
    </template>
  </section>

  <section v-else class="sfp-hero is-fallback" :aria-label="`${storeName} store`">
    <div class="sfp-hero-fallback">
      <span class="sfp-hero-fallback-logo">
        <img v-if="logo && hasLogo" :src="logo" alt="" width="112" height="112" @error="hasLogo = false" />
        <span v-else aria-hidden="true">{{ initials }}</span>
      </span>
      <div>
        <p class="sfp-eyebrow">Welcome to</p>
        <h2>{{ storeName }}</h2>
        <button class="sfp-btn is-dark" type="button" @click="emit('shop')">
          Shop now
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6" /></svg>
        </button>
      </div>
    </div>
  </section>
</template>
