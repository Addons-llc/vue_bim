import { ref, shallowRef } from 'vue'

// The store whose page is open (SupplierDetailsPage). While it is set, the site header shows
// that store's logo in place of the Buy In Minutes mark.
export const storefrontBrand = ref(null)

// The same store's full public profile, for the site footer. Kept apart from the brand above
// because that one stays empty for a store without a logo.
export const storefrontProfile = shallowRef(null)

export function setStorefrontBrand(brand) {
  storefrontBrand.value = brand?.logo ? { logo: brand.logo, name: brand.name || '', path: brand.path || '' } : null
}

export function setStorefrontProfile(store) {
  storefrontProfile.value = store || null
}

export function clearStorefrontBrand() {
  storefrontProfile.value = null
  storefrontBrand.value = null
}
