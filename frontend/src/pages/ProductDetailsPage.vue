<script setup>
import { trackViewItem } from '../analytics'
import { isProductKey, productRoute } from '../utils/productRoute'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { pageTitle, usePageMeta } from '../composables/usePageMeta'
import {
  addProductToCart,
  cartProducts,
  updateCartProductQuantity,
} from '../data/cartStore'
import {
  getCustomerToSupplierDistanceKm,
  getEstimatedDeliveryTimeLabel,
  LOCATION_UPDATED_EVENT,
} from '../api/deliveryEta'
import { isPriceMissing } from '../data/productPrice'
import { getSelectedProduct, saveSelectedProduct } from '../data/productSelectionStore'
import { saveSelectedSupplier } from '../data/supplierSelectionStore'
import { getProductById, getProductVariants, getProducts } from '../api/productApi'
import { getBrand } from '../api/brandApi'
import ProductCard from '../components/product/ProductCard.vue'
import { isProductWishlisted, toggleProductWishlist } from '../data/wishlistStore'

const route = useRoute()
const router = useRouter()
const product = ref(null)
const productVariants = ref([])
const isLoading = ref(false)
const isLoadingVariants = ref(false)
const loadError = ref('')
const hasProductDetailLoaded = ref(false)
const activeImageIndex = ref(0)
const isProductDescriptionExpanded = ref(false)
const selectedProductSize = ref('')
const selectedVariantAttributes = ref({})
const selectedSupplierName = ref('')
const hasManuallySelectedSupplier = ref(false)
const supplierDistanceKm = ref(null)
const supplierOptionDistances = ref({})
const selectedSupplierDeliveryTimeLabel = ref('')
const isCheckingDeliverability = ref(false)
const relatedProducts = ref([])
const isLoadingRelatedProducts = ref(false)

const MAX_DELIVERABLE_DISTANCE_KM = 20

// URL key: the product's slug, or its item code for older links.
const productId = computed(() => String(route.params.productId || ''))
const isRfqOnly = computed(() => product.value?.customRfqOnly === true)
const productQuantity = computed(() => {
  if (!product.value) {
    return 0
  }

  return cartProducts.value.find((item) => item.id === product.value.id)?.quantity || 0
})
const baseSupplierName = computed(() =>
  product.value?.supplierName || product.value?.supplier || '',
)
const baseSupplierIdentifier = computed(() =>
  product.value?.supplier || product.value?.supplierDetails?.name || baseSupplierName.value,
)
const supplierOptions = computed(() => {
  const options = []
  const seenSuppliers = new Set()

  const pushSupplierOption = (option = {}) => {
    const name = String(option.name || option.supplier || '').trim()
    const displayName = String(
      option.displayName || option.supplierName || option.display_name || option.supplier_name || name,
    ).trim()
    const optionKey = name || displayName

    if (!optionKey || seenSuppliers.has(optionKey)) {
      return
    }

    seenSuppliers.add(optionKey)
    options.push({
      ...option,
      name: name || displayName,
      supplier: name || displayName,
      displayName: displayName || name,
      supplierName: displayName || name,
    })
  }

  ;(product.value?.supplierOptions || []).forEach(pushSupplierOption)
  pushSupplierOption({
    ...(product.value?.supplierDetails || {}),
    name: baseSupplierIdentifier.value,
    supplier: baseSupplierIdentifier.value,
    displayName: baseSupplierName.value,
    supplierName: baseSupplierName.value,
  })

  return options.sort((leftOption, rightOption) => {
    const leftDistance = supplierOptionDistances.value[leftOption.name]
    const rightDistance = supplierOptionDistances.value[rightOption.name]
    const hasLeftDistance = Number.isFinite(leftDistance)
    const hasRightDistance = Number.isFinite(rightDistance)

    if (hasLeftDistance && hasRightDistance) {
      return leftDistance - rightDistance
    }

    if (hasLeftDistance) {
      return -1
    }

    if (hasRightDistance) {
      return 1
    }

    return 0
  })
})
const selectedSupplierOption = computed(() => {
  const selectedName = selectedSupplierName.value || baseSupplierIdentifier.value

  return supplierOptions.value.find((option) => (
    option.name === selectedName
    || option.supplier === selectedName
    || option.displayName === selectedName
    || option.supplierName === selectedName
  )) || supplierOptions.value[0] || null
})
const supplierName = computed(() =>
  selectedSupplierOption.value?.displayName || baseSupplierName.value,
)
const supplierIdentifier = computed(() =>
  selectedSupplierOption.value?.name || baseSupplierIdentifier.value,
)
// Items with no supplier configured hide the seller card instead of a placeholder name.
const hasSupplier = computed(() => Boolean(supplierName.value && supplierIdentifier.value))
const activeSupplierDetails = computed(() =>
  selectedSupplierOption.value
    ? {
      ...(product.value?.supplierDetails || {}),
      ...selectedSupplierOption.value,
      name: selectedSupplierOption.value.name,
      displayName: selectedSupplierOption.value.displayName,
    }
    : product.value?.supplierDetails || {},
)
const supplierImage = computed(() =>
  activeSupplierDetails.value?.image || '',
)
const supplierInitials = computed(() =>
  supplierName.value
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part.charAt(0).toUpperCase())
    .join('') || supplierName.value.slice(0, 2).toUpperCase(),
)
const sourceListing = computed(() => product.value?.sourceListing || null)
const brandName = computed(() =>
  product.value?.brand
  || (sourceListing.value?.type === 'brand' ? sourceListing.value.name : '')
  || '',
)
const productDescription = computed(() => product.value?.description || '')
const isProductDescriptionLong = computed(() => productDescription.value.length > 120)
// "About the brand": loaded separately because the product payload only carries the brand name.
const brandInfo = ref(null)
const isBrandDescriptionExpanded = ref(false)
const brandDescription = computed(() => brandInfo.value?.description || '')
const isBrandDescriptionLong = computed(() => brandDescription.value.length > 120)
let brandInfoRequestId = 0
const hasProductVariants = computed(() => productVariants.value.length > 0)
const showVariantDropdowns = computed(() =>
  hasProductVariants.value && product.value?.variantBasedOn === 'Item Attribute',
)
const isOutOfDeliveryRange = computed(() =>
  Number.isFinite(supplierDistanceKm.value) && supplierDistanceKm.value > MAX_DELIVERABLE_DISTANCE_KM,
)
const isSelectedSupplierOutOfStock = computed(() =>
  selectedSupplierProduct.value?.inStock === false,
)
const isSelectedProductUnavailable = computed(() =>
  isOutOfDeliveryRange.value || isSelectedSupplierOutOfStock.value,
)
const hasNoPrice = computed(() => isPriceMissing(product.value))
const canOrderSelectedProduct = computed(() => !isSelectedProductUnavailable.value && !hasNoPrice.value)
const deliveryStatusMessage = computed(() => {
  if (isCheckingDeliverability.value) {
    return 'Checking delivery availability...'
  }

  if (isSelectedSupplierOutOfStock.value) {
    return 'Out of stock for selected supplier.'
  }

  if (isOutOfDeliveryRange.value) {
    return 'Not deliverable to this location.'
  }

  if (Number.isFinite(supplierDistanceKm.value) && supplierDistanceKm.value > 0) {
    return `Deliverable within ${supplierDistanceKm.value.toFixed(1).replace(/\.0$/, '')} km.`
  }

  return ''
})
const productDetailActionLabel = computed(() => {
  if (isSelectedSupplierOutOfStock.value) {
    return 'Out of stock'
  }

  if (isOutOfDeliveryRange.value) {
    return 'Not deliverable'
  }

  if (hasNoPrice.value) {
    return 'Price unavailable'
  }

  return isRfqOnly.value ? 'Request Quotation' : 'Add to cart'
})
const productSupplierWebsite = computed(() =>
  String(activeSupplierDetails.value?.website || '').trim(),
)
const productDeliveryTimeLabel = computed(() => {
  const deliveryTime = String(selectedSupplierDeliveryTimeLabel.value || product.value?.deliveryTime || '').trim()

  return deliveryTime || 'Set delivery location to view'
})
const productSizeOptions = computed(() => {
  const rawSize = product.value?.customSize || product.value?.custom_size || ''

  if (Array.isArray(rawSize)) {
    return rawSize.map((size) => String(size).trim()).filter(Boolean)
  }

  const sizeText = String(rawSize || '').trim()

  if (!sizeText) {
    return []
  }

  const splitSizes = sizeText
    .split(/\r?\n|[|,;/]+/)
    .map((size) => size.trim())
    .filter(Boolean)

  return splitSizes.length > 1 ? splitSizes : [sizeText]
})
const selectedProductSizeLabel = computed(() =>
  selectedProductSize.value || productSizeOptions.value[0] || '',
)
const selectedSupplierProduct = computed(() =>
  product.value
    ? {
      ...product.value,
      supplier: supplierIdentifier.value,
      supplierName: supplierName.value,
      supplierDetails: activeSupplierDetails.value,
      supplierAddress: activeSupplierDetails.value?.customGoogleAddress || '',
      supplierLatitude: activeSupplierDetails.value?.customLatitude || '',
      supplierLongitude: activeSupplierDetails.value?.customLongitude || '',
      supplierDeliveryRadius: activeSupplierDetails.value?.customDeliveryRadius || '',
      customOutOfStock: selectedSupplierOption.value?.customOutOfStock === true,
      inStock: selectedSupplierOption.value
        ? selectedSupplierOption.value.customOutOfStock !== true
        : product.value.inStock,
    }
    : null,
)
const variantAttributeGroups = computed(() => {
  const groups = []
  const seenAttributes = new Set()
  const variantRecords = productVariants.value.length
    ? productVariants.value
    : (product.value ? [product.value] : [])

  variantRecords.forEach((variant) => {
    ;(variant.variantAttributes || []).forEach((attributeRow) => {
      const attributeName = String(attributeRow.attribute || '').trim()
      const attributeValue = String(attributeRow.value || '').trim()

      if (!attributeName || !attributeValue) {
        return
      }

      let group = groups.find((entry) => entry.name === attributeName)
      if (!group) {
        group = { name: attributeName, options: [] }
        groups.push(group)
      }

      if (!group.options.includes(attributeValue)) {
        group.options.push(attributeValue)
      }

      seenAttributes.add(attributeName)
    })
  })

  return groups.filter((group) => seenAttributes.has(group.name))
})

function mergeProductDetails(cachedProduct, loadedProduct) {
  if (!cachedProduct) {
    return loadedProduct
  }

  return {
    ...loadedProduct,
    image: loadedProduct.image || cachedProduct.image,
    bannerImage: loadedProduct.bannerImage || cachedProduct.bannerImage,
    attachmentImages: loadedProduct.attachmentImages?.length
      ? loadedProduct.attachmentImages
      : (cachedProduct.attachmentImages || []),
    images: loadedProduct.images?.length ? loadedProduct.images : cachedProduct.images,
    price: loadedProduct.price || cachedProduct.price,
    oldPrice: loadedProduct.oldPrice || cachedProduct.oldPrice,
    supplierName: loadedProduct.supplierName || cachedProduct.supplierName,
    supplier: loadedProduct.supplier || cachedProduct.supplier,
    brand: loadedProduct.brand || cachedProduct.brand,
    supplierDetails: loadedProduct.supplierDetails || cachedProduct.supplierDetails,
    supplierOptions: loadedProduct.supplierOptions?.length
      ? loadedProduct.supplierOptions
      : (cachedProduct.supplierOptions || []),
    sourceListing: cachedProduct.sourceListing || loadedProduct.sourceListing,
    deliveryTime: loadedProduct.deliveryTime || cachedProduct.deliveryTime,
    reviewCount: loadedProduct.reviewCount || cachedProduct.reviewCount,
    stockQuantity: loadedProduct.stockQuantity || cachedProduct.stockQuantity,
    customOutOfStock: loadedProduct.customOutOfStock ?? cachedProduct.customOutOfStock,
    inStock: loadedProduct.inStock ?? cachedProduct.inStock,
    customDeliverySlots: loadedProduct.customDeliverySlots ?? cachedProduct.customDeliverySlots,
    customSize: loadedProduct.customSize || cachedProduct.customSize || loadedProduct.custom_size || cachedProduct.custom_size,
    hasVariants: loadedProduct.hasVariants ?? cachedProduct.hasVariants,
    variantBasedOn: loadedProduct.variantBasedOn || cachedProduct.variantBasedOn || '',
    variantOf: loadedProduct.variantOf || cachedProduct.variantOf || '',
    variantLabel: loadedProduct.variantLabel || cachedProduct.variantLabel || '',
    variantAttributes: loadedProduct.variantAttributes?.length
      ? loadedProduct.variantAttributes
      : (cachedProduct.variantAttributes || []),
  }
}

const productImages = computed(() => {
  if (!product.value) {
    return []
  }

  const images = product.value.attachmentImages?.length
    ? product.value.attachmentImages
    : []

  return images.filter(Boolean)
})
const activeProductImage = computed(() =>
  productImages.value[activeImageIndex.value]
    || '',
)

// Main image: shimmer until it loads, a placeholder if it fails, and a full-size zoom viewer.
const isMainImageLoaded = ref(false)
const hasMainImageError = ref(false)
const isZoomOpen = ref(false)

watch(activeProductImage, () => {
  isMainImageLoaded.value = false
  hasMainImageError.value = false
})

function openImageZoom() {
  if (activeProductImage.value && !hasMainImageError.value) {
    isZoomOpen.value = true
  }
}

function closeImageZoom() {
  isZoomOpen.value = false
}

function handleZoomKeydown(event) {
  if (!isZoomOpen.value) {
    return
  }

  if (event.key === 'Escape') {
    closeImageZoom()
  } else if (event.key === 'ArrowLeft') {
    moveProductDetailImage(-1)
  } else if (event.key === 'ArrowRight') {
    moveProductDetailImage(1)
  }
}

const isWishlisted = computed(() => Boolean(product.value && isProductWishlisted(product.value.id)))

function toggleWishlist() {
  if (product.value) {
    toggleProductWishlist(selectedSupplierProduct.value || product.value)
  }
}

const productRating = computed(() => Number(product.value?.rating) || 0)
const productReviewCount = computed(() => Number(product.value?.reviewCount) || 0)
const hasProductRating = computed(() => productRating.value > 0 || productReviewCount.value > 0)
const productReviewLabel = computed(() =>
  productReviewCount.value === 1 ? '1 review' : `${productReviewCount.value} reviews`,
)
const productStockLabel = computed(() =>
  isSelectedSupplierOutOfStock.value || product.value?.inStock === false ? 'Out of stock' : 'In stock',
)
const supplierAddress = computed(() =>
  String(activeSupplierDetails.value?.customGoogleAddress || '').trim(),
)
const supplierDistanceLabel = computed(() =>
  Number.isFinite(supplierDistanceKm.value) && supplierDistanceKm.value > 0
    ? `${supplierDistanceKm.value.toFixed(1).replace(/\.0$/, '')} km away`
    : '',
)

// A dropdown only when there is a real choice; a single supplier is shown as plain text.
const supplierDetail = computed(() => (
  supplierOptions.value.length > 1
    ? { label: 'Choose Supplier', type: 'supplier', value: supplierIdentifier.value }
    : { label: 'Supplier', value: supplierName.value }
))

const productDetails = computed(() => {
  if (!product.value) {
    return []
  }

  if (product.value.details?.length) {
    const details = product.value.details.filter((detail) => (
      detail.label !== 'Supplier'
      && detail.label !== 'Supplier website'
      && detail.label !== 'Delivery time'
    ))

    if (selectedProductSizeLabel.value && !details.some((detail) => detail.label === 'Size')) {
      details.push({ label: 'Size', value: selectedProductSizeLabel.value })
    }

    if (productSupplierWebsite.value && !details.some((detail) => detail.label === 'Supplier website')) {
      details.push({ label: 'Supplier website', value: productSupplierWebsite.value })
    }

    if (supplierDetail.value.value) {
      details.push(supplierDetail.value)
    }
    details.push({ label: 'Delivery time', value: productDeliveryTimeLabel.value })

    return details
  }

  return [
    sourceListing.value?.name
      ? { label: sourceListing.value.label || 'Selected from', value: sourceListing.value.name }
      : null,
    { label: 'Supplier website', value: productSupplierWebsite.value },
    sourceListing.value?.storeCode
      ? { label: 'Store code', value: sourceListing.value.storeCode }
      : null,
    selectedProductSizeLabel.value
      ? { label: 'Size', value: selectedProductSizeLabel.value }
      : null,
    supplierDetail.value,
    { label: 'Delivery time', value: productDeliveryTimeLabel.value },
    { label: 'Category', value: product.value.category },
  ].filter((detail) => detail?.value)
})
const relatedProductSuggestions = computed(() =>
  relatedProducts.value.filter((relatedProduct) => relatedProduct.id !== product.value?.id).slice(0, 8),
)
// Rows of the "Specifications" tab: everything except what the info rows and tabs already show.
const SPECIFICATION_EXCLUDED_LABELS = new Set(['Supplier', 'Choose Supplier', 'Delivery time', 'Category', 'Supplier website'])
const specificationRows = computed(() =>
  productDetails.value.filter((detail) => !SPECIFICATION_EXCLUDED_LABELS.has(detail.label) && detail.type !== 'supplier'),
)
const detailTabs = computed(() => [
  { id: 'overview', label: 'Overview', show: Boolean(productDescription.value || brandDescription.value) },
  { id: 'specs', label: 'Specifications', show: specificationRows.value.length > 0 },
  { id: 'delivery', label: 'Delivery Information', show: true },
  { id: 'supplier', label: 'Supplier Details', show: hasSupplier.value },
].filter((tab) => tab.show))
const activeDetailTab = ref('overview')

watch(detailTabs, (tabs) => {
  if (!tabs.some((tab) => tab.id === activeDetailTab.value)) {
    activeDetailTab.value = tabs[0]?.id || ''
  }
}, { immediate: true })

function focusDetailTab(event, direction) {
  const tabs = detailTabs.value
  const index = tabs.findIndex((tab) => tab.id === activeDetailTab.value)
  const nextTab = tabs[(index + direction + tabs.length) % tabs.length]

  activeDetailTab.value = nextTab.id
  event.currentTarget.parentElement
    ?.querySelector(`[data-tab="${nextTab.id}"]`)
    ?.focus()
}

let supplierOptionDistanceRequestId = 0
let selectedSupplierDeliveryTimeRequestId = 0

function getSupplierOptionProduct(supplierOption) {
  if (!product.value || !supplierOption) {
    return null
  }

  return {
    ...product.value,
    supplier: supplierOption.name,
    supplierName: supplierOption.displayName,
    supplierDetails: {
      ...(product.value.supplierDetails || {}),
      ...supplierOption,
      name: supplierOption.name,
      displayName: supplierOption.displayName,
    },
    supplierAddress: supplierOption.customGoogleAddress || '',
    supplierLatitude: supplierOption.customLatitude || '',
    supplierLongitude: supplierOption.customLongitude || '',
    supplierDeliveryRadius: supplierOption.customDeliveryRadius || '',
  }
}

async function refreshSupplierOptionDistances() {
  const requestId = ++supplierOptionDistanceRequestId
  const options = supplierOptions.value

  if (!product.value || !options.length) {
    supplierOptionDistances.value = {}
    return
  }

  const distanceEntries = await Promise.all(
    options.map(async (supplierOption) => {
      const distance = await getCustomerToSupplierDistanceKm(getSupplierOptionProduct(supplierOption))
        .catch(() => null)

      return [supplierOption.name, distance]
    }),
  )

  if (requestId !== supplierOptionDistanceRequestId) {
    return
  }

  supplierOptionDistances.value = Object.fromEntries(distanceEntries)

  if (!hasManuallySelectedSupplier.value) {
    const nearestSupplier = supplierOptions.value.find((supplierOption) =>
      Number.isFinite(supplierOptionDistances.value[supplierOption.name]),
    )

    if (nearestSupplier?.name && nearestSupplier.name !== selectedSupplierName.value) {
      selectedSupplierName.value = nearestSupplier.name
    }
  }
}

async function refreshSelectedSupplierDeliveryTime() {
  const requestId = ++selectedSupplierDeliveryTimeRequestId
  const selectedProduct = selectedSupplierProduct.value || product.value

  if (!selectedProduct) {
    selectedSupplierDeliveryTimeLabel.value = ''
    return
  }

  const deliveryTimeLabel = await getEstimatedDeliveryTimeLabel(selectedProduct).catch(() => '')

  if (requestId !== selectedSupplierDeliveryTimeRequestId) {
    return
  }

  selectedSupplierDeliveryTimeLabel.value = deliveryTimeLabel
}

function getVariantAttributeMap(variant) {
  return Object.fromEntries(
    (variant?.variantAttributes || [])
      .map((attributeRow) => [
        String(attributeRow.attribute || '').trim(),
        String(attributeRow.value || '').trim(),
      ])
      .filter(([attributeName, attributeValue]) => attributeName && attributeValue),
  )
}

function syncSelectedVariantAttributes(variant) {
  selectedVariantAttributes.value = getVariantAttributeMap(variant)
}

function findVariantBySelections(nextSelections) {
  if (!productVariants.value.length) {
    return null
  }

  const exactMatch = productVariants.value.find((variant) => {
    const attributeMap = getVariantAttributeMap(variant)

    return variantAttributeGroups.value.every((group) => (
      attributeMap[group.name] === nextSelections[group.name]
    ))
  })

  if (exactMatch) {
    return exactMatch
  }

  return productVariants.value.find((variant) => {
    const attributeMap = getVariantAttributeMap(variant)

    return Object.entries(nextSelections).every(([attributeName, attributeValue]) => (
      !attributeValue || attributeMap[attributeName] === attributeValue
    ))
  }) || null
}

function getVariantOptionsForAttribute(attributeName) {
  const otherSelections = Object.fromEntries(
    Object.entries(selectedVariantAttributes.value).filter(([name]) => name !== attributeName),
  )

  const matchingVariants = productVariants.value.filter((variant) => {
    const attributeMap = getVariantAttributeMap(variant)

    return Object.entries(otherSelections).every(([name, value]) => (
      !value || attributeMap[name] === value
    ))
  })

  const fallbackVariants = matchingVariants.length ? matchingVariants : productVariants.value
  const options = []

  fallbackVariants.forEach((variant) => {
    const attributeValue = getVariantAttributeMap(variant)[attributeName]

    if (attributeValue && !options.includes(attributeValue)) {
      options.push(attributeValue)
    }
  })

  return options
}

async function loadVariantsForProduct(loadedProduct) {
  const templateItemName = loadedProduct?.variantOf || (loadedProduct?.hasVariants ? loadedProduct.id : '')

  if (!templateItemName) {
    productVariants.value = []
    return false
  }

  isLoadingVariants.value = true

  try {
    const variants = await getProductVariants(templateItemName)
    productVariants.value = variants

    if (loadedProduct?.hasVariants && !loadedProduct?.variantOf && variants.length) {
      const defaultVariant = variants.find((variant) => variant.inStock) || variants[0]

      if (defaultVariant?.id && !isProductKey(defaultVariant, productId.value)) {
        saveSelectedProduct(defaultVariant)
        await router.replace(productRoute(defaultVariant))
        return true
      }
    }

    return false
  } catch {
    productVariants.value = []
    return false
  } finally {
    isLoadingVariants.value = false
  }
}

async function loadRelatedProducts(loadedProduct) {
  if (!loadedProduct?.category) {
    relatedProducts.value = []
    return
  }

  isLoadingRelatedProducts.value = true

  try {
    const products = await getProducts({
      limit_page_length: 24,
      item_group: loadedProduct.category,
    })
    const currentSupplier = loadedProduct.supplierName || loadedProduct.supplier || ''
    const currentBrand = loadedProduct.brand || ''

    relatedProducts.value = products
      .filter((candidateProduct) => candidateProduct.id !== loadedProduct.id)
      .sort((leftProduct, rightProduct) => {
        const leftScore = Number(leftProduct.customPopularItems === true)
          + Number((leftProduct.brand || '') === currentBrand)
          + Number((leftProduct.supplierName || leftProduct.supplier || '') === currentSupplier)
        const rightScore = Number(rightProduct.customPopularItems === true)
          + Number((rightProduct.brand || '') === currentBrand)
          + Number((rightProduct.supplierName || rightProduct.supplier || '') === currentSupplier)

        return rightScore - leftScore
      })
  } catch {
    relatedProducts.value = []
  } finally {
    isLoadingRelatedProducts.value = false
  }
}

async function loadProduct() {
  if (!productId.value) {
    loadError.value = 'Product not found.'
    return
  }

  hasProductDetailLoaded.value = false
  const cachedProduct = getSelectedProduct(productId.value)
  product.value = cachedProduct
  selectedSupplierName.value = cachedProduct?.supplier || cachedProduct?.supplierDetails?.name || ''
  hasManuallySelectedSupplier.value = false
  supplierOptionDistances.value = {}
  selectedSupplierDeliveryTimeLabel.value = ''
  productVariants.value = []
  isLoading.value = !cachedProduct
  loadError.value = ''

  try {
    const loadedProduct = await getProductById(productId.value)
    if (!loadedProduct) {
      product.value = null
      loadError.value = 'Product not found.'
      return
    }

    product.value = mergeProductDetails(cachedProduct, loadedProduct)

    // Opened by item code (an old link): move to the readable slug URL. The page reloads
    // for the new URL and picks the product up from the selection cache.
    if (loadedProduct.slug && productId.value !== loadedProduct.slug) {
      saveSelectedProduct(product.value)
      await router.replace(productRoute(loadedProduct))
      return
    }

    selectedSupplierName.value = product.value?.supplier || product.value?.supplierDetails?.name || ''
    const redirectedToVariant = await loadVariantsForProduct(product.value)
    if (redirectedToVariant) {
      return
    }

    await loadRelatedProducts(product.value)
    syncSelectedVariantAttributes(product.value)
    await refreshSupplierOptionDistances()
    await refreshSelectedSupplierDeliveryTime()
    saveSelectedProduct(selectedSupplierProduct.value || product.value)
    activeImageIndex.value = 0
    activeDetailTab.value = detailTabs.value[0]?.id || ''
    isZoomOpen.value = false
    isProductDescriptionExpanded.value = false
    hasProductDetailLoaded.value = true
    trackViewItem(selectedSupplierProduct.value || product.value)
  } catch (error) {
    if (!cachedProduct) {
      product.value = null
      productVariants.value = []
      relatedProducts.value = []
      loadError.value = error.message || 'Unable to load product details.'
    }
  } finally {
    isLoading.value = false
  }
}

async function refreshSupplierDistance() {
  if (!product.value) {
    supplierDistanceKm.value = null
    isCheckingDeliverability.value = false
    return
  }

  isCheckingDeliverability.value = true

  try {
    supplierDistanceKm.value = await getCustomerToSupplierDistanceKm(selectedSupplierProduct.value || product.value)
  } catch {
    supplierDistanceKm.value = null
  } finally {
    isCheckingDeliverability.value = false
  }
}

function selectProductDetailImage(index) {
  activeImageIndex.value = index
}

function moveProductDetailImage(direction) {
  const imageCount = productImages.value.length

  if (!imageCount) {
    return
  }

  activeImageIndex.value = (activeImageIndex.value + direction + imageCount) % imageCount
}

function openProductDetails(relatedProduct) {
  if (!relatedProduct?.id) {
    return
  }

  const relatedSupplierName = relatedProduct.supplierName || relatedProduct.supplier || 'Supplier not set'

  saveSelectedProduct(relatedProduct)
  saveSelectedSupplier({
    name: relatedSupplierName,
    details: relatedProduct.supplierDetails,
    product: relatedProduct,
    products: relatedProducts.value.filter((item) =>
      (item.supplierName || item.supplier || 'Supplier not set') === relatedSupplierName,
    ),
  })

  router.push(productRoute(relatedProduct))
}

function addSelectedProductToCart() {
  if (product.value && canOrderSelectedProduct.value) {
    addProductToCart({
      ...(selectedSupplierProduct.value || product.value),
      selectedSize: selectedProductSizeLabel.value,
    })
  }
}

function decreaseSelectedProductQuantity() {
  if (product.value) {
    updateCartProductQuantity(product.value.id, productQuantity.value - 1)
  }
}

function selectProductSize(size) {
  selectedProductSize.value = size
}

async function selectProductSupplier(supplierName) {
  hasManuallySelectedSupplier.value = true
  selectedSupplierName.value = supplierName
  await Promise.all([
    refreshSupplierDistance(),
    refreshSelectedSupplierDeliveryTime(),
  ])
}

async function refreshProductLocationContext() {
  hasManuallySelectedSupplier.value = false
  await refreshSupplierOptionDistances()
  await Promise.all([
    refreshSupplierDistance(),
    refreshSelectedSupplierDeliveryTime(),
  ])
}

async function updateVariantSelection(attributeName, attributeValue) {
  const nextSelections = {
    ...selectedVariantAttributes.value,
    [attributeName]: attributeValue,
  }

  const matchedVariant = findVariantBySelections(nextSelections)
  if (!matchedVariant) {
    selectedVariantAttributes.value = nextSelections
    return
  }

  syncSelectedVariantAttributes(matchedVariant)
  saveSelectedProduct(matchedVariant)
  await router.push(productRoute(matchedVariant))
}

function toggleProductDescription() {
  isProductDescriptionExpanded.value = !isProductDescriptionExpanded.value
}

function rememberSupplierSelection() {
  saveSelectedSupplier({
    name: supplierIdentifier.value,
    details: activeSupplierDetails.value,
    product: selectedSupplierProduct.value || product.value,
  })
}

async function requestQuotationForProduct() {
  if (!product.value) {
    return
  }

  addSelectedProductToCart()
}

watch(productId, loadProduct, { immediate: true })

watch(brandName, async (name) => {
  const requestId = ++brandInfoRequestId
  brandInfo.value = null
  isBrandDescriptionExpanded.value = false

  if (!name) {
    return
  }

  try {
    const brand = await getBrand(name)
    if (requestId === brandInfoRequestId) {
      brandInfo.value = brand
    }
  } catch {
    // Brand details are optional on this page; the product still renders without them.
  }
}, { immediate: true })

watch(
  () => product.value?.id || '',
  () => {
    refreshProductLocationContext()
  },
  { immediate: true },
)

watch(productSizeOptions, (sizes) => {
  if (!sizes.length) {
    selectedProductSize.value = ''
    return
  }

  if (!sizes.includes(selectedProductSize.value)) {
    selectedProductSize.value = sizes[0]
  }
}, { immediate: true })

onMounted(() => {
  window.addEventListener(LOCATION_UPDATED_EVENT, refreshProductLocationContext)
  window.addEventListener('keydown', handleZoomKeydown)
})

onUnmounted(() => {
  window.removeEventListener(LOCATION_UPDATED_EVENT, refreshProductLocationContext)
  window.removeEventListener('keydown', handleZoomKeydown)
})

// Search/link-preview tags; product names repeat the server format in buy_in_minutes/seo.py.
usePageMeta(() =>
  product.value
    ? {
        title: pageTitle(product.value.name),
        description:
          productDescription.value
          || `Buy ${product.value.name} online at Buy In Minutes. Fast delivery from local stores.`,
        image: activeProductImage.value,
        path: route.path,
      }
    : null,
)
</script>


<template>
  <p v-if="isLoading && !product" class="dashboard-message">Loading product details...</p>
  <p v-else-if="loadError" class="dashboard-message">{{ loadError }}</p>

  <div v-else-if="product" class="pdp-page">
    <nav class="pdp-breadcrumbs" aria-label="Breadcrumb">
      <ol>
        <li>
          <RouterLink :to="{ name: 'home' }">Home</RouterLink>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
        </li>
        <li v-if="product.category">
          <RouterLink :to="{ name: 'category-details', params: { categoryName: product.category } }">
            {{ product.category }}
          </RouterLink>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
        </li>
        <li aria-current="page">{{ product.name }}</li>
      </ol>
    </nav>

    <!-- Image 58% / information and purchase 42% -->
    <section class="pdp-overview" :aria-labelledby="`product-detail-title-${product.id}`">
      <div class="pdp-gallery">
        <div
          class="pdp-image-frame"
          :class="{ 'is-loading': activeProductImage && !isMainImageLoaded && !hasMainImageError }"
        >
          <img
            v-if="activeProductImage && !hasMainImageError"
            class="pdp-main-image"
            :src="activeProductImage"
            :alt="product.name"
            fetchpriority="high"
            decoding="async"
            @load="isMainImageLoaded = true"
            @error="hasMainImageError = true"
            @click="openImageZoom"
          />
          <div v-else class="pdp-image-empty" role="img" :aria-label="`No image for ${product.name}`">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <rect x="3" y="4" width="18" height="16" rx="2" />
              <circle cx="9" cy="10" r="2" />
              <path d="m21 16-5-5-9 9" />
            </svg>
            <span>Image not available</span>
          </div>

          <button
            class="pdp-icon-button pdp-wishlist"
            :class="{ 'is-active': isWishlisted }"
            type="button"
            :aria-pressed="isWishlisted"
            :aria-label="isWishlisted ? `Remove ${product.name} from wishlist` : `Save ${product.name} to wishlist`"
            @click="toggleWishlist"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z" />
            </svg>
          </button>

          <template v-if="productImages.length > 1">
            <button
              class="pdp-icon-button pdp-gallery-prev"
              type="button"
              :aria-label="`Show previous ${product.name} image`"
              @click="moveProductDetailImage(-1)"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 6-6 6 6 6" /></svg>
            </button>
            <button
              class="pdp-icon-button pdp-gallery-next"
              type="button"
              :aria-label="`Show next ${product.name} image`"
              @click="moveProductDetailImage(1)"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
            </button>
          </template>

          <button
            v-if="activeProductImage && !hasMainImageError"
            class="pdp-icon-button pdp-zoom"
            type="button"
            :aria-label="`Zoom ${product.name} image`"
            @click="openImageZoom"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <circle cx="11" cy="11" r="6" />
              <path d="m20 20-4.5-4.5M11 8.5v5M8.5 11h5" />
            </svg>
          </button>
        </div>

        <div v-if="productImages.length > 1" class="pdp-thumbnails" aria-label="Product gallery thumbnails">
          <button
            v-for="(image, index) in productImages"
            :key="image"
            class="pdp-thumbnail"
            :class="{ 'is-active': activeImageIndex === index }"
            type="button"
            :aria-label="`Show ${product.name} image ${index + 1}`"
            :aria-current="activeImageIndex === index"
            @click="selectProductDetailImage(index)"
          >
            <img :src="image" :alt="''" loading="lazy" />
          </button>
        </div>
      </div>

      <div class="pdp-info">
        <div class="pdp-heading">
          <RouterLink
            v-if="brandName"
            class="pdp-eyebrow"
            :to="{ name: 'brand-details', params: { brandName } }"
          >
            {{ brandName }}
          </RouterLink>
          <a v-else-if="hasSupplier" class="pdp-eyebrow" href="#pdp-supplier">{{ supplierName }}</a>

          <h1 :id="`product-detail-title-${product.id}`">{{ product.name }}</h1>

          <div class="pdp-meta">
            <template v-if="hasProductRating">
              <span class="pdp-rating">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z" />
                </svg>
                {{ productRating }}
              </span>
              <span>{{ productReviewLabel }}</span>
              <span aria-hidden="true">•</span>
            </template>
            <span
              class="pdp-stock"
              :class="{ 'is-out': productStockLabel === 'Out of stock' }"
            >
              {{ productStockLabel }}
            </span>
          </div>

          <p v-if="hasNoPrice" class="pdp-price">Price unavailable</p>
          <p v-else class="pdp-price">
            <span>AED</span>
            {{ product.price }}
          </p>
        </div>

        <section
          v-if="productSizeOptions.length && !showVariantDropdowns"
          class="pdp-field"
          aria-label="Size"
        >
          <span class="pdp-field-label">Size</span>
          <div class="pdp-size-options" role="group" aria-label="Choose product size">
            <button
              v-for="size in productSizeOptions"
              :key="size"
              class="pdp-size-option"
              :class="{ 'is-selected': selectedProductSizeLabel === size }"
              type="button"
              :aria-pressed="selectedProductSizeLabel === size"
              @click="selectProductSize(size)"
            >
              {{ size }}
            </button>
          </div>
        </section>

        <section v-if="showVariantDropdowns" class="pdp-variants" aria-label="Available options">
          <label
            v-for="group in variantAttributeGroups"
            :key="group.name"
            class="pdp-field"
          >
            <span class="pdp-field-label">{{ group.name }}</span>
            <select
              class="pdp-select"
              :value="selectedVariantAttributes[group.name] || ''"
              @change="updateVariantSelection(group.name, $event.target.value)"
            >
              <option value="" disabled>Select {{ group.name }}</option>
              <option
                v-for="option in getVariantOptionsForAttribute(group.name)"
                :key="`${group.name}-${option}`"
                :value="option"
              >
                {{ option }}
              </option>
            </select>
          </label>
          <p v-if="isLoadingVariants" class="pdp-muted-note">Loading options...</p>
        </section>

        <label v-if="supplierOptions.length > 1" class="pdp-field">
          <span class="pdp-field-label">Choose Supplier</span>
          <select
            class="pdp-select"
            :value="supplierIdentifier"
            @change="selectProductSupplier($event.target.value)"
          >
            <option
              v-for="option in supplierOptions"
              :key="option.name"
              :value="option.name"
            >
              {{ option.displayName }}{{ option.customOutOfStock ? ' (Out of stock)' : '' }}
            </option>
          </select>
        </label>

        <dl class="pdp-info-rows">
          <div v-if="hasSupplier && supplierOptions.length <= 1">
            <dt>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M4 10h16l-1.5-5h-13zM5 10v9h14v-9M10 19v-5h4v5" />
              </svg>
              Supplier
            </dt>
            <dd>{{ supplierName }}</dd>
          </div>
          <div>
            <dt>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <circle cx="12" cy="12" r="8" />
                <path d="M12 8v4l3 2" />
              </svg>
              Delivery time
            </dt>
            <dd>{{ productDeliveryTimeLabel }}</dd>
          </div>
          <div v-if="product.category">
            <dt>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z" />
              </svg>
              Category
            </dt>
            <dd>{{ product.category }}</dd>
          </div>
          <div v-if="deliveryStatusMessage">
            <dt>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M3 7h11v9H3zM14 10h4l3 3v3h-7" />
                <circle cx="7" cy="17.5" r="1.5" />
                <circle cx="17" cy="17.5" r="1.5" />
              </svg>
              Availability
            </dt>
            <dd>
              <span
                class="pdp-availability"
                :class="{ 'is-blocked': isSelectedProductUnavailable, 'is-checking': isCheckingDeliverability }"
              >
                {{ deliveryStatusMessage.replace(/\.$/, '') }}
              </span>
            </dd>
          </div>
        </dl>

        <div class="pdp-purchase">
          <div v-if="!hasNoPrice" class="pdp-total">
            <span>Total</span>
            <strong>AED {{ product.price }}</strong>
          </div>

          <div
            v-if="productQuantity"
            class="pdp-quantity"
            :aria-label="`${product.name} quantity`"
          >
            <button
              type="button"
              :aria-label="`Decrease ${product.name} quantity`"
              @click="decreaseSelectedProductQuantity"
            >
              −
            </button>
            <span aria-live="polite">{{ productQuantity }} in cart</span>
            <button
              type="button"
              :aria-label="`Increase ${product.name} quantity`"
              :disabled="!canOrderSelectedProduct"
              @click="addSelectedProductToCart"
            >
              +
            </button>
          </div>
          <button
            v-else
            class="pdp-action"
            :class="{ 'is-rfq': isRfqOnly }"
            type="button"
            :disabled="!canOrderSelectedProduct"
            @click="isRfqOnly ? requestQuotationForProduct() : addSelectedProductToCart()"
          >
            {{ productDetailActionLabel }}
          </button>

          <div class="pdp-trust">
            <span>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M9 14 4 9l5-5" />
                <path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11" />
              </svg>
              Easy and hassle-free returns
            </span>
            <span>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 3 5 6v5c0 4.5 3 8.3 7 10 4-1.7 7-5.5 7-10V6z" />
                <path d="m9 12 2 2 4-4" />
              </svg>
              Secure payments
            </span>
          </div>
        </div>
      </div>
    </section>

    <!-- Supplier profile -->
    <section v-if="hasSupplier" id="pdp-supplier" class="pdp-supplier" aria-label="Supplier profile">
      <div class="pdp-supplier-identity">
        <span class="pdp-supplier-mark">
          <img v-if="supplierImage" :src="supplierImage" :alt="`${supplierName} logo`" />
          <span v-else>{{ supplierInitials }}</span>
        </span>
        <div>
          <span class="pdp-supplier-sold-by">Sold by</span>
          <h2>{{ supplierName }}</h2>
          <p>
            <span v-if="product.category">{{ product.category }}</span>
            <span v-if="product.category && supplierDistanceLabel" aria-hidden="true">•</span>
            <span v-if="supplierDistanceLabel">{{ supplierDistanceLabel }}</span>
          </p>
        </div>
      </div>
      <RouterLink
        class="pdp-link"
        :to="{ name: 'supplier-details', params: { supplierName: supplierIdentifier } }"
        @click="rememberSupplierSelection"
      >
        View supplier profile
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg>
      </RouterLink>
    </section>

    <!-- Detail tabs -->
    <section v-if="detailTabs.length" class="pdp-tabs" aria-label="Detailed product information">
      <div class="pdp-tablist" role="tablist" aria-label="Product details tabs">
        <button
          v-for="tab in detailTabs"
          :id="`pdp-tab-${tab.id}`"
          :key="tab.id"
          :data-tab="tab.id"
          class="pdp-tab"
          :class="{ 'is-active': activeDetailTab === tab.id }"
          type="button"
          role="tab"
          :aria-selected="activeDetailTab === tab.id"
          :aria-controls="`pdp-panel-${tab.id}`"
          :tabindex="activeDetailTab === tab.id ? 0 : -1"
          @click="activeDetailTab = tab.id"
          @keydown.right.prevent="focusDetailTab($event, 1)"
          @keydown.left.prevent="focusDetailTab($event, -1)"
        >
          {{ tab.label }}
        </button>
      </div>

      <div
        :id="`pdp-panel-${activeDetailTab}`"
        class="pdp-tabpanel"
        role="tabpanel"
        :aria-labelledby="`pdp-tab-${activeDetailTab}`"
      >
        <template v-if="activeDetailTab === 'overview'">
          <div v-if="productDescription" class="pdp-prose">
            <h3>{{ product.name }}</h3>
            <p :class="{ 'is-collapsed': !isProductDescriptionExpanded && isProductDescriptionLong }">
              {{ productDescription }}
            </p>
            <button
              v-if="isProductDescriptionLong"
              class="pdp-text-button"
              type="button"
              @click="toggleProductDescription"
            >
              {{ isProductDescriptionExpanded ? 'Show less' : 'Show more' }}
            </button>
          </div>
          <div v-if="brandDescription" class="pdp-prose">
            <h3>About {{ brandName }}</h3>
            <p :class="{ 'is-collapsed': !isBrandDescriptionExpanded && isBrandDescriptionLong }">
              {{ brandDescription }}
            </p>
            <button
              v-if="isBrandDescriptionLong"
              class="pdp-text-button"
              type="button"
              @click="isBrandDescriptionExpanded = !isBrandDescriptionExpanded"
            >
              {{ isBrandDescriptionExpanded ? 'Show less' : 'Show more' }}
            </button>
          </div>
        </template>

        <dl v-else-if="activeDetailTab === 'specs'" class="pdp-spec-grid">
          <div v-for="detail in specificationRows" :key="detail.label">
            <dt>{{ detail.label }}</dt>
            <dd>{{ detail.value }}</dd>
          </div>
        </dl>

        <dl v-else-if="activeDetailTab === 'delivery'" class="pdp-spec-grid">
          <div>
            <dt>Delivery time</dt>
            <dd>{{ productDeliveryTimeLabel }}</dd>
          </div>
          <div v-if="deliveryStatusMessage">
            <dt>Availability</dt>
            <dd>{{ deliveryStatusMessage }}</dd>
          </div>
          <div v-if="supplierAddress">
            <dt>Dispatched from</dt>
            <dd>{{ supplierAddress }}</dd>
          </div>
          <div v-if="isRfqOnly">
            <dt>Ordering</dt>
            <dd>Priced on quotation</dd>
          </div>
        </dl>

        <dl v-else-if="activeDetailTab === 'supplier'" class="pdp-spec-grid">
          <div>
            <dt>Supplier</dt>
            <dd>{{ supplierName }}</dd>
          </div>
          <div v-if="supplierAddress">
            <dt>Address</dt>
            <dd>{{ supplierAddress }}</dd>
          </div>
          <div v-if="productSupplierWebsite">
            <dt>Website</dt>
            <dd>
              <a
                class="pdp-link"
                :href="/^https?:\/\//.test(productSupplierWebsite) ? productSupplierWebsite : `https://${productSupplierWebsite}`"
                target="_blank"
                rel="noopener noreferrer"
              >
                {{ productSupplierWebsite }}
              </a>
            </dd>
          </div>
          <div v-if="supplierDistanceLabel">
            <dt>Distance</dt>
            <dd>{{ supplierDistanceLabel }}</dd>
          </div>
        </dl>
      </div>
    </section>

    <!-- Related products -->
    <section
      v-if="isLoadingRelatedProducts || relatedProductSuggestions.length"
      class="pdp-related"
      aria-labelledby="pdp-related-title"
    >
      <h2 id="pdp-related-title">Related products</h2>
      <div v-if="isLoadingRelatedProducts" class="pdp-related-row" aria-busy="true">
        <span v-for="index in 3" :key="index" class="pdp-related-skeleton" aria-hidden="true" />
        <span class="pdp-visually-hidden">Loading related products...</span>
      </div>
      <div v-else class="pdp-related-row">
        <ProductCard
          v-for="relatedProduct in relatedProductSuggestions"
          :key="relatedProduct.id"
          :product="relatedProduct"
          compact
          @select="openProductDetails"
        />
      </div>
    </section>

    <!-- Zoom viewer -->
    <Teleport to="body">
      <div
        v-if="isZoomOpen"
        class="pdp-zoom-backdrop"
        role="dialog"
        aria-modal="true"
        :aria-label="`${product.name} image`"
        @click.self="closeImageZoom"
      >
        <button class="pdp-icon-button pdp-zoom-close" type="button" aria-label="Close image" @click="closeImageZoom">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18" /></svg>
        </button>
        <img class="pdp-zoom-image" :src="activeProductImage" :alt="product.name" />
        <template v-if="productImages.length > 1">
          <button
            class="pdp-icon-button pdp-zoom-prev"
            type="button"
            aria-label="Previous image"
            @click="moveProductDetailImage(-1)"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 6-6 6 6 6" /></svg>
          </button>
          <button
            class="pdp-icon-button pdp-zoom-next"
            type="button"
            aria-label="Next image"
            @click="moveProductDetailImage(1)"
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
          </button>
        </template>
      </div>
    </Teleport>
  </div>
</template>
