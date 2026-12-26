import { apiRequest } from './http'
import { getImageUrl, mapItemToProduct } from './itemApi'
import { getProducts } from './productApi'
import { getSupplierDetails } from './supplierApi'
import { getSupplierStore } from './supplierStoreApi'
import { isPriceMissing } from '../data/productPrice'

// Supplier storefront (SupplierDetailsPage). Every list here is filtered to one supplier on
// the server: see buy_in_minutes/storefront.py.
const STOREFRONT_API = '/method/buy_in_minutes.storefront'

/*
 * Fallback for a backend that does not have buy_in_minutes.storefront yet (for example the
 * live site before a deploy). The store is then built from the older endpoints: get_items
 * still filters by supplier on the server; sorting and paging happen here instead, and
 * Store Picks (which need sales data) stay hidden.
 */
let storefrontApiMissing = false
const legacyCache = new Map()

function isMissingEndpoint(error) {
  return error?.status === 404
    || /failed to get method|no module named|not whitelisted|has no attribute/i.test(error?.message || '')
}

async function callStorefront(method, query, legacy) {
  if (!storefrontApiMissing) {
    try {
      const response = await apiRequest(`${STOREFRONT_API}.${method}?${query.toString()}`)
      return { message: response.message || {} }
    } catch (error) {
      if (!isMissingEndpoint(error)) {
        throw error
      }

      storefrontApiMissing = true
    }
  }

  return { legacy: await legacy() }
}

function isListable(product) {
  return product.image
    && !product.image.includes('grocery-card-image-v3.svg')
    && product.isPublished !== false
}

function orderableFirst(products) {
  const cannotBeOrdered = (product) => Number(product.inStock === false || isPriceMissing(product))
  return [...products].sort((left, right) => cannotBeOrdered(left) - cannotBeOrdered(right))
}

function legacyCategories(products) {
  const groups = new Map()

  products.forEach((product) => {
    if (!product.category) return
    const entry = groups.get(product.category) || { name: product.category, count: 0, image: product.image }
    entry.count += 1
    groups.set(product.category, entry)
  })

  return [...groups.values()].sort((left, right) => right.count - left.count || left.name.localeCompare(right.name))
}

async function loadLegacyStore(supplier) {
  if (legacyCache.has(supplier)) {
    return legacyCache.get(supplier)
  }

  const request = (async () => {
    const [store, details] = await Promise.all([
      getSupplierStore(supplier).catch(() => null),
      getSupplierDetails(supplier).catch(() => null),
    ])

    if (!store && !details) {
      return { found: false }
    }

    const supplierId = details?.supplier || store?.supplier || supplier
    const loaded = await getProducts({
      limit_page_length: 2000,
      supplier: supplierId,
      supplier_store: store?.storeCode || store?.id,
    })
    const seen = new Set()
    const products = loaded.filter((product) => isListable(product) && !seen.has(product.id) && seen.add(product.id))

    return { found: true, store, details: details || {}, supplierId, products }
  })()

  legacyCache.set(supplier, request)
  request.catch(() => legacyCache.delete(supplier))
  return request
}

async function getLegacyStorefront(supplier) {
  const data = await loadLegacyStore(supplier)

  if (!data.found) {
    return { found: false }
  }

  const { store, details, products } = data
  const categories = legacyCategories(products)
  const name = store?.name || details.displayName || supplier
  const description = store?.description || details.details || ''
  const banners = store?.bannerImage
    ? [{
      label: categories[0]?.name || '',
      headline: name,
      text: store.shortDescription || '',
      buttonLabel: '',
      link: '',
      desktopImage: store.bannerImage,
      mobileImage: '',
    }]
    : []

  return {
    found: true,
    id: data.supplierId,
    supplier: data.supplierId,
    storeCode: store?.storeCode || '',
    storeName: store?.name || '',
    name,
    logo: store?.image?.includes('fresh-market-placeholder') ? details.image || '' : store?.image || details.image || '',
    description,
    primaryColour: store?.primaryColour || '',
    website: store?.website || details.website || '',
    whatsapp: store?.whatsappNumber || '',
    storeType: categories[0]?.name || '',
    area: '',
    openingTime: '',
    closingTime: '',
    isOpen: null,
    minimumOrder: 0,
    sellerSince: store?.sellerSince || details.sellerSince || '',
    banners,
    categories,
    productCount: products.length,
    service: {
      deliveryRadiusKm: Number(products[0]?.supplierDetails?.customDeliveryRadius) || 0,
      deliveryAreas: '',
      payments: [],
      returns: '',
      supportHours: '',
      supportPhone: store?.contactNumber || '',
      supportEmail: store?.email || '',
      supportWhatsapp: store?.whatsappNumber || '',
    },
  }
}

async function getLegacyProducts(supplier, options) {
  const data = await loadLegacyStore(supplier)

  if (!data.found) {
    return { found: false, items: [], total: 0, priceBounds: null }
  }

  const words = String(options.search || '').toLowerCase().split(/\s+/).filter(Boolean)
  const priceOf = (product) => Number(product.price) || 0
  let products = data.products

  if (options.category) products = products.filter((product) => product.category === options.category)
  if (words.length) {
    products = products.filter((product) => {
      const text = [product.name, product.itemCode, product.category, product.brand, product.description].join(' ').toLowerCase()
      return words.every((word) => text.includes(word))
    })
  }
  if (options.minPrice !== '' && options.minPrice !== null) products = products.filter((product) => priceOf(product) > 0 && priceOf(product) >= Number(options.minPrice))
  if (options.maxPrice !== '' && options.maxPrice !== null) products = products.filter((product) => priceOf(product) > 0 && priceOf(product) <= Number(options.maxPrice))
  if (options.inStock) products = products.filter((product) => product.inStock !== false)
  // Price sorts put quote-only products (no price) after the priced ones.
  const unpriced = (product) => Number(priceOf(product) <= 0)
  if (options.sort === 'price-asc') products = [...products].sort((left, right) => unpriced(left) - unpriced(right) || priceOf(left) - priceOf(right))
  if (options.sort === 'price-desc') products = [...products].sort((left, right) => unpriced(left) - unpriced(right) || priceOf(right) - priceOf(left))

  products = orderableFirst(products)
  const prices = data.products.map(priceOf).filter((price) => price > 0)

  return {
    found: true,
    items: products.slice(options.start, options.start + options.pageLength),
    total: products.length,
    priceBounds: prices.length ? { min: Math.min(...prices), max: Math.max(...prices) } : null,
  }
}

async function getLegacyHighlights(supplier) {
  const data = await loadLegacyStore(supplier)
  const products = data.found ? data.products : []
  const flagged = products.filter((product) => product.customPopularItems)

  return {
    featuredMode: flagged.length ? 'featured' : 'new',
    featured: orderableFirst(flagged.length ? flagged : products).slice(0, 8),
    picks: [],
  }
}

function mapProducts(items = []) {
  return Promise.all(items.map(mapItemToProduct))
}

function mapBanner(banner = {}) {
  return {
    label: banner.label || '',
    headline: banner.headline || '',
    text: banner.text || '',
    buttonLabel: banner.button_label || '',
    link: banner.link || '',
    desktopImage: getImageUrl(banner.desktop_image),
    mobileImage: getImageUrl(banner.mobile_image),
  }
}

function mapStorefront(store = {}) {
  const service = store.service || {}

  return {
    found: true,
    id: store.id,
    supplier: store.supplier || '',
    storeCode: store.store_code || '',
    storeName: store.store_name || '',
    name: store.name || '',
    logo: getImageUrl(store.logo),
    description: store.description || '',
    primaryColour: store.primary_colour || '',
    website: store.website || '',
    whatsapp: store.whatsapp || '',
    social: {
      facebook: store.social?.facebook || '',
      instagram: store.social?.instagram || '',
      linkedin: store.social?.linkedin || '',
      googleMap: store.social?.google_map || '',
    },
    companyName: store.company_name || '',
    contact: {
      phone: store.contact?.phone || '',
      email: store.contact?.email || '',
      whatsapp: store.contact?.whatsapp || '',
      address: store.contact?.address || '',
      businessHours: store.contact?.business_hours || '',
    },
    storeType: store.store_type || '',
    area: store.area || '',
    openingTime: store.opening_time || '',
    closingTime: store.closing_time || '',
    isOpen: typeof store.is_open === 'boolean' ? store.is_open : null,
    minimumOrder: Number(store.minimum_order) || 0,
    sellerSince: store.seller_since || '',
    banners: (store.banners || []).map(mapBanner).filter((banner) => banner.desktopImage),
    categories: (store.categories || []).map((category) => ({
      name: category.name,
      count: Number(category.count) || 0,
      image: getImageUrl(category.image),
    })),
    productCount: Number(store.product_count) || 0,
    service: {
      deliveryRadiusKm: Number(service.delivery_radius_km) || 0,
      deliveryAreas: service.delivery_areas || '',
      payments: service.payments || [],
      returns: service.returns || '',
      supportHours: service.support_hours || '',
      supportPhone: service.support_phone || '',
      supportEmail: service.support_email || '',
      supportWhatsapp: service.support_whatsapp || '',
    },
  }
}

export async function getStorefront(supplier) {
  const query = new URLSearchParams({ supplier })
  const response = await callStorefront('get_storefront', query, () => getLegacyStorefront(supplier))

  if (response.legacy) {
    return response.legacy
  }

  const store = response.message

  if (!store.found) {
    return { found: false }
  }

  const storefront = mapStorefront(store)

  // A backend from before unpriced products were listed reports such a store as empty.
  // Its groups and count then come from get_items; the rest of the profile is kept.
  if (!storefront.productCount) {
    const legacy = await getLegacyStorefront(supplier).catch(() => null)

    if (legacy?.productCount) {
      return {
        ...storefront,
        categories: legacy.categories,
        productCount: legacy.productCount,
        storeType: storefront.storeType || legacy.storeType,
      }
    }
  }

  return storefront
}

export async function getStorefrontProducts({
  supplier,
  category = '',
  search = '',
  minPrice = '',
  maxPrice = '',
  inStock = false,
  sort = 'newest',
  start = 0,
  pageLength = 12,
}) {
  const query = new URLSearchParams({
    supplier,
    sort,
    start: String(start),
    page_length: String(pageLength),
  })

  if (category) query.set('category', category)
  if (search) query.set('search', search)
  if (minPrice !== '' && minPrice !== null) query.set('min_price', String(minPrice))
  if (maxPrice !== '' && maxPrice !== null) query.set('max_price', String(maxPrice))
  if (inStock) query.set('in_stock', '1')

  const response = await callStorefront('get_storefront_products', query, () =>
    getLegacyProducts(supplier, { category, search, minPrice, maxPrice, inStock, sort, start, pageLength }),
  )

  if (response.legacy) {
    return response.legacy
  }

  const result = response.message

  // Same older backend as in getStorefront(): nothing at all, not even a price range.
  if (result.found !== false && !Number(result.total) && !result.price_bounds) {
    const legacy = await getLegacyProducts(supplier, { category, search, minPrice, maxPrice, inStock, sort, start, pageLength })
      .catch(() => null)

    if (legacy?.found) {
      return legacy
    }
  }

  return {
    found: result.found !== false,
    items: await mapProducts(result.items),
    total: Number(result.total) || 0,
    priceBounds: result.price_bounds
      ? { min: Number(result.price_bounds.min) || 0, max: Number(result.price_bounds.max) || 0 }
      : null,
  }
}

export async function getStorefrontHighlights(supplier) {
  const query = new URLSearchParams({ supplier })
  const response = await callStorefront('get_storefront_highlights', query, () => getLegacyHighlights(supplier))

  if (response.legacy) {
    return response.legacy
  }

  const result = response.message

  if (result.found !== false && !result.featured?.items?.length) {
    const legacy = await getLegacyHighlights(supplier).catch(() => null)

    if (legacy?.featured.length) {
      return legacy
    }
  }

  return {
    featuredMode: result.featured?.mode === 'new' ? 'new' : 'featured',
    featured: await mapProducts(result.featured?.items),
    picks: await mapProducts(result.picks),
  }
}
