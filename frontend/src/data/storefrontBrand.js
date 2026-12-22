import { ref } from 'vue'

// The store whose page is open (SupplierDetailsPage). While it is set, the site header shows
// that store's logo in place of the Buy In Minutes mark.
export const storefrontBrand = ref(null)

export function setStorefrontBrand(brand) {
  storefrontBrand.value = brand?.logo ? { logo: brand.logo, name: brand.name || '', path: brand.path || '' } : null
}

export function clearStorefrontBrand() {
  storefrontBrand.value = null
}
