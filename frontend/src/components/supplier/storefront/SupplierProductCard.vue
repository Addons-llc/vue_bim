<script setup>
import { computed, ref, watch } from 'vue'
import {
  addProductToCart,
  cartQuantityById,
  updateCartProductQuantity,
} from '../../../data/cartStore'
import { isPriceMissing } from '../../../data/productPrice'
import { isProductWishlisted, toggleProductWishlist } from '../../../data/wishlistStore'

// Storefront card: the store name is the page itself, so it is not repeated on each card.
// Cart and wishlist go through the same stores as the site-wide ProductCard.
const props = defineProps({
  product: { type: Object, required: true },
  priority: { type: Boolean, default: false },
})
const emit = defineEmits(['select'])

const LOW_STOCK_THRESHOLD = 5
const priceFormatter = new Intl.NumberFormat('en-AE', { minimumFractionDigits: 0, maximumFractionDigits: 2 })

const cartQuantity = computed(() => cartQuantityById.value.get(props.product.id) || 0)
const isWishlisted = computed(() => isProductWishlisted(props.product.id))
const isRfqOnly = computed(() => props.product.customRfqOnly === true)
const hasNoPrice = computed(() => isPriceMissing(props.product))
const hasOptions = computed(() => props.product.hasVariants === true)
const isOutOfStock = computed(() => props.product.inStock === false)
const availableQuantity = computed(() => {
  const quantity = Number(props.product.customAvailableQty ?? props.product.stockQuantity ?? 0)
  return Number.isFinite(quantity) ? quantity : 0
})
const lowStockLabel = computed(() =>
  !isOutOfStock.value && !isRfqOnly.value && availableQuantity.value > 0 && availableQuantity.value <= LOW_STOCK_THRESHOLD
    ? `Only ${availableQuantity.value} left`
    : '',
)
const canIncreaseQuantity = computed(() =>
  !hasNoPrice.value
  && (isRfqOnly.value || availableQuantity.value <= 0 || cartQuantity.value < availableQuantity.value),
)
const price = computed(() => Number(props.product.price) || 0)
// An old price is shown only for a genuine discount.
const oldPrice = computed(() => {
  const value = Number(props.product.oldPrice)
  return Number.isFinite(value) && value > price.value ? value : 0
})
const defaultSize = computed(() => {
  const rawSize = props.product.selectedSize || props.product.size || props.product.customSize || ''

  if (Array.isArray(rawSize)) {
    return rawSize.map((size) => String(size).trim()).find(Boolean) || ''
  }

  return String(rawSize).split(/\r?\n|[|,;/]+/).map((size) => size.trim()).find(Boolean) || ''
})

// A photo that fails to load is swapped for a neutral tile, never a broken image.
const hasImage = ref(true)
watch(() => props.product.image, () => {
  hasImage.value = true
})

function formatPrice(value) {
  return priceFormatter.format(value)
}

function selectProduct() {
  emit('select', props.product)
}

function addToCart() {
  if (hasNoPrice.value || (isOutOfStock.value && !isRfqOnly.value)) {
    return
  }

  addProductToCart({ ...props.product, selectedSize: defaultSize.value })
}

function increase() {
  if (canIncreaseQuantity.value) {
    addToCart()
  }
}

function decrease() {
  updateCartProductQuantity(props.product.id, cartQuantity.value - 1)
}
</script>

<template>
  <article class="sfp-product" :class="{ 'is-out-of-stock': isOutOfStock }">
    <div class="sfp-product-media">
      <a
        class="sfp-product-image"
        href="#"
        tabindex="-1"
        aria-hidden="true"
        @click.prevent="selectProduct"
      >
        <img
          v-if="hasImage"
          :src="product.image"
          alt=""
          width="400"
          height="500"
          :loading="priority ? 'eager' : 'lazy'"
          decoding="async"
          @error="hasImage = false"
        />
        <span v-else class="sfp-product-noimage">{{ product.category || product.name }}</span>
      </a>
      <button
        class="sfp-product-wishlist"
        :class="{ 'is-active': isWishlisted }"
        type="button"
        :aria-label="isWishlisted ? `Remove ${product.name} from wishlist` : `Add ${product.name} to wishlist`"
        :aria-pressed="isWishlisted"
        @click="toggleProductWishlist(product)"
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 1 0-7.8 7.8l1 1L12 21l7.8-7.6 1-1a5.5 5.5 0 0 0 0-7.8Z" />
        </svg>
      </button>
      <span v-if="isOutOfStock" class="sfp-product-flag">Out of stock</span>
    </div>

    <div class="sfp-product-body">
      <h3 class="sfp-product-name">
        <a href="#" @click.prevent="selectProduct">{{ product.name }}</a>
      </h3>
      <p v-if="isRfqOnly && price <= 0" class="sfp-product-price is-quote">Price on request</p>
      <p v-else-if="hasNoPrice" class="sfp-product-price is-unavailable">Price unavailable</p>
      <p v-else class="sfp-product-price">
        <span>AED {{ formatPrice(price) }}</span>
        <s v-if="oldPrice" :aria-label="`Was AED ${formatPrice(oldPrice)}`">AED {{ formatPrice(oldPrice) }}</s>
      </p>
      <p v-if="lowStockLabel" class="sfp-product-low">{{ lowStockLabel }}</p>

      <div class="sfp-product-action">
        <div
          v-if="cartQuantity && !hasOptions"
          class="sfp-stepper"
          role="group"
          :aria-label="`${product.name} quantity in cart`"
        >
          <button
            type="button"
            :aria-label="cartQuantity === 1 ? `Remove ${product.name} from cart` : `Decrease ${product.name} quantity`"
            @click="decrease"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 12h12" /></svg>
          </button>
          <span aria-live="polite">{{ cartQuantity }}</span>
          <button
            type="button"
            :aria-label="`Increase ${product.name} quantity`"
            :disabled="!canIncreaseQuantity"
            @click="increase"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 6v12M6 12h12" /></svg>
          </button>
        </div>
        <button v-else-if="hasOptions" class="sfp-btn is-outline is-block" type="button" @click="selectProduct">
          Choose options
        </button>
        <button v-else-if="isRfqOnly" class="sfp-btn is-outline is-block" type="button" @click="addToCart">
          Request quotation
        </button>
        <button v-else-if="hasNoPrice" class="sfp-btn is-outline is-block" type="button" @click="selectProduct">
          View details
        </button>
        <button
          v-else
          class="sfp-btn is-dark is-block"
          type="button"
          :disabled="isOutOfStock"
          :aria-label="isOutOfStock ? `${product.name} is out of stock` : `Add ${product.name} to cart`"
          @click="addToCart"
        >
          {{ isOutOfStock ? 'Out of stock' : 'Add to cart' }}
        </button>
      </div>
    </div>
  </article>
</template>
