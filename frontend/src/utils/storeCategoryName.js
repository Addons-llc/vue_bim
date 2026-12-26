// A store's groups carry its name in front ("Bolo - Hoodies"); on its own page that is noise.
export function storeCategoryName(name) {
  const text = String(name || '').trim()
  return text.split(' - ').pop().trim() || text
}
