<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, watchEffect } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getProductReviews } from '../api/reviewApi'
import { getStorefront, getStorefrontHighlights, getStorefrontProducts } from '../api/storefrontApi'
import SupplierAbout from '../components/supplier/storefront/SupplierAbout.vue'
import SupplierCategoryBar from '../components/supplier/storefront/SupplierCategoryBar.vue'
import SupplierCategoryHeader from '../components/supplier/storefront/SupplierCategoryHeader.vue'
import SupplierCategoryGrid from '../components/supplier/storefront/SupplierCategoryGrid.vue'
import SupplierHero from '../components/supplier/storefront/SupplierHero.vue'
import SupplierProductGrid from '../components/supplier/storefront/SupplierProductGrid.vue'
import SupplierProductSection from '../components/supplier/storefront/SupplierProductSection.vue'
import SupplierReviews from '../components/supplier/storefront/SupplierReviews.vue'
import SupplierServiceStrip from '../components/supplier/storefront/SupplierServiceStrip.vue'
import { pageTitle, usePageMeta } from '../composables/usePageMeta'
import { saveSelectedProduct } from '../data/productSelectionStore'
import { getStoreBannerCopy } from '../data/storeBannerCopy'
import { clearStorefrontBrand, setStorefrontBrand, setStorefrontProfile } from '../data/storefrontBrand'
import { productRoute } from '../utils/productRoute'

const PAGE_LENGTH = 12
const SORTS = ['newest', 'price-asc', 'price-desc']

const route = useRoute()
const router = useRouter()
const supplierParam = computed(() => String(route.params.supplierName || '').trim())

/* ---------- State ---------- */

const store = ref(null)
const storeStatus = ref('loading') // loading | ready | not-found | error
const featured = ref([])
const featuredMode = ref('featured')
const picks = ref([])
const highlightsError = ref(false)
const products = ref([])
const total = ref(0)
const priceBounds = ref(null)
const productsLoading = ref(true)
const productsLoadingMore = ref(false)
const productsError = ref(false)
const reviews = ref([])
const pageRoot = ref(null)

// Each loader ignores answers to requests that a newer one has replaced.
let storeRequestId = 0
let productsRequestId = 0
let highlightsRequestId = 0

/* ---------- Filters live in the URL query ---------- */

const filters = computed(() => {
  const query = route.query
  const text = (value) => (Array.isArray(value) ? value[0] : value) || ''

  return {
    category: text(query.category),
    search: text(query.q),
    minPrice: text(query.min),
    maxPrice: text(query.max),
    inStock: text(query.stock) === '1',
    sort: SORTS.includes(text(query.sort)) ? text(query.sort) : 'newest',
  }
})
const filtersKey = computed(() => JSON.stringify(filters.value))
const hasActiveFilters = computed(() => {
  const value = filters.value
  return Boolean(value.search || value.category || value.minPrice || value.maxPrice || value.inStock)
})

function updateFilters(partial, { replace = false } = {}) {
  const next = { ...filters.value, ...partial }
  const query = {}

  if (next.category) query.category = next.category
  if (next.search) query.q = next.search
  if (next.minPrice !== '') query.min = next.minPrice
  if (next.maxPrice !== '') query.max = next.maxPrice
  if (next.inStock) query.stock = '1'
  if (next.sort && next.sort !== 'newest') query.sort = next.sort

  if (JSON.stringify(query) === JSON.stringify(route.query)) {
    return undefined
  }

  return router[replace ? 'replace' : 'push']({ query })
}

function clearFilters() {
  // Inside a category, clearing the filters keeps the category itself.
  const category = isCategoryView.value ? filters.value.category : ''
  updateFilters({ category, search: '', minPrice: '', maxPrice: '', inStock: false })
}

async function scrollToProducts() {
  await nextTick()
  document.getElementById('sfp-all-products')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function selectCategory(category) {
  // Another category starts afresh, at the top of its own page.
  await updateFilters({ category, search: '', minPrice: '', maxPrice: '', inStock: false })
  await nextTick()
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

/* ---------- Loading ---------- */

async function loadProducts({ append = false } = {}) {
  const requestId = ++productsRequestId
  const supplier = supplierParam.value
  const value = filters.value

  productsError.value = false
  if (append) {
    productsLoadingMore.value = true
  } else {
    productsLoading.value = true
  }

  try {
    const result = await getStorefrontProducts({
      supplier,
      category: value.category,
      search: value.search,
      minPrice: value.minPrice,
      maxPrice: value.maxPrice,
      inStock: value.inStock,
      sort: value.sort,
      start: append ? products.value.length : 0,
      pageLength: PAGE_LENGTH,
    })

    if (requestId !== productsRequestId) {
      return
    }

    // Load more can overlap items that moved between pages: keep each product once.
    const seen = new Set(append ? products.value.map((product) => product.id) : [])
    const incoming = result.items.filter((product) => !seen.has(product.id) && seen.add(product.id))

    products.value = append ? [...products.value, ...incoming] : incoming
    total.value = result.total
    priceBounds.value = result.priceBounds
  } catch {
    if (requestId === productsRequestId) {
      productsError.value = true
      if (!append) {
        products.value = []
        total.value = 0
      }
    }
  } finally {
    if (requestId === productsRequestId) {
      productsLoading.value = false
      productsLoadingMore.value = false
    }
  }
}

async function loadHighlights() {
  const requestId = ++highlightsRequestId
  highlightsError.value = false

  try {
    const result = await getStorefrontHighlights(supplierParam.value)

    if (requestId === highlightsRequestId) {
      featured.value = result.featured
      featuredMode.value = result.featuredMode
      picks.value = result.picks
    }
  } catch {
    if (requestId === highlightsRequestId) {
      highlightsError.value = true
    }
  }
}

async function loadReviews(supplier) {
  const loaded = await getProductReviews('', supplier).catch(() => [])

  if (store.value && (store.value.supplier || store.value.id) === supplier) {
    reviews.value = loaded
  }
}

function resetStore() {
  store.value = null
  featured.value = []
  featuredMode.value = 'featured'
  picks.value = []
  highlightsError.value = false
  products.value = []
  total.value = 0
  priceBounds.value = null
  productsError.value = false
  reviews.value = []
}

async function loadStore() {
  const requestId = ++storeRequestId
  resetStore()
  storeStatus.value = 'loading'
  productsLoading.value = true

  try {
    const result = await getStorefront(supplierParam.value)

    if (requestId !== storeRequestId) {
      return
    }

    if (!result.found) {
      storeStatus.value = 'not-found'
      return
    }

    store.value = result
    storeStatus.value = 'ready'

    if (result.productCount) {
      loadProducts()
      loadHighlights()
    }

    loadReviews(result.supplier || result.id)
  } catch {
    if (requestId === storeRequestId) {
      storeStatus.value = 'error'
    }
  }
}

// A new supplier clears the old data and loads everything; a new query reloads the list only.
watch([supplierParam, filtersKey], ([supplier], [previousSupplier] = []) => {
  // Leaving for another page changes the route before this page unmounts.
  if (route.name !== 'supplier-details') {
    return
  }

  if (supplier !== previousSupplier) {
    loadStore()
    return
  }

  if (storeStatus.value === 'ready' && store.value?.productCount) {
    loadProducts()
  }
}, { immediate: true })

/* ---------- Derived ---------- */

const rating = computed(() => {
  const ratings = reviews.value.map((review) => review.rating).filter((value) => value > 0)
  return {
    count: ratings.length,
    average: ratings.length ? ratings.reduce((sum, value) => sum + value, 0) / ratings.length : 0,
  }
})
const hasProducts = computed(() => Boolean(store.value?.productCount))
const isCategoryView = computed(() =>
  hasProducts.value && store.value.categories.some((category) => category.name === filters.value.category),
)
const showDiscovery = computed(() => hasProducts.value && !hasActiveFilters.value)
const featuredTitle = computed(() => (featuredMode.value === 'new' ? 'New Arrivals' : 'Featured Products'))
const featuredEyebrow = computed(() => (featuredMode.value === 'new' ? 'Just arrived' : 'Selected for you'))

function openProductDetails(product) {
  saveSelectedProduct(product)
  router.push(productRoute(product))
}

/* ---------- Sticky offset (the site header height changes with the screen) ---------- */

let headerResizeObserver = null

function trackHeaderHeight() {
  const header = document.querySelector('.app-header')

  if (!header || !pageRoot.value) {
    return
  }

  const apply = () => pageRoot.value?.style.setProperty('--sfp-header-offset', `${header.offsetHeight}px`)
  apply()

  if (typeof ResizeObserver !== 'undefined') {
    headerResizeObserver = new ResizeObserver(apply)
    headerResizeObserver.observe(header)
  }
}

onMounted(async () => {
  await nextTick()
  trackHeaderHeight()
})

/* ---------- Site header and footer show this store ---------- */

watch(
  [() => (storeStatus.value === 'ready' && store.value ? store.value : null), storeStatus],
  ([value]) => {
    if (value) {
      setStorefrontBrand({ logo: value.logo, name: value.name, path: route.path })
      setStorefrontProfile(value)
    } else {
      clearStorefrontBrand()
      // No flash of the Buy In Minutes logo while the store loads.
      if (storeStatus.value === 'loading') setStorefrontBrand({})
    }
  },
  { immediate: true },
)

/* ---------- SEO ---------- */

// Keep in step with storefront_description() in buy_in_minutes/storefront.py.
function storefrontDescription(value) {
  if (value.description) {
    return value.description
  }

  const categories = value.categories.slice(0, 3).map((category) => category.name)
  let text = value.productCount
    ? `Shop ${value.productCount} ${value.productCount === 1 ? 'product' : 'products'} from ${value.name}`
    : `Shop ${value.name}`

  if (value.area) text += ` in ${value.area}`
  if (categories.length) text += `: ${categories.join(', ')}`

  return `${text}. Delivered in minutes with Buy In Minutes.`
}

usePageMeta(() => {
  if (storeStatus.value === 'ready' && store.value) {
    return {
      title: pageTitle(store.value.name),
      description: storefrontDescription(store.value),
      image: store.value.logo,
      path: route.path,
    }
  }

  if (storeStatus.value === 'not-found') {
    return { title: pageTitle('Store not found'), path: route.path, noindex: true }
  }

  return null
})

const JSON_LD_ID = 'sfp-store-json-ld'

function removeJsonLd() {
  document.getElementById(JSON_LD_ID)?.remove()
}

// Store structured data with confirmed fields only. The server renders the same block on a
// first visit, so skip it when that one is already on the page.
watchEffect(() => {
  removeJsonLd()

  const value = store.value
  if (storeStatus.value !== 'ready' || !value) {
    return
  }

  const serverBlock = [...document.querySelectorAll('script[type="application/ld+json"]')]
    .some((element) => element.textContent.includes('"Store"') && element.textContent.includes(value.name))
  if (serverBlock) {
    return
  }

  const data = {
    '@context': 'https://schema.org',
    '@type': 'Store',
    name: value.name,
    url: window.location.href.split('?')[0],
    description: storefrontDescription(value),
  }
  if (value.logo) data.image = new URL(value.logo, window.location.origin).href
  if (value.service.supportPhone) data.telephone = value.service.supportPhone
  if (value.area) data.address = { '@type': 'PostalAddress', addressLocality: value.area, addressCountry: 'AE' }
  if (value.openingTime && value.closingTime) data.openingHours = `Mo-Su ${value.openingTime}-${value.closingTime}`
  if (rating.value.count) {
    data.aggregateRating = {
      '@type': 'AggregateRating',
      ratingValue: rating.value.average.toFixed(1),
      reviewCount: rating.value.count,
    }
  }

  const element = document.createElement('script')
  element.id = JSON_LD_ID
  element.type = 'application/ld+json'
  element.textContent = JSON.stringify(data)
  document.head.appendChild(element)
})

onBeforeUnmount(() => {
  clearStorefrontBrand()
  headerResizeObserver?.disconnect()
  removeJsonLd()
})
</script>

<template>
  <div ref="pageRoot" class="sfp-page">
    <!-- Loading -->
    <div v-if="storeStatus === 'loading'" class="sfp-loading" aria-busy="true">
      <span class="sfp-visually-hidden" role="status">Loading store…</span>
      <span class="sfp-skeleton is-hero" aria-hidden="true" />
      <ul class="sfp-product-grid" aria-hidden="true">
        <li v-for="index in 4" :key="index" class="sfp-skeleton-card">
          <span class="sfp-skeleton is-image" />
          <span class="sfp-skeleton is-line" />
          <span class="sfp-skeleton is-line is-short" />
        </li>
      </ul>
    </div>

    <!-- Supplier not found -->
    <div v-else-if="storeStatus === 'not-found'" class="sfp-state is-page">
      <h1>We couldn't find this store</h1>
      <p>The link may be wrong, or the store is no longer on Buy In Minutes.</p>
      <RouterLink class="sfp-btn is-dark" :to="{ name: 'stores' }">Browse all stores</RouterLink>
    </div>

    <!-- API error -->
    <div v-else-if="storeStatus === 'error'" class="sfp-state is-page" role="alert">
      <h1>Something went wrong</h1>
      <p>We couldn't load this store. Check your connection and try again.</p>
      <button class="sfp-btn is-dark" type="button" @click="loadStore">Try again</button>
    </div>

    <template v-else-if="store">
      <!-- The page's only H1: the store's own header row was removed, the site header carries its logo. -->
      <h1 class="sfp-visually-hidden">{{ store.name }}</h1>

      <p v-if="store.isOpen === false" class="sfp-notice" role="status">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></svg>
        <span>
          {{ store.name }} is closed right now<template v-if="store.openingTime"> and opens at {{ store.openingTime }}</template>.
          You can still browse the store.
        </span>
      </p>

      <SupplierCategoryBar
        v-if="hasProducts && store.categories.length"
        :categories="store.categories"
        :active="filters.category"
        @select="selectCategory"
      />

      <SupplierCategoryHeader
        v-if="isCategoryView"
        :categories="store.categories"
        :active="filters.category"
        :store-name="store.name"
        @select="selectCategory"
        @home="selectCategory('')"
      />

      <template v-if="showDiscovery">
        <SupplierHero
          :banners="store.banners"
          :copy="getStoreBannerCopy(store)"
          :store-name="store.name"
          :logo="store.logo"
          @shop="scrollToProducts"
        />

        <SupplierCategoryGrid
          v-if="store.categories.length"
          :categories="store.categories"
          @select="selectCategory"
        />

        <SupplierProductSection
          v-if="featured.length || highlightsError"
          section-id="sfp-featured"
          :eyebrow="featuredEyebrow"
          :title="featuredTitle"
          :products="featured"
          :error="highlightsError"
          @select="openProductDetails"
          @retry="loadHighlights"
        />

        <SupplierProductSection
          v-if="picks.length >= 4"
          section-id="sfp-picks"
          eyebrow="Trending now"
          :title="`${store.name} Picks`"
          :products="picks"
          layout="row"
          soft
          @select="openProductDetails"
        />
      </template>

      <SupplierHero
        v-else-if="!hasProducts"
        :banners="store.banners"
        :store-name="store.name"
        :logo="store.logo"
        @shop="scrollToProducts"
      />

      <SupplierProductGrid
        v-if="hasProducts"
        :products="products"
        :total="total"
        :loading="productsLoading"
        :loading-more="productsLoadingMore"
        :error="productsError"
        :categories="store.categories"
        :price-bounds="priceBounds"
        :filters="filters"
        :has-active-filters="hasActiveFilters"
        :category-view="isCategoryView"
        @update-filters="updateFilters"
        @clear="clearFilters"
        @load-more="loadProducts({ append: true })"
        @retry="loadProducts"
        @select="openProductDetails"
      />
      <div v-else id="sfp-all-products" class="sfp-state">
        <h2>This store is adding products soon</h2>
        <p>Check back shortly, or explore other stores in the meantime.</p>
        <RouterLink class="sfp-btn is-outline" :to="{ name: 'stores' }">Browse all stores</RouterLink>
      </div>

      <SupplierReviews :reviews="reviews" :store-name="store.name" />
      <SupplierAbout :store="store" />
      <SupplierServiceStrip />
    </template>
  </div>
</template>
