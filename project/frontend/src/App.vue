<template>
  <router-view v-slot="{ Component }">
    <transition name="page" appear>
      <component :is="Component" />
    </transition>
  </router-view>
</template>
