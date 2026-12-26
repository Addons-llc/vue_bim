// Welcome message over a store's banner photo, by Supplier ID. Only for stores whose banner is a
// plain photo with free space on the right: many banners already have text drawn into them.
// The sentence under the headline is the store's own description.
const STORE_BANNER_COPY = {
  'Bolo Shopping': {
    headline: 'Wear your celebration',
    buttonLabel: 'Shop now',
  },
}

export function getStoreBannerCopy(store) {
  const copy = STORE_BANNER_COPY[store?.supplier || store?.id]
  return copy ? { ...copy, label: `Welcome to ${store.name}`, text: store.description || '' } : null
}
