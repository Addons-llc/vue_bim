<script setup>
import { computed, ref } from 'vue'

// Shown only when the store has real reviews: no default rating is ever displayed.
const props = defineProps({
  reviews: { type: Array, default: () => [] },
  storeName: { type: String, required: true },
})

const PREVIEW_COUNT = 4
const isShowingAll = ref(false)

const ratedReviews = computed(() => props.reviews.filter((review) => review.rating > 0))
const average = computed(() => {
  const ratings = ratedReviews.value.map((review) => review.rating)
  return ratings.length ? ratings.reduce((total, rating) => total + rating, 0) / ratings.length : 0
})
const distribution = computed(() => [5, 4, 3, 2, 1].map((star) => {
  const count = ratedReviews.value.filter((review) => review.rating === star).length
  return { star, count, percent: ratedReviews.value.length ? (count / ratedReviews.value.length) * 100 : 0 }
}))
const visibleReviews = computed(() =>
  isShowingAll.value ? props.reviews : props.reviews.slice(0, PREVIEW_COUNT),
)

function initials(name) {
  return String(name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part.charAt(0).toUpperCase()).join('')
}
</script>

<template>
  <section v-if="reviews.length" id="sfp-reviews" class="sfp-section" aria-labelledby="sfp-reviews-title">
    <div class="sfp-section-head">
      <div>
        <p class="sfp-eyebrow">What customers say</p>
        <h2 id="sfp-reviews-title">Customer Reviews</h2>
      </div>
    </div>

    <div class="sfp-reviews">
      <div v-if="ratedReviews.length" class="sfp-rating-summary">
        <p class="sfp-rating-score"><strong>{{ average.toFixed(1) }}</strong> <span>out of 5</span></p>
        <div class="sfp-stars" role="img" :aria-label="`${average.toFixed(1)} out of 5 stars`">
          <svg
            v-for="star in 5"
            :key="star"
            viewBox="0 0 24 24"
            :class="{ 'is-filled': star <= Math.round(average) }"
            aria-hidden="true"
          >
            <path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z" />
          </svg>
        </div>
        <p class="sfp-muted">{{ reviews.length }} {{ reviews.length === 1 ? 'review' : 'reviews' }} of {{ storeName }}</p>
        <ul class="sfp-distribution">
          <li v-for="row in distribution" :key="row.star">
            <span>{{ row.star }} star</span>
            <span class="sfp-bar" aria-hidden="true"><span :style="{ width: `${row.percent}%` }" /></span>
            <span>{{ row.count }}</span>
          </li>
        </ul>
      </div>

      <div class="sfp-review-list">
        <article v-for="review in visibleReviews" :key="review.id" class="sfp-review">
          <div class="sfp-review-head">
            <span class="sfp-avatar" aria-hidden="true">{{ initials(review.customerName) }}</span>
            <h3>{{ review.customerName }}</h3>
          </div>
          <div
            v-if="review.rating"
            class="sfp-stars is-small"
            role="img"
            :aria-label="`${review.rating} out of 5 stars`"
          >
            <svg
              v-for="star in 5"
              :key="star"
              viewBox="0 0 24 24"
              :class="{ 'is-filled': star <= review.rating }"
              aria-hidden="true"
            >
              <path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z" />
            </svg>
          </div>
          <p v-if="review.description">{{ review.description }}</p>
        </article>
        <button
          v-if="reviews.length > PREVIEW_COUNT"
          class="sfp-btn is-outline"
          type="button"
          @click="isShowingAll = !isShowingAll"
        >
          {{ isShowingAll ? 'Show fewer reviews' : `Show all ${reviews.length} reviews` }}
        </button>
      </div>
    </div>
  </section>
</template>
