// No selling price has been set, so the product can be viewed but not ordered (checkout rejects
// it too). Quote-only products are priced through a quotation, and a kit can be priced into
// another kit, so neither counts.
export function isPriceMissing(product) {
  return Boolean(product)
    && product.customRfqOnly !== true
    && !product.isBundle
    && !(Number(product.price) > 0)
}
