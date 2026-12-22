<script setup>
// Photo: Iñigo De la Maza on Unsplash (Unsplash License), unsplash.com/photos/s285sDw5Ikc
import producePhoto from '../../assets/images/signin-fresh-produce.jpg'

// Left half of the sign-in screens on desktop and laptop widths (>= 1024px).
// Hidden on smaller screens, where the compact .signin-hero header is shown instead.
const appBase = import.meta.env.BASE_URL
</script>

<template>
  <section class="auth-brand-panel" aria-label="Buy In Minutes overview">
    <div class="auth-brand-top">
      <a class="auth-brand-mark" :href="appBase" aria-label="Buy In Minutes home">
        <img :src="`${appBase}bim.jpeg`" alt="" />
        <span>Buy In Minutes</span>
      </a>
      <span class="auth-brand-chip">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z" /><circle cx="12" cy="9.5" r="2.5" /></svg>
        UAE
      </span>
    </div>

    <div class="auth-brand-hero">
      <h2>Groceries and essentials, delivered in minutes.</h2>
      <p>
        Fresh vegetables, fruits, grocery, meat, and fish delivered quickly
        from nearby trusted stores.
      </p>
      <div class="auth-brand-image">
        <img :src="producePhoto" alt="Baskets of fresh broccoli, carrots, beans, courgettes and tomatoes" />
      </div>
      <ul class="auth-brand-perks">
        <li>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13 2 4 14h7l-1 8 9-12h-7z" /></svg>
          <strong>Fast delivery</strong>
          <span>Straight to your door</span>
        </li>
        <li>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9.5 5.5 4h13L20 9.5M4 9.5h16M4 9.5v10h16v-10M9.5 19.5v-5h5v5" /></svg>
          <strong>Trusted stores</strong>
          <span>Local shops near you</span>
        </li>
        <li>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l7.5 3v5.5c0 4.5-3.2 8.3-7.5 9.5-4.3-1.2-7.5-5-7.5-9.5V6z" /><path d="M8.5 12l2.5 2.5 4.5-4.5" /></svg>
          <strong>Secure checkout</strong>
          <span>Protected payments</span>
        </li>
      </ul>
    </div>

    <p class="auth-brand-foot">Shop from nearby markets, restaurants and stores across the UAE.</p>
  </section>
</template>
