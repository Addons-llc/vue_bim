// Google's keyless embed needs a place to search for: share links (maps.app.goo.gl) and normal
// Maps pages refuse to load inside a frame.
// Google's own ID for the listing in the link (its "cid"), which pins exactly that business.
// Place links carry it as 0x…:0x…; directions links pack it into `geocode`, where the last
// entry is the destination: 0x29 + 8 bytes, then 0x31 + the 8 bytes of the cid, little-endian.
function listingIdFromUrl(url) {
  try {
    const { searchParams, href } = new URL(url)
    const cid = searchParams.get('cid')
    if (/^\d+$/.test(cid || '')) return cid

    const hex = decodeURIComponent(href).match(/0x[0-9a-f]+:(0x[0-9a-f]+)/i)
    if (hex) return BigInt(hex[1]).toString()

    const geocode = (searchParams.get('geocode') || '').split(';').pop()
    const bytes = Uint8Array.from(atob(geocode.replace(/-/g, '+').replace(/_/g, '/')), (char) => char.charCodeAt(0))
    if (bytes.length < 18 || bytes[0] !== 0x29 || bytes[9] !== 0x31) return ''
    return new DataView(bytes.buffer).getBigUint64(10, true).toString()
  } catch {
    return ''
  }
}

function placeFromUrl(url) {
  try {
    const { pathname, searchParams, href } = new URL(url)
    const pin = href.match(/!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)/)
    if (pin) return `${pin[1]},${pin[2]}`

    const place = pathname.match(/\/maps\/(?:place|search)\/([^/@]+)/)
    if (place) return decodeURIComponent(place[1].replace(/\+/g, ' '))

    const centre = pathname.match(/@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)/)
    if (centre) return `${centre[1]},${centre[2]}`

    return searchParams.get('q') || searchParams.get('query') || ''
  } catch {
    return ''
  }
}

function destinationFromUrl(url) {
  try {
    const { searchParams } = new URL(url)
    return searchParams.get('daddr') || searchParams.get('destination') || ''
  } catch {
    return ''
  }
}

// The exact listing or place in the link, else the written address, else the link's directions target.
export function mapEmbedUrl(url, address = '') {
  if (!url) return ''

  const listingId = listingIdFromUrl(url)
  if (listingId) return `https://www.google.com/maps?cid=${listingId}&z=16&output=embed`

  const place = placeFromUrl(url) || String(address).replace(/\s+/g, ' ').trim() || destinationFromUrl(url)
  return place ? `https://www.google.com/maps?q=${encodeURIComponent(place)}&z=16&output=embed` : ''
}
