<script setup>
// Fixed promise band at the bottom of the store page, just above the site footer.
const items = [
  { key: 'shopping', title: 'Easy shopping', text: 'Simple product discovery and checkout' },
  { key: 'delivery', title: 'Reliable delivery', text: 'Clear delivery information at checkout' },
  { key: 'payments', title: 'Secure payments', text: 'Trusted payment options' },
  { key: 'help', title: 'Need help?', text: 'Support when you need it' },
]
</script>

<template>
  <section class="sfp-service" aria-label="Why shop with Buy In Minutes">
    <ul class="sfp-service-list">
      <li v-for="item in items" :key="item.key" class="sfp-service-item">
        <span class="sfp-service-icon" aria-hidden="true">
          <svg v-if="item.key === 'shopping'" viewBox="0 0 24 24">
            <path d="M6 8h12l-1 12H7L6 8Z" /><path d="M9 8V7a3 3 0 0 1 6 0v1" /><path d="m9.5 14 1.8 1.8 3.2-3.3" />
          </svg>
          <svg v-else-if="item.key === 'delivery'" viewBox="0 0 24 24">
            <path d="M3 7h11v9H3zM14 10h4l3 3v3h-7" /><circle cx="7" cy="17.5" r="1.8" /><circle cx="17" cy="17.5" r="1.8" />
          </svg>
          <svg v-else-if="item.key === 'payments'" viewBox="0 0 24 24">
            <path d="M12 3 5 6v5c0 4.5 3 8.3 7 10 4-1.7 7-5.5 7-10V6l-7-3Z" /><path d="m9 12 2 2 4-4" />
          </svg>
          <svg v-else viewBox="0 0 24 24">
            <path d="M20 11.5a8 8 0 0 1-11.7 7.1L4 20l1.4-4.1A8 8 0 1 1 20 11.5Z" /><path d="M8.5 11.5h.01M12 11.5h.01M15.5 11.5h.01" />
          </svg>
        </span>
        <div>
          <h3>{{ item.title }}</h3>
          <p>{{ item.text }}</p>
        </div>
      </li>
    </ul>
  </section>
</template>
