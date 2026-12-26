<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import SupplierProductCard from './SupplierProductCard.vue'

// All Products: sorting and filters run on the server (see the page's loadProducts), this
// component only shows them and reports changes. Filters sit in a side panel on desktop and
// a bottom sheet on mobile.
const props = defineProps({
  products: { type: Array, default: () => [] },
  total: { type: Number, default: 0 },
  loading: { type: Boolean, default: false },
  loadingMore: { type: Boolean, default: false },
  error: { type: Boolean, default: false },
  categories: { type: Array, default: () => [] },
  priceBounds: { type: Object, default: null },
  filters: { type: Object, required: true },
  hasActiveFilters: { type: Boolean, default: false },
  // One category's page: the category is picked above the grid, not in the filters.
  categoryView: { type: Boolean, default: false },
})
const emit = defineEmits(['update-filters', 'clear', 'load-more', 'retry', 'select'])

const SORT_OPTIONS = [
  { value: 'newest', label: 'Newest' },
  { value: 'price-asc', label: 'Price: low to high' },
  { value: 'price-desc', label: 'Price: high to low' },
]

const isSheetOpen = ref(false)
const isMobile = ref(false)
const sheetCloseButton = ref(null)
const filterButton = ref(null)
const minPriceDraft = ref(props.filters.minPrice)
const maxPriceDraft = ref(props.filters.maxPrice)
let mediaQuery = null

const hasMore = computed(() => props.products.length < props.total)
const countLabel = computed(() => (props.total === 1 ? '1 product' : `${props.total} products`))
const activeChips = computed(() => {
  const chips = []

  if (props.filters.search) chips.push({ key: 'search', label: `“${props.filters.search}”` })
  if (props.filters.category && !props.categoryView) chips.push({ key: 'category', label: props.filters.category })
  if (props.filters.minPrice !== '') chips.push({ key: 'minPrice', label: `From AED ${props.filters.minPrice}` })
  if (props.filters.maxPrice !== '') chips.push({ key: 'maxPrice', label: `Up to AED ${props.filters.maxPrice}` })
  if (props.filters.inStock) chips.push({ key: 'inStock', label: 'In stock' })

  return chips
})
// The slider needs a real range; a store without prices has none.
const priceLimit = computed(() => (props.priceBounds ? Math.ceil(props.priceBounds.max) : 0))
const hasPriceSlider = computed(() => props.categoryView && priceLimit.value > 0)
const sliderPrice = computed(() => (maxPriceDraft.value === '' ? priceLimit.value : Number(maxPriceDraft.value)))
const pricePlaceholder = computed(() => ({
  min: props.priceBounds ? String(Math.floor(props.priceBounds.min)) : '0',
  max: props.priceBounds ? String(Math.ceil(props.priceBounds.max)) : '',
}))

function update(partial) {
  emit('update-filters', partial)
}

function removeChip(key) {
  update({ [key]: key === 'inStock' ? false : '' })
}

function normalizePrice(value) {
  const number = Number(value)
  return value === '' || value === null || !Number.isFinite(number) || number < 0 ? '' : String(number)
}

// At the far right the slider means "any price", which also keeps unpriced products listed.
function commitSlider(event) {
  const value = Number(event.target.value)
  update({ minPrice: '', maxPrice: value >= priceLimit.value ? '' : String(value) })
}

function commitPrice() {
  update({ minPrice: normalizePrice(minPriceDraft.value), maxPrice: normalizePrice(maxPriceDraft.value) })
}

async function openSheet() {
  isSheetOpen.value = true
  await nextTick()
  sheetCloseButton.value?.focus()
}

function closeSheet() {
  if (!isSheetOpen.value) {
    return
  }

  isSheetOpen.value = false
  filterButton.value?.focus()
}

function onKeydown(event) {
  if (event.key === 'Escape') {
    closeSheet()
  }
}

function onMediaChange() {
  isMobile.value = mediaQuery.matches

  if (!isMobile.value) {
    isSheetOpen.value = false
  }
}

watch(() => [props.filters.minPrice, props.filters.maxPrice], ([minPrice, maxPrice]) => {
  minPriceDraft.value = minPrice
  maxPriceDraft.value = maxPrice
})

watch(isSheetOpen, (open) => {
  document.body.style.overflow = open ? 'hidden' : ''

  if (open) {
    document.addEventListener('keydown', onKeydown)
  } else {
    document.removeEventListener('keydown', onKeydown)
  }
})

onMounted(() => {
  mediaQuery = window.matchMedia('(max-width: 1023px)')
  onMediaChange()
  mediaQuery.addEventListener('change', onMediaChange)
})

onBeforeUnmount(() => {
  mediaQuery?.removeEventListener('change', onMediaChange)
  document.removeEventListener('keydown', onKeydown)
  document.body.style.overflow = ''
})
</script>

<template>
  <section id="sfp-all-products" class="sfp-section sfp-all" :class="{ 'is-category': categoryView }" aria-labelledby="sfp-all-title">
    <div class="sfp-section-head">
      <h2 v-if="categoryView" id="sfp-all-title" class="sfp-category-count" aria-live="polite">
        <template v-if="!loading"><strong>{{ total }}</strong> {{ total === 1 ? 'product' : 'products' }}</template>
      </h2>
      <h2 v-else id="sfp-all-title">
        All Products
        <span class="sfp-count" aria-live="polite">{{ loading ? '' : countLabel }}</span>
      </h2>
      <div class="sfp-all-tools">
        <button
          ref="filterButton"
          class="sfp-btn is-outline sfp-filter-toggle"
          type="button"
          aria-haspopup="dialog"
          :aria-expanded="isSheetOpen"
          @click="openSheet"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M7 12h10M10 18h4" /></svg>
          Filters
          <span v-if="activeChips.length" class="sfp-badge">{{ activeChips.length }}</span>
        </button>
        <label class="sfp-select">
          <span :class="categoryView ? 'sfp-sort-label' : 'sfp-visually-hidden'">
            Sort<span v-if="!categoryView"> products</span>
          </span>
          <select :value="filters.sort" @change="update({ sort: $event.target.value })">
            <option v-for="option in SORT_OPTIONS" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
        </label>
      </div>
    </div>

    <div v-if="activeChips.length" class="sfp-chips" aria-label="Active filters">
      <button
        v-for="chip in activeChips"
        :key="chip.key"
        class="sfp-chip"
        type="button"
        :aria-label="`Remove filter ${chip.label}`"
        @click="removeChip(chip.key)"
      >
        {{ chip.label }}
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
      </button>
      <button class="sfp-link" type="button" @click="emit('clear')">Clear all</button>
    </div>

    <div class="sfp-all-body">
      <div v-if="isSheetOpen" class="sfp-sheet-backdrop" aria-hidden="true" @click="closeSheet" />
      <aside
        class="sfp-filters"
        :class="{ 'is-open': isSheetOpen }"
        :role="isMobile ? 'dialog' : undefined"
        :aria-modal="isMobile && isSheetOpen ? 'true' : undefined"
        :aria-hidden="isMobile && !isSheetOpen ? 'true' : undefined"
        :inert="(isMobile && !isSheetOpen) || undefined"
        aria-labelledby="sfp-filters-title"
      >
        <div class="sfp-filters-head">
          <h3 id="sfp-filters-title">Filters</h3>
          <button v-if="categoryView" class="sfp-link sfp-filters-reset" type="button" @click="emit('clear')">Reset</button>
          <button
            ref="sheetCloseButton"
            class="sfp-icon-btn sfp-sheet-close"
            type="button"
            aria-label="Close filters"
            @click="closeSheet"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
          </button>
        </div>

        <fieldset v-if="!categoryView && categories.length > 1" class="sfp-filter-group">
          <legend>Category</legend>
          <label class="sfp-radio">
            <input type="radio" name="sfp-category" :checked="!filters.category" @change="update({ category: '' })" />
            <span>All</span>
          </label>
          <label v-for="category in categories" :key="category.name" class="sfp-radio">
            <input
              type="radio"
              name="sfp-category"
              :checked="filters.category === category.name"
              @change="update({ category: category.name })"
            />
            <span>{{ category.name }}</span>
            <span class="sfp-muted">{{ category.count }}</span>
          </label>
        </fieldset>

        <fieldset v-if="categoryView" class="sfp-filter-group">
          <legend>Availability</legend>
          <label class="sfp-checkbox is-end">
            <span>In stock</span>
            <input type="checkbox" :checked="filters.inStock" @change="update({ inStock: $event.target.checked })" />
          </label>
        </fieldset>

        <fieldset v-if="hasPriceSlider" class="sfp-filter-group">
          <legend>Price</legend>
          <label class="sfp-price-slider">
            <span>Up to <strong>AED {{ sliderPrice }}</strong></span>
            <input
              type="range"
              min="0"
              :max="priceLimit"
              :value="sliderPrice"
              @input="maxPriceDraft = $event.target.value"
              @change="commitSlider"
            />
          </label>
        </fieldset>

        <fieldset v-if="!categoryView" class="sfp-filter-group">
          <legend>Price (AED)</legend>
          <div class="sfp-price-inputs">
            <label>
              <span>Min</span>
              <input
                v-model="minPriceDraft"
                type="number"
                inputmode="decimal"
                min="0"
                :placeholder="pricePlaceholder.min"
                @change="commitPrice"
              />
            </label>
            <span aria-hidden="true">–</span>
            <label>
              <span>Max</span>
              <input
                v-model="maxPriceDraft"
                type="number"
                inputmode="decimal"
                min="0"
                :placeholder="pricePlaceholder.max"
                @change="commitPrice"
              />
            </label>
          </div>
        </fieldset>

        <fieldset v-if="!categoryView" class="sfp-filter-group">
          <legend>Availability</legend>
          <label class="sfp-checkbox">
            <input type="checkbox" :checked="filters.inStock" @change="update({ inStock: $event.target.checked })" />
            <span>In stock only</span>
          </label>
        </fieldset>

        <div class="sfp-sheet-actions">
          <button class="sfp-btn is-outline" type="button" @click="emit('clear')">Clear all</button>
          <button class="sfp-btn is-dark" type="button" @click="closeSheet">
            Show {{ countLabel }}
          </button>
        </div>
      </aside>

      <div class="sfp-all-results">
        <ul v-if="loading" class="sfp-product-grid is-three" aria-hidden="true">
          <li v-for="index in 6" :key="index" class="sfp-skeleton-card">
            <span class="sfp-skeleton is-image" />
            <span class="sfp-skeleton is-line" />
            <span class="sfp-skeleton is-line is-short" />
          </li>
        </ul>

        <div v-else-if="error" class="sfp-state" role="alert">
          <h3>We couldn't load the products</h3>
          <p>Check your connection and try again.</p>
          <button class="sfp-btn is-dark" type="button" @click="emit('retry')">Try again</button>
        </div>

        <div v-else-if="!products.length" class="sfp-state">
          <h3>No products found</h3>
          <p>Try a different search or remove some filters.</p>
          <button v-if="hasActiveFilters" class="sfp-btn is-dark" type="button" @click="emit('clear')">
            Clear filters
          </button>
        </div>

        <template v-else>
          <ul class="sfp-product-grid is-three">
            <li v-for="product in products" :key="product.id">
              <SupplierProductCard :product="product" @select="emit('select', $event)" />
            </li>
          </ul>
          <div v-if="hasMore" class="sfp-load-more">
            <p class="sfp-muted">Showing {{ products.length }} of {{ total }}</p>
            <button
              class="sfp-btn is-outline"
              type="button"
              :disabled="loadingMore"
              :aria-busy="loadingMore"
              @click="emit('load-more')"
            >
              {{ loadingMore ? 'Loading…' : 'Load more' }}
            </button>
          </div>
        </template>
      </div>
    </div>
  </section>
</template>
