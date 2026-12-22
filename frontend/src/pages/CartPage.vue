<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { getCurrentUser, hasPersistedPhoneAuthState, restoreLoginSession } from '../api/authApi'
import { getCustomerToSupplierDistanceKm, LOCATION_UPDATED_EVENT } from '../api/deliveryEta'
import {
  createCashOnDeliveryOrder,
  createOnlineCheckout,
  resumeCheckoutSession,
  storeCheckoutResumeToken,
} from '../api/paymentApi'
import { createRequestForQuotationFromCart } from '../api/rfqApi'
import { customerAddresses } from '../data/addressStore'
import { clearCurrentUser, currentUser, isAuthReady, setCurrentUser } from '../data/authStore'
import { clearCart } from '../data/cartStore'
import { trackBeginCheckout, trackViewCart } from '../analytics'
import ItemSuggestions from '../components/product/ItemSuggestions.vue'
import {
  BASIC_KIT_REQUIRED_MESSAGE,
  cartProducts,
  hasWeekKitWithoutBasicKit,
  updateCartProductQuantity,
} from '../data/cartStore'

const emit = defineEmits(['continueShopping', 'login'])
// Suggestions (Item.custom_item_suggestions) are based on everything in the cart.
const cartSuggestionItemCodes = computed(() =>
  cartProducts.value.map((item) => item.itemCode || item.id),
)
const router = useRouter()

const totalDeliveryDistanceKm = ref(null)
const isDeliveryDistanceLoading = ref(false)
const deliveryFee = computed(() => calculateDeliveryFee(totalDeliveryDistanceKm.value))
const itemsTotal = computed(() =>
  cartProducts.value.reduce((total, item) => total + getItemLineTotal(item), 0),
)
const payableTotal = computed(() =>
  Math.max(itemsTotal.value + deliveryFee.value, 0),
)
const isStartingCheckout = ref(false)
const isPlacingCodOrder = ref(false)
const isSubmittingRfq = ref(false)
const checkoutError = ref('')
const checkoutMessageRef = ref(null)
const rfqSuccessMessage = ref('')
const rfqErrorMessage = ref('')
const rfqEmail = ref('')
const isAddressRequired = ref(false)
const isAddressExpanded = ref(false)
const fulfillmentMode = ref('delivery')
const selectedDeliverySlot = ref('')
const deliveryDateInput = ref(null)
const isDeliveryDatePickerVisible = ref(false)
const rfqRequiredDateInput = ref(null)
const isRfqRequiredDatePickerVisible = ref(false)
const selectedRfqRequiredDate = ref('')
const LAST_COD_ORDER_ITEMS_STORAGE_KEY = 'buyInMinutesLastCodOrderItems'
const SUPPLIER_MINIMUM_ORDER_RULES = [
  {
    supplierNames: ['Red Chilly Restaurant', 'Red Chillies', 'Red Chillies Restaurant'],
    minimumQuantity: 20,
  },
]
const deliverySlots = [
  '10 AM - 12 PM',
  '12 PM - 2 PM',
  '2 PM - 4 PM',
  '4 PM - 6 PM',
]
const selectedDeliveryDate = ref('')
function itemRequiresDeliverySlot(item) {
  return (
    item?.customDeliverySlots === true
    || item?.customDeliverySlots === 1
    || item?.customDeliverySlots === '1'
    || item?.customDeliverySlots === 'Yes'
    || item?.custom_delivery_slots === true
    || item?.custom_delivery_slots === 1
    || item?.custom_delivery_slots === '1'
    || item?.custom_delivery_slots === 'Yes'
  )
}

const requiresDeliverySlot = computed(() =>
  cartProducts.value.some((item) => itemRequiresDeliverySlot(item)),
)
const effectiveDeliverySlot = computed(() =>
  requiresDeliverySlot.value ? selectedDeliverySlot.value : '',
)
const isCustomerPickup = computed(() => fulfillmentMode.value === 'pickup')
const selectedDeliveryDateContext = computed(() =>
  isCustomerPickup.value ? 'Pickup date' : 'Delivery date',
)
const orderScheduleLabel = computed(() =>
  isCustomerPickup.value ? 'Pickup date' : 'Delivery date',
)
const orderSlotTitle = computed(() =>
  isCustomerPickup.value ? 'Choose pickup slot' : 'Choose delivery slot',
)
const orderSlotDescription = computed(() =>
  isCustomerPickup.value
    ? 'Pick the time slot that works best for pickup.'
    : 'Pick the time window that works best.',
)

const canCheckout = computed(() => isAuthReady.value && Boolean(currentUser.value))

// The pay buttons stay fixed on phones, so bring the error into view when one appears.
watch(checkoutError, async (message) => {
  if (!message) {
    return
  }

  await nextTick()
  checkoutMessageRef.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
})

const checkoutButtonLabel = computed(() => {
  if (!isAuthReady.value) {
    return 'Checking session...'
  }

  return canCheckout.value ? '' : 'Login to Proceed'
})
const hasDeliveryAddress = computed(() => customerAddresses.value.length > 0)
const selectedDeliveryDateLabel = computed(() => formatDeliveryDate(selectedDeliveryDate.value))
const selectedRfqRequiredDateLabel = computed(() => formatDeliveryDate(selectedRfqRequiredDate.value))
const deliveryDatePrompt = computed(() =>
  isCustomerPickup.value ? 'Choose pickup date' : 'Choose delivery date',
)
// Any date from today onwards; ERPNext rejects a delivery date before the order date.
const deliveryDateMin = computed(() => getTodayDateValue())
const deliveryDateMax = computed(() => undefined)
const rfqRequiredDatePrompt = computed(() => 'Choose required date')
// Quick-pick pills for the next 7 days; "Other date" opens the native picker for later dates.
const QUICK_DATE_COUNT = 7
const quickDateOptions = computed(() => {
  const start = new Date(`${deliveryDateMin.value}T00:00:00`)

  return Array.from({ length: QUICK_DATE_COUNT }, (_, offset) => {
    const date = new Date(start)
    date.setDate(start.getDate() + offset)
    const value = [
      date.getFullYear(),
      String(date.getMonth() + 1).padStart(2, '0'),
      String(date.getDate()).padStart(2, '0'),
    ].join('-')
    const dayLabel = offset === 0
      ? 'Today'
      : offset === 1
        ? 'Tomorrow'
        : new Intl.DateTimeFormat('en-US', { weekday: 'short' }).format(date)

    return {
      value,
      dayLabel,
      dateLabel: new Intl.DateTimeFormat('en-US', { day: 'numeric', month: 'short' }).format(date),
    }
  })
})
const isOtherDeliveryDateSelected = computed(() =>
  Boolean(selectedDeliveryDate.value)
  && !quickDateOptions.value.some((option) => option.value === selectedDeliveryDate.value),
)
const deliveryMethodSubtitle = computed(() => {
  if (isDeliveryDistanceLoading.value) {
    return 'To your door · calculating fee...'
  }

  return deliveryFee.value
    ? `To your door · ${formatCurrency(deliveryFee.value)}`
    : 'To your door'
})

function selectQuickDeliveryDate(value) {
  selectedDeliveryDate.value = value
}

function quickDateLabel(value) {
  const date = new Date(`${value}T00:00:00`)

  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('en-US', { day: 'numeric', month: 'short' }).format(date)
}
const selectedDeliveryAddress = computed(() =>
  customerAddresses.value.find((address) => address.isDefault)
  || customerAddresses.value[0]
  || null,
)
const selectedDeliveryAddressSummary = computed(() => {
  if (!selectedDeliveryAddress.value) {
    return ''
  }

  return [
    selectedDeliveryAddress.value.area,
    selectedDeliveryAddress.value.building,
    selectedDeliveryAddress.value.street,
    selectedDeliveryAddress.value.emirate,
  ].filter(Boolean).slice(0, 3).join(', ')
})
const rfqEmailPrefill = computed(() =>
  String(
    selectedDeliveryAddress.value?.email
    || currentUser.value?.email
    || '',
  ).trim(),
)
const totalUnits = computed(() =>
  cartProducts.value.reduce((total, item) => total + Number(item.quantity || 0), 0),
)
const totalLines = computed(() => cartProducts.value.length)
const isRfqCart = computed(() =>
  cartProducts.value.length > 0
  && cartProducts.value.every((item) => item?.customRfqOnly === true),
)
const pickupLocations = computed(() => {
  const locations = []
  const seen = new Set()

  cartProducts.value.forEach((item) => {
    const supplierName = String(item?.supplierName || item?.supplier || '').trim()
    const supplierAddress = String(
      item?.supplierAddress
      || item?.supplierDetails?.customGoogleAddress
      || item?.supplierDetails?.custom_google_address
      || '',
    ).trim()
    const locationKey = `${supplierName}::${supplierAddress}`

    if (!supplierAddress || seen.has(locationKey)) {
      return
    }

    seen.add(locationKey)
    locations.push({
      supplierName: supplierName || 'Pickup location',
      supplierAddress,
    })
  })

  return locations
})
const cartDistanceRefreshKey = computed(() =>
  cartProducts.value
    .map((item) => [item.id, item.quantity, item.price, item.size || ''].join(':'))
    .join('|'),
)
const itemSavings = computed(() =>
  cartProducts.value.reduce((total, item) => total + getItemLineSavings(item), 0),
)

function formatDistanceValue(distanceKm) {
  if (!Number.isFinite(distanceKm) || distanceKm <= 0) {
    return ''
  }

  return distanceKm >= 10
    ? distanceKm.toFixed(1).replace(/\.0$/, '')
    : distanceKm.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
}

function calculateDeliveryFee(distanceKm) {
  if (!cartProducts.value.length || !Number.isFinite(distanceKm) || distanceKm <= 0) {
    return 0
  }

  const baseDeliveryFee = cartProducts.value.reduce((highestFee, item) => {
    const itemDeliveryFee = Number(item?.customDeliveryFee ?? item?.custom_delivery_fee)

    return Number.isFinite(itemDeliveryFee) && itemDeliveryFee > highestFee
      ? itemDeliveryFee
      : highestFee
  }, 0) || 10
  const roundedDistanceKm = Math.ceil(distanceKm)

  return roundedDistanceKm <= 10
    ? baseDeliveryFee
    : baseDeliveryFee + (roundedDistanceKm - 10)
}

function formatCurrency(value) {
  const amount = Number(value || 0)

  if (!Number.isFinite(amount)) {
    return 'AED 0'
  }

  return `AED ${amount}`
}

function getItemLineTotal(item) {
  return Number(item?.price || 0) * Number(item?.quantity || 0)
}

function normalizeSupplierName(value = '') {
  return String(value).trim().toLowerCase()
}

function getCartSupplierName(item = {}) {
  return String(item.supplierName || item.supplier || item.supplierDetails?.displayName || item.supplierDetails?.name || '').trim()
}

function getSupplierMinimumOrderError() {
  for (const rule of SUPPLIER_MINIMUM_ORDER_RULES) {
    const supplierNameSet = new Set(rule.supplierNames.map(normalizeSupplierName))
    const supplierQuantity = cartProducts.value.reduce((total, item) => (
      supplierNameSet.has(normalizeSupplierName(getCartSupplierName(item)))
        ? total + Number(item.quantity || 0)
        : total
    ), 0)

    if (supplierQuantity > 0 && supplierQuantity < rule.minimumQuantity) {
      return `${rule.supplierNames[0]} requires a minimum order of ${rule.minimumQuantity} items.`
    }
  }

  return ''
}

function toFiniteNumber(value) {
  const numberValue = Number(value)

  return Number.isFinite(numberValue) ? numberValue : null
}

function getCoordinatePair(latitudeValue, longitudeValue) {
  const latitude = toFiniteNumber(latitudeValue)
  const longitude = toFiniteNumber(longitudeValue)

  if (latitude === null || longitude === null) {
    return null
  }

  return { lat: latitude, lng: longitude }
}

function calculateDistanceKm(origin, destination) {
  const earthRadiusKm = 6371.0088
  const originLatitude = origin.lat * Math.PI / 180
  const originLongitude = origin.lng * Math.PI / 180
  const destinationLatitude = destination.lat * Math.PI / 180
  const destinationLongitude = destination.lng * Math.PI / 180
  const latitudeDelta = destinationLatitude - originLatitude
  const longitudeDelta = destinationLongitude - originLongitude
  const haversine = Math.sin(latitudeDelta / 2) ** 2
    + Math.cos(originLatitude)
    * Math.cos(destinationLatitude)
    * Math.sin(longitudeDelta / 2) ** 2

  return 2 * earthRadiusKm * Math.asin(Math.sqrt(haversine))
}

function getSupplierDeliveryRadius(item = {}) {
  return toFiniteNumber(
    item?.supplierDetails?.customDeliveryRadius
      ?? item?.supplierDetails?.custom_delivery_radius
      ?? item?.supplierDeliveryRadius
      ?? item?.customDeliveryRadius
      ?? item?.custom_delivery_radius,
  )
}

function getSupplierCoordinates(item = {}) {
  return getCoordinatePair(
    item?.supplierDetails?.customLatitude
      || item?.supplierDetails?.custom_latitude
      || item?.supplierLatitude
      || item?.custom_latitude,
    item?.supplierDetails?.customLongitude
      || item?.supplierDetails?.custom_longitude
      || item?.supplierLongitude
      || item?.custom_longitude,
  )
}

function getDeliveryRadiusError() {
  if (isCustomerPickup.value) {
    return ''
  }

  const customerCoordinates = getCoordinatePair(
    selectedDeliveryAddress.value?.latitude,
    selectedDeliveryAddress.value?.longitude,
  )

  if (!customerCoordinates) {
    return ''
  }

  for (const item of cartProducts.value) {
    const deliveryRadiusKm = getSupplierDeliveryRadius(item)
    const supplierCoordinates = getSupplierCoordinates(item)

    if (!deliveryRadiusKm || deliveryRadiusKm <= 0 || !supplierCoordinates) {
      continue
    }

    const distanceKm = calculateDistanceKm(customerCoordinates, supplierCoordinates)
    if (distanceKm <= deliveryRadiusKm) {
      continue
    }

    return `${item.name || 'This item'} should not deliver in this location.`
  }

  return ''
}

function getItemLineSavings(item) {
  const unitPrice = Number(item?.price || 0)

  if (!item?.oldPrice || Number(item.oldPrice) <= unitPrice) {
    return 0
  }

  return (Number(item.oldPrice) - unitPrice) * Number(item.quantity || 0)
}

function removeCartItem(itemId) {
  updateCartProductQuantity(itemId, 0)
}

function getSupplierDistanceKey(item = {}) {
  const latitude = item?.supplierDetails?.customLatitude
    || item?.supplierDetails?.custom_latitude
    || item?.supplierLatitude
    || item?.custom_latitude
    || ''
  const longitude = item?.supplierDetails?.customLongitude
    || item?.supplierDetails?.custom_longitude
    || item?.supplierLongitude
    || item?.custom_longitude
    || ''
  const supplierAddress = String(
    item?.supplierDetails?.customGoogleAddress
      || item?.supplierDetails?.custom_google_address
      || item?.supplierAddress
      || '',
  ).trim().toLowerCase()

  if (latitude && longitude) {
    return `coords:${latitude},${longitude}`
  }

  if (supplierAddress) {
    return `address:${supplierAddress}`
  }

  return `item:${item.id}`
}

let deliveryDistanceRequestId = 0

async function refreshDeliveryDistance() {
  const requestId = ++deliveryDistanceRequestId

  if (!cartProducts.value.length) {
    totalDeliveryDistanceKm.value = null
    isDeliveryDistanceLoading.value = false
    return
  }

  isDeliveryDistanceLoading.value = true

  try {
    const uniqueSupplierItems = Array.from(
      cartProducts.value.reduce((supplierMap, item) => {
        const supplierKey = getSupplierDistanceKey(item)

        if (!supplierMap.has(supplierKey)) {
          supplierMap.set(supplierKey, item)
        }

        return supplierMap
      }, new Map()).values(),
    )
    const distances = await Promise.all(
      uniqueSupplierItems.map((item) => getCustomerToSupplierDistanceKm(item)),
    )

    if (requestId !== deliveryDistanceRequestId) {
      return
    }

    const resolvedDistances = distances.filter((distance) => Number.isFinite(distance) && distance > 0)
    totalDeliveryDistanceKm.value = resolvedDistances.length
      ? resolvedDistances.reduce((total, distance) => total + distance, 0)
      : null
  } catch {
    if (requestId !== deliveryDistanceRequestId) {
      return
    }

    totalDeliveryDistanceKm.value = null
  } finally {
    if (requestId === deliveryDistanceRequestId) {
      isDeliveryDistanceLoading.value = false
    }
  }
}

function selectDeliverySlot(slot) {
  selectedDeliverySlot.value = slot
}

function selectFulfillmentMode(mode) {
  fulfillmentMode.value = mode

  if (selectedDeliveryDate.value && selectedDeliveryDate.value < getTodayDateValue()) {
    selectedDeliveryDate.value = ''
  }
}

function openDeliveryDatePicker() {
  isDeliveryDatePickerVisible.value = true
  const input = deliveryDateInput.value

  if (!input) {
    return
  }

  input.focus()

  if (typeof input.showPicker === 'function') {
    input.showPicker()
    return
  }

  input.click()
}

function getTodayDateValue() {
  const today = new Date()
  const year = today.getFullYear()
  const month = String(today.getMonth() + 1).padStart(2, '0')
  const day = String(today.getDate()).padStart(2, '0')

  return `${year}-${month}-${day}`
}

function openRfqRequiredDatePicker() {
  isRfqRequiredDatePickerVisible.value = true
  const input = rfqRequiredDateInput.value

  if (!input) {
    return
  }

  input.focus()

  if (typeof input.showPicker === 'function') {
    input.showPicker()
    return
  }

  input.click()
}

function formatDeliveryDate(dateValue) {
  if (!dateValue) {
    return ''
  }

  const deliveryDate = new Date(`${dateValue}T00:00:00`)

  if (Number.isNaN(deliveryDate.getTime())) {
    return dateValue
  }

  return new Intl.DateTimeFormat('en-US', {
    weekday: 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  }).format(deliveryDate)
}

async function refreshCurrentSession() {
  try {
    let checkoutResumeUser = null

    try {
      const checkoutResumeResponse = await resumeCheckoutSession()
      checkoutResumeUser = checkoutResumeResponse?.message?.user
    } catch (error) {
      console.error('Unable to resume checkout session', error)
    }

    if (checkoutResumeUser) {
      setCurrentUser(checkoutResumeUser)
      return true
    }

    const response = await getCurrentUser()
    const message = response?.message || {}

    if (message.is_authenticated) {
      setCurrentUser(message.user)
      return true
    }

    const restoredSession = await restoreLoginSession().catch(() => null)
    const restoredUser = restoredSession?.message?.user

    if (restoredUser) {
      setCurrentUser(restoredUser)
      return true
    }

    clearCurrentUser()
    return false
  } catch (error) {
    console.error('Unable to refresh checkout session', error)

    if (!currentUser.value && !hasPersistedPhoneAuthState()) {
      clearCurrentUser()
    }

    return false
  }
}

async function ensureCheckoutSession() {
  const sessionReady = await refreshCurrentSession()

  if (sessionReady && canCheckout.value) {
    return true
  }

  emit('login')
  return false
}

function isAuthenticationError(error) {
  // Only a real login problem. A bare "session" match also caught Stripe's
  // "Checkout Session" errors and hid them behind "Session restored".
  const message = error?.message || ''
  if (error?.status === 401) {
    return true
  }
  if (error?.status === 403 && /log ?in|sign in|session|not permitted|authentication/i.test(message)) {
    return true
  }
  return /please (sign|log) ?in|session (has )?expired|not logged in/i.test(message)
}

async function startStripeCheckout() {
  checkoutError.value = ''
  rfqSuccessMessage.value = ''
  rfqErrorMessage.value = ''
  isAddressRequired.value = false

  if (!(await ensureCheckoutSession())) {
    return
  }

  if (!hasDeliveryAddress.value) {
    checkoutError.value = 'Please add a delivery address before checkout.'
    isAddressRequired.value = true
    return
  }

  if (!selectedDeliveryDate.value) {
    checkoutError.value = `Please choose a ${isCustomerPickup.value ? 'pickup' : 'delivery'} date before checkout.`
    return
  }

  if (requiresDeliverySlot.value && !selectedDeliverySlot.value) {
    checkoutError.value = 'Please choose a delivery slot before checkout.'
    return
  }

  if (hasWeekKitWithoutBasicKit.value) {
    checkoutError.value = BASIC_KIT_REQUIRED_MESSAGE
    return
  }

  const deliveryRadiusError = getDeliveryRadiusError()
  if (deliveryRadiusError) {
    checkoutError.value = deliveryRadiusError
    return
  }

  const supplierMinimumOrderError = getSupplierMinimumOrderError()
  if (supplierMinimumOrderError) {
    checkoutError.value = supplierMinimumOrderError
    return
  }

  isStartingCheckout.value = true
  trackBeginCheckout(cartProducts.value, 'card')

  try {
    console.log('Pay now checkout payload', {
      cartItems: cartProducts.value,
      deliveryAddress: selectedDeliveryAddress.value,
      deliveryDate: selectedDeliveryDate.value,
      deliverySlot: effectiveDeliverySlot.value,
    })
    const response = await createOnlineCheckout(
      cartProducts.value,
      selectedDeliveryAddress.value,
      selectedDeliveryDate.value,
      effectiveDeliverySlot.value,
      deliveryFee.value,
      isCustomerPickup.value,
    )
    console.log('Pay now checkout response', response)
    const checkoutUrl = response?.message?.checkout_url
    const checkoutResumeToken = response?.message?.checkout_resume_token

    if (!checkoutUrl) {
      throw new Error(response?.message?.message || 'Unable to start checkout.')
    }

    storeCheckoutResumeToken(checkoutResumeToken)
    window.location.assign(checkoutUrl)
  } catch (error) {
    console.error('Pay now checkout failed', error)

    if (isAuthenticationError(error)) {
      const sessionRecovered = await refreshCurrentSession()

      if (sessionRecovered && currentUser.value) {
        checkoutError.value = 'Session restored. Please click Pay Now again.'
        return
      }

      if (!hasPersistedPhoneAuthState()) {
        clearCurrentUser()
      }

      emit('login')
      return
    }

    checkoutError.value = error.message
  } finally {
    isStartingCheckout.value = false
  }
}

async function placeCashOnDeliveryOrder() {
  checkoutError.value = ''
  rfqSuccessMessage.value = ''
  rfqErrorMessage.value = ''
  isAddressRequired.value = false

  if (!(await ensureCheckoutSession())) {
    return
  }

  if (!hasDeliveryAddress.value) {
    checkoutError.value = 'Please add a delivery address before checkout.'
    isAddressRequired.value = true
    return
  }

  if (!selectedDeliveryDate.value) {
    checkoutError.value = `Please choose a ${isCustomerPickup.value ? 'pickup' : 'delivery'} date before placing the order.`
    return
  }

  if (requiresDeliverySlot.value && !selectedDeliverySlot.value) {
    checkoutError.value = 'Please choose a delivery slot before placing the order.'
    return
  }

  if (hasWeekKitWithoutBasicKit.value) {
    checkoutError.value = BASIC_KIT_REQUIRED_MESSAGE
    return
  }

  const deliveryRadiusError = getDeliveryRadiusError()
  if (deliveryRadiusError) {
    checkoutError.value = deliveryRadiusError
    return
  }

  const supplierMinimumOrderError = getSupplierMinimumOrderError()
  if (supplierMinimumOrderError) {
    checkoutError.value = supplierMinimumOrderError
    return
  }

  isPlacingCodOrder.value = true
  trackBeginCheckout(cartProducts.value, 'cash_on_delivery')

  try {
    console.log('Cash on delivery order payload', {
      cartItems: cartProducts.value,
      deliveryAddress: selectedDeliveryAddress.value,
      deliveryDate: selectedDeliveryDate.value,
      deliverySlot: effectiveDeliverySlot.value,
    })
    const response = await createCashOnDeliveryOrder(
      cartProducts.value,
      selectedDeliveryAddress.value,
      selectedDeliveryDate.value,
      effectiveDeliverySlot.value,
      deliveryFee.value,
      isCustomerPickup.value,
    )
    console.log('Cash on delivery order response', response)
    const salesOrder = response?.message?.sales_order
    const purchaseOrders = response?.message?.purchase_orders || []
    const orderedItems = cartProducts.value.map((item) => ({
      item_code: item.itemCode || item.id,
      item_name: item.name,
      qty: item.quantity,
      amount: item.price * item.quantity,
      image: item.image,
      size: item.size || '',
    }))

    sessionStorage.setItem(LAST_COD_ORDER_ITEMS_STORAGE_KEY, JSON.stringify(orderedItems))
    clearCart()
    await router.push({
      name: 'payment-success',
      query: {
        method: 'cod',
        ...(salesOrder ? { sales_order: salesOrder } : {}),
        ...(purchaseOrders.length ? { purchase_orders: purchaseOrders.join(',') } : {}),
      },
    })
  } catch (error) {
    console.error('Cash on delivery order failed', error)

    if (isAuthenticationError(error)) {
      const sessionRecovered = await refreshCurrentSession()

      if (sessionRecovered && currentUser.value) {
        checkoutError.value = 'Session restored. Please click Cash on Delivery again.'
        return
      }

      if (!hasPersistedPhoneAuthState()) {
        clearCurrentUser()
      }

      emit('login')
      return
    }

    checkoutError.value = error.message
  } finally {
    isPlacingCodOrder.value = false
  }
}

async function submitCartRequestForQuotation() {
  checkoutError.value = ''
  rfqSuccessMessage.value = ''
  rfqErrorMessage.value = ''
  isAddressRequired.value = false

  if (!(await ensureCheckoutSession())) {
    return
  }

  if (!isRfqCart.value || !cartProducts.value.length) {
    rfqErrorMessage.value = 'No quotation items found in the cart.'
    return
  }

  if (!selectedRfqRequiredDate.value) {
    rfqErrorMessage.value = 'Please choose a required date before requesting a quotation.'
    return
  }

  if (!String(rfqEmail.value || '').trim()) {
    rfqErrorMessage.value = 'Please enter an email before requesting a quotation.'
    return
  }

  isSubmittingRfq.value = true

  try {
    const quotationRequest = await createRequestForQuotationFromCart(
      cartProducts.value,
      null,
      selectedRfqRequiredDate.value,
      rfqEmail.value,
    )

    clearCart()
    rfqSuccessMessage.value = quotationRequest?.name
      ? `Request for quotation created: ${quotationRequest.name}`
      : 'Request for quotation created successfully.'
  } catch (error) {
    if (isAuthenticationError(error)) {
      const sessionRecovered = await refreshCurrentSession()

      if (sessionRecovered && currentUser.value) {
        rfqErrorMessage.value = 'Session restored. Please click Request for Quotation again.'
        return
      }

      if (!hasPersistedPhoneAuthState()) {
        clearCurrentUser()
      }

      emit('login')
      return
    }

    rfqErrorMessage.value = error.message || 'Unable to create request for quotation.'
  } finally {
    isSubmittingRfq.value = false
  }
}

function goToAddAddress() {
  router.push({
    name: 'addresses',
    query: {
      add: '1',
      returnTo: 'cart',
    },
  })
}

function goToManageAddresses() {
  router.push({
    name: 'addresses',
    query: {
      returnTo: 'cart',
    },
  })
}

function handleWindowFocus() {
  refreshCurrentSession()
}

onMounted(() => {
  trackViewCart(cartProducts.value)
  refreshCurrentSession()
  refreshDeliveryDistance()
  window.addEventListener('focus', handleWindowFocus)
  window.addEventListener('pageshow', handleWindowFocus)
  window.addEventListener(LOCATION_UPDATED_EVENT, refreshDeliveryDistance)
})

onUnmounted(() => {
  window.removeEventListener('focus', handleWindowFocus)
  window.removeEventListener('pageshow', handleWindowFocus)
  window.removeEventListener(LOCATION_UPDATED_EVENT, refreshDeliveryDistance)
})

watch(
  cartProducts,
  () => {
    rfqSuccessMessage.value = ''
    rfqErrorMessage.value = ''
    refreshDeliveryDistance()
  },
  { deep: true },
)

watch(
  rfqEmailPrefill,
  (nextEmail) => {
    if (!String(rfqEmail.value || '').trim()) {
      rfqEmail.value = nextEmail
    }
  },
  { immediate: true },
)

watch(
  customerAddresses,
  () => {
    refreshDeliveryDistance()
  },
  { deep: true },
)

watch(
  selectedDeliveryDate,
  (dateValue) => {
    if (dateValue) {
      isDeliveryDatePickerVisible.value = false
    }
  },
  { immediate: true },
)

watch(
  selectedRfqRequiredDate,
  (dateValue) => {
    if (!dateValue) {
      return
    }

    const minimumDate = getTodayDateValue()
    if (dateValue < minimumDate) {
      selectedRfqRequiredDate.value = minimumDate
      return
    }

    isRfqRequiredDatePickerVisible.value = false
  },
)
</script>

<template>
  <section class="bim-cart" @touchstart.passive="() => {}">
    <header class="bim-cart-titlebar">
      <div>
        <h1>Your Shopping Cart</h1>
        <p v-if="cartProducts.length" class="bim-cart-meta">
          {{ totalLines }} {{ totalLines === 1 ? 'product' : 'products' }} · {{ totalUnits }} {{ totalUnits === 1 ? 'item' : 'items' }}
        </p>
      </div>
      <button
        v-if="cartProducts.length"
        class="bim-cart-link"
        type="button"
        @click="$emit('continueShopping')"
      >
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6" /></svg>
        Continue Shopping
      </button>
    </header>

    <div v-if="cartProducts.length" class="bim-cart-grid">
      <div class="bim-cart-main">
        <section class="bim-cart-card bim-cart-items" aria-label="Cart items">
          <article
            v-for="item in cartProducts"
            :key="item.id"
            class="bim-cart-item"
          >
            <div class="bim-cart-item-main">
              <img class="bim-cart-item-image" :src="item.image" :alt="item.name" />
              <div class="bim-cart-item-info">
                <h3>{{ item.name }}</h3>
                <p v-if="item.size" class="bim-cart-item-size">{{ item.size }}</p>
                <div class="bim-cart-item-price">
                  <strong>{{ formatCurrency(item.price) }}</strong>
                  <s v-if="item.oldPrice && item.oldPrice > item.price">{{ formatCurrency(item.oldPrice) }}</s>
                  <span>/ unit</span>
                </div>
                <div class="bim-cart-item-links">
                  <span v-if="getItemLineSavings(item)" class="bim-cart-pill is-success">
                    Save {{ formatCurrency(getItemLineSavings(item)) }}
                  </span>
                  <button
                    class="bim-cart-remove"
                    type="button"
                    @click="removeCartItem(item.id)"
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" /></svg>
                    Remove
                  </button>
                </div>
              </div>
            </div>

            <div class="bim-cart-item-side">
              <div class="bim-cart-stepper" :aria-label="`${item.name} quantity`">
                <button
                  type="button"
                  :aria-label="item.quantity === 1 ? `Remove ${item.name}` : `Decrease ${item.name} quantity`"
                  @click="updateCartProductQuantity(item.id, item.quantity - 1)"
                >
                  <svg v-if="item.quantity === 1" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M6 7l1 13h10l1-13M9 7V4h6v3" /></svg>
                  <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14" /></svg>
                </button>
                <span :key="item.quantity">{{ item.quantity }}</span>
                <button
                  class="is-primary"
                  type="button"
                  :aria-label="`Increase ${item.name} quantity`"
                  @click="updateCartProductQuantity(item.id, item.quantity + 1)"
                >
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
                </button>
              </div>
              <strong class="bim-cart-item-total">{{ formatCurrency(getItemLineTotal(item)) }}</strong>
            </div>
          </article>
        </section>

        <section v-if="!isRfqCart" class="bim-cart-card bim-cart-section">
          <h2 class="bim-cart-heading">{{ isCustomerPickup ? 'Pickup Details' : 'Delivery Details' }}</h2>

          <div class="bim-cart-block">
            <p class="bim-cart-label">How would you like to receive your order?</p>
            <div class="bim-cart-methods" role="group" aria-label="Choose how you would like to receive your order">
              <button
                class="bim-cart-option"
                :class="{ 'is-selected': fulfillmentMode === 'delivery' }"
                type="button"
                :aria-pressed="fulfillmentMode === 'delivery'"
                @click="selectFulfillmentMode('delivery')"
              >
                <span class="bim-cart-option-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M2.5 5.5h11v10h-11zM13.5 9.5h4l3 3v3h-7z" /><circle cx="6.5" cy="17.5" r="1.8" /><circle cx="17" cy="17.5" r="1.8" /></svg>
                </span>
                <span class="bim-cart-option-copy">
                  <strong>Home Delivery</strong>
                  <small>{{ deliveryMethodSubtitle }}</small>
                </span>
                <span class="bim-cart-check" aria-hidden="true"></span>
              </button>
              <button
                class="bim-cart-option"
                :class="{ 'is-selected': fulfillmentMode === 'pickup' }"
                type="button"
                :aria-pressed="fulfillmentMode === 'pickup'"
                @click="selectFulfillmentMode('pickup')"
              >
                <span class="bim-cart-option-icon" aria-hidden="true">
                  <svg viewBox="0 0 24 24"><path d="M4 9.5 5.5 4h13L20 9.5M4 9.5h16M4 9.5v10h16v-10M9.5 19.5v-5h5v5" /></svg>
                </span>
                <span class="bim-cart-option-copy">
                  <strong>Customer Pickup</strong>
                  <small>Collect from the store · Free</small>
                </span>
                <span class="bim-cart-check" aria-hidden="true"></span>
              </button>
            </div>
          </div>

          <div class="bim-cart-block is-divided" aria-label="Delivery address">
            <div class="bim-cart-block-head">
              <p class="bim-cart-label">Delivery Address</p>
              <button
                class="bim-cart-ghost-button"
                type="button"
                @click="hasDeliveryAddress ? goToManageAddresses() : goToAddAddress()"
              >
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z" /><circle cx="12" cy="9.5" r="2.5" /></svg>
                {{ hasDeliveryAddress ? 'Change Address' : 'Add Address' }}
              </button>
            </div>

            <div v-if="selectedDeliveryAddress" class="bim-cart-info-card">
              <div class="bim-cart-info-copy">
                <div class="bim-cart-badges">
                  <span class="bim-cart-pill is-success">{{ selectedDeliveryAddress.label }}</span>
                  <span v-if="selectedDeliveryAddress.isDefault" class="bim-cart-pill is-outline">Default</span>
                </div>
                <p class="bim-cart-info-title">
                  {{ selectedDeliveryAddress.contactName }}<span v-if="selectedDeliveryAddress.phone"> · {{ selectedDeliveryAddress.phone }}</span>
                </p>
                <p v-if="selectedDeliveryAddressSummary" class="bim-cart-info-text">
                  {{ selectedDeliveryAddressSummary }}
                </p>
                <div v-if="isAddressExpanded" class="bim-cart-address-details">
                  <p v-if="selectedDeliveryAddress.apartmentOfficeName">
                    {{ selectedDeliveryAddress.label === 'Office' ? 'Office name' : 'Apartment name' }}:
                    {{ selectedDeliveryAddress.apartmentOfficeName }}
                  </p>
                  <p v-if="selectedDeliveryAddress.apartmentOfficeNo">
                    {{ selectedDeliveryAddress.label === 'Office' ? 'Office no' : 'Apartment no' }}:
                    {{ selectedDeliveryAddress.apartmentOfficeNo }}
                  </p>
                  <p v-if="selectedDeliveryAddress.building">Building / villa: {{ selectedDeliveryAddress.building }}</p>
                  <p v-if="selectedDeliveryAddress.street">Street: {{ selectedDeliveryAddress.street }}</p>
                  <p v-if="selectedDeliveryAddress.area">Area: {{ selectedDeliveryAddress.area }}</p>
                  <p v-if="selectedDeliveryAddress.landmark">Landmark: {{ selectedDeliveryAddress.landmark }}</p>
                  <p v-if="selectedDeliveryAddress.emirate">Emirate: {{ selectedDeliveryAddress.emirate }}</p>
                </div>
              </div>
              <button
                class="bim-cart-icon-button"
                type="button"
                :aria-label="isAddressExpanded ? 'Hide full address' : 'Show full address'"
                :aria-expanded="isAddressExpanded"
                @click="isAddressExpanded = !isAddressExpanded"
              >
                <svg :class="{ 'is-expanded': isAddressExpanded }" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10l5 5 5-5" /></svg>
              </button>
            </div>
            <p v-else class="bim-cart-empty-note">
              No saved delivery address found. Add one before checkout.
            </p>
          </div>

          <div
            v-if="isCustomerPickup && pickupLocations.length"
            class="bim-cart-block is-divided"
            aria-label="Pickup location"
          >
            <p class="bim-cart-label">Pickup Store Location</p>
            <div
              v-for="location in pickupLocations"
              :key="`${location.supplierName}-${location.supplierAddress}`"
              class="bim-cart-info-card"
            >
              <div class="bim-cart-info-copy">
                <p class="bim-cart-info-title">{{ location.supplierName }}</p>
                <p class="bim-cart-info-text">{{ location.supplierAddress }}</p>
              </div>
              <span class="bim-cart-info-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24"><path d="M4 9.5 5.5 4h13L20 9.5M4 9.5h16M4 9.5v10h16v-10M9.5 19.5v-5h5v5" /></svg>
              </span>
            </div>
          </div>

          <div class="bim-cart-block is-divided">
            <div class="bim-cart-block-head">
              <p class="bim-cart-label">{{ isCustomerPickup ? 'Pickup Date' : 'Delivery Date' }}{{ requiresDeliverySlot ? ' & Time' : '' }}</p>
              <span v-if="selectedDeliveryDate" class="bim-cart-estimate">
                <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></svg>
                {{ selectedDeliveryDateLabel }}<template v-if="effectiveDeliverySlot">, {{ effectiveDeliverySlot }}</template>
              </span>
            </div>

            <div class="bim-cart-dates" role="group" :aria-label="deliveryDatePrompt">
              <button
                v-for="option in quickDateOptions"
                :key="option.value"
                class="bim-cart-date"
                :class="{ 'is-selected': selectedDeliveryDate === option.value }"
                type="button"
                :aria-pressed="selectedDeliveryDate === option.value"
                @click="selectQuickDeliveryDate(option.value)"
              >
                <strong>{{ option.dayLabel }}</strong>
                <span>{{ option.dateLabel }}</span>
              </button>
              <div
                class="bim-cart-date is-other"
                :class="{ 'is-selected': isOtherDeliveryDateSelected }"
                role="button"
                tabindex="0"
                @click="openDeliveryDatePicker"
                @keydown.enter.prevent="openDeliveryDatePicker"
                @keydown.space.prevent="openDeliveryDatePicker"
              >
                <strong>{{ isOtherDeliveryDateSelected ? 'Other' : 'Other date' }}</strong>
                <span>{{ isOtherDeliveryDateSelected ? quickDateLabel(selectedDeliveryDate) : 'Pick a date' }}</span>
                <input
                  id="cart-delivery-date"
                  ref="deliveryDateInput"
                  v-model="selectedDeliveryDate"
                  class="bim-cart-date-input"
                  type="date"
                  :min="deliveryDateMin"
                  :max="deliveryDateMax"
                  :aria-label="deliveryDatePrompt"
                  @click.stop
                />
              </div>
            </div>

            <template v-if="requiresDeliverySlot">
              <span class="bim-cart-sublabel">Available time slots</span>
              <div class="bim-cart-slots" role="group" :aria-label="orderSlotTitle">
                <button
                  v-for="slot in deliverySlots"
                  :key="slot"
                  class="bim-cart-slot"
                  :class="{ 'is-selected': selectedDeliverySlot === slot }"
                  type="button"
                  :aria-pressed="selectedDeliverySlot === slot"
                  @click="selectDeliverySlot(slot)"
                >
                  <strong>{{ slot }}</strong>
                  <span class="bim-cart-check" aria-hidden="true"></span>
                </button>
              </div>
              <p v-if="!selectedDeliverySlot" class="bim-cart-empty-note">
                Select a {{ isCustomerPickup ? 'pickup' : 'delivery' }} slot to continue.
              </p>
            </template>
          </div>
        </section>

        <section v-if="isRfqCart" class="bim-cart-card bim-cart-section">
          <h2 class="bim-cart-heading">Quotation Details</h2>
          <div class="bim-cart-block">
            <p class="bim-cart-label">Required Date</p>
            <div
              class="bim-cart-date is-other is-wide"
              :class="{ 'is-selected': selectedRfqRequiredDate }"
              role="button"
              tabindex="0"
              @click="openRfqRequiredDatePicker"
              @keydown.enter.prevent="openRfqRequiredDatePicker"
              @keydown.space.prevent="openRfqRequiredDatePicker"
            >
              <strong>{{ selectedRfqRequiredDateLabel || rfqRequiredDatePrompt }}</strong>
              <span>{{ selectedRfqRequiredDate ? 'Change' : 'Choose' }}</span>
              <input
                id="cart-rfq-required-date"
                ref="rfqRequiredDateInput"
                v-model="selectedRfqRequiredDate"
                class="bim-cart-date-input"
                type="date"
                :min="getTodayDateValue()"
                aria-label="Required date"
                @click.stop
              />
            </div>
          </div>
        </section>

        <ItemSuggestions :item-codes="cartSuggestionItemCodes" />
      </div>

      <aside class="bim-cart-aside" aria-label="Order summary">
        <section class="bim-cart-card bim-cart-summary">
          <h2 class="bim-cart-heading">{{ isRfqCart ? 'Quotation Summary' : 'Order Summary' }}</h2>

          <div class="bim-cart-rows">
            <div class="bim-cart-row">
              <span>Subtotal</span>
              <strong>{{ formatCurrency(itemsTotal) }}</strong>
            </div>
            <div v-if="itemSavings" class="bim-cart-row is-saving">
              <span>Product savings</span>
              <strong>-{{ formatCurrency(itemSavings) }}</strong>
            </div>
            <div v-if="!isRfqCart" class="bim-cart-row">
              <span>Delivery charge</span>
              <strong>{{ isDeliveryDistanceLoading ? 'Calculating...' : (deliveryFee ? formatCurrency(deliveryFee) : 'FREE') }}</strong>
            </div>
          </div>

          <div class="bim-cart-grand">
            <span>{{ isRfqCart ? 'Estimated Total' : 'Grand Total' }}</span>
            <strong>{{ formatCurrency(isRfqCart ? itemsTotal : payableTotal) }}</strong>
          </div>

          <div v-if="checkoutError" ref="checkoutMessageRef" class="bim-cart-alert">
            <p>{{ checkoutError }}</p>
            <button
              v-if="isAddressRequired"
              class="bim-cart-ghost-button"
              type="button"
              @click="goToAddAddress"
            >
              Add Address
            </button>
          </div>
          <p v-if="rfqSuccessMessage" class="bim-cart-alert is-success">{{ rfqSuccessMessage }}</p>
          <p v-if="rfqErrorMessage" class="bim-cart-alert">{{ rfqErrorMessage }}</p>

          <div v-if="isRfqCart" class="bim-cart-actions is-rfq">
            <label class="bim-cart-label" for="cart-rfq-email">Email</label>
            <input
              id="cart-rfq-email"
              v-model="rfqEmail"
              class="bim-cart-input"
              type="email"
              autocomplete="email"
              placeholder="name@example.com"
              required
            />
            <button
              class="bim-cart-primary"
              type="button"
              :disabled="isSubmittingRfq || !isAuthReady"
              @click="submitCartRequestForQuotation"
            >
              {{ canCheckout ? (isSubmittingRfq ? 'Submitting...' : 'Request for Quotation') : checkoutButtonLabel }}
            </button>
          </div>
          <div v-else class="bim-cart-actions" :class="{ 'is-single': !canCheckout }">
            <div class="bim-cart-mobile-total">
              <span>Grand Total</span>
              <strong>{{ formatCurrency(payableTotal) }}</strong>
            </div>
            <button
              class="bim-cart-primary"
              type="button"
              :disabled="isStartingCheckout || !isAuthReady"
              @click="startStripeCheckout"
            >
              <svg v-if="canCheckout" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10.5" width="14" height="9.5" rx="2" /><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" /></svg>
              {{ canCheckout ? (isStartingCheckout ? 'Paying...' : 'Pay Now') : checkoutButtonLabel }}
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg>
            </button>
            <button
              v-if="canCheckout"
              class="bim-cart-secondary"
              type="button"
              :disabled="isPlacingCodOrder || !isAuthReady"
              @click="placeCashOnDeliveryOrder"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2.5" y="6" width="19" height="12" rx="2" /><circle cx="12" cy="12" r="2.5" /><path d="M6 9.5v5M18 9.5v5" /></svg>
              {{ isPlacingCodOrder ? 'Placing order...' : 'Cash on Delivery' }}
            </button>
          </div>

          <p class="bim-cart-trust">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l7.5 3v5.5c0 4.5-3.2 8.3-7.5 9.5-4.3-1.2-7.5-5-7.5-9.5V6z" /><path d="M8.5 12l2.5 2.5 4.5-4.5" /></svg>
            Secure checkout · Your order is in safe hands.
          </p>
        </section>

        <section class="bim-cart-card bim-cart-policy" aria-label="Cancellation policy">
          <h3>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l7.5 3v5.5c0 4.5-3.2 8.3-7.5 9.5-4.3-1.2-7.5-5-7.5-9.5V6z" /></svg>
            Delivery &amp; Cancellation Policy
          </h3>
          <p>
            Orders cannot be cancelled once packed for delivery. In case of unexpected
            delays, a refund will be provided, if applicable.
          </p>
        </section>
      </aside>
    </div>

    <section v-else class="bim-cart-card bim-cart-empty">
      <span class="bim-cart-empty-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24"><path d="M5 8h14l-1.2 11.2a2 2 0 0 1-2 1.8H8.2a2 2 0 0 1-2-1.8zM9 8V6.5a3 3 0 0 1 6 0V8" /></svg>
      </span>
      <h2>Your cart is empty</h2>
      <p>
        Looks like you haven't added anything yet. Browse nearby market items,
        add what you need, and come back here for a quick checkout.
      </p>
      <div class="bim-cart-empty-actions">
        <button class="bim-cart-primary" type="button" @click="$emit('continueShopping')">
          Start Shopping
        </button>
        <button
          v-if="!currentUser"
          class="bim-cart-secondary"
          type="button"
          @click="$emit('login')"
        >
          Sign in
        </button>
      </div>
    </section>
  </section>
</template>
