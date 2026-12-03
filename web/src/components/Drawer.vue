<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
/**
 * 通用右侧抽屉（Teleport 到 body）
 *
 * 用法：
 *   <Drawer :open="open" icon="📊" title="标题" @close="open = false">
 *     抽屉内容（slot）
 *   </Drawer>
 *
 * 交互契约：role=dialog + aria-modal；打开时锁定背景滚动并把焦点移入，
 * Tab/Shift+Tab 在内部循环，Esc 关闭，关闭后焦点归还之前的触发元素。
 */
import { nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';

const props = defineProps({
  open: { type: Boolean, default: false },
  icon: { type: String, default: '◇' },
  title: { type: String, default: '' },
  bodyClass: { type: String, default: '' },
});
const emit = defineEmits(['close']);

const panelRef = ref(null);
const titleId = `drawer-title-${useId()}`;
let previousFocus = null;
let previousBodyOverflow = '';
let backgroundLocked = false;

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), ' +
  'textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function lockBackground() {
  if (backgroundLocked) return;
  previousFocus = document.activeElement;
  previousBodyOverflow = document.body.style.overflow;
  document.body.style.overflow = 'hidden';
  backgroundLocked = true;
}

function unlockBackground() {
  if (!backgroundLocked) return;
  document.body.style.overflow = previousBodyOverflow;
  backgroundLocked = false;
  const target = previousFocus;
  previousFocus = null;
  // 仅在原元素仍留在文档中时归还，避免触发器已卸载导致异常
  if (target?.isConnected) nextTick(() => target.focus?.());
}

function onDocumentKeydown(e) {
  if (!props.open || !panelRef.value) return;
  if (e.key === 'Escape') {
    e.preventDefault();
    e.stopPropagation();
    emit('close');
    return;
  }
  if (e.key !== 'Tab') return;

  const panel = panelRef.value;
  const focusable = [...panel.querySelectorAll(FOCUSABLE)].filter(
    (el) => !el.hasAttribute('disabled') && el.getAttribute('aria-hidden') !== 'true',
  );
  if (!focusable.length) {
    e.preventDefault();
    panel.focus();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const active = document.activeElement;
  if (e.shiftKey && (active === first || !panel.contains(active))) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && (active === last || !panel.contains(active))) {
    e.preventDefault();
    first.focus();
  }
}

watch(
  () => props.open,
  async (open) => {
    if (open) {
      lockBackground();
      await nextTick();
      // 焦点先落在带标题的 dialog 容器，读屏能立即播报上下文
      panelRef.value?.focus();
    } else {
      unlockBackground();
    }
  },
  { immediate: true },
);

onMounted(() => document.addEventListener('keydown', onDocumentKeydown));
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onDocumentKeydown);
  unlockBackground();
});
</script>

<template>
  <Teleport to="body">
    <transition name="drawer">
      <div v-if="open" class="drawer-overlay" @click.self="emit('close')">
        <div
          ref="panelRef"
          class="drawer-panel"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="title ? titleId : undefined"
          :aria-label="title ? undefined : '对话框'"
          tabindex="-1"
        >
          <div class="drawer-header">
            <div :id="titleId" class="drawer-title">
              <span aria-hidden="true">{{ icon }}</span>
              <span>{{ title }}</span>
            </div>
            <button
              type="button"
              class="drawer-close"
              aria-label="关闭对话框"
              @click="emit('close')"
            >
              ✕
            </button>
          </div>
          <div class="drawer-body" :class="bodyClass">
            <slot />
          </div>
        </div>
      </div>
    </transition>
  </Teleport>
</template>

<style scoped>
.drawer-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.6);
  z-index: 1000;
  display: flex;
  justify-content: flex-end;
}
.drawer-panel {
  width: min(90vw, 900px);
  height: 100%;
  background: var(--bg-primary);
  border-left: 1px solid var(--border-color);
  display: flex;
  flex-direction: column;
  box-shadow: -4px 0 24px rgba(0, 0, 0, 0.4);
  outline: none;
}
.drawer-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
  border-bottom: 1px solid var(--border-color);
  flex-shrink: 0;
}
.drawer-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}
.drawer-close {
  position: relative;
  width: 32px;
  height: 32px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 16px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.2s;
  font-family: inherit;
}
.drawer-close::before {
  content: '';
  position: absolute;
  inset: -6px; /* 视觉仍为 32px，透明命中区扩至 44px */
}

.drawer-close:hover {
  color: var(--text-primary);
  border-color: var(--border-active);
  background: rgba(255, 255, 255, 0.05);
}
.drawer-body {
  flex: 1;
  overflow: hidden;
}
.config-drawer-body {
  overflow-y: auto;
  padding: 20px;
}

/* 抽屉过渡动画 */
.drawer-enter-active,
.drawer-leave-active {
  transition: opacity 0.25s ease;
}
.drawer-enter-active .drawer-panel,
.drawer-leave-active .drawer-panel {
  transition: transform 0.25s ease;
}
.drawer-enter-from,
.drawer-leave-to {
  opacity: 0;
}
.drawer-enter-from .drawer-panel {
  transform: translateX(100%);
}
.drawer-leave-to .drawer-panel {
  transform: translateX(100%);
}

@media (prefers-reduced-motion: reduce) {
  .drawer-enter-active,
  .drawer-leave-active,
  .drawer-enter-active .drawer-panel,
  .drawer-leave-active .drawer-panel,
  .drawer-close {
    transition: none;
  }
}
</style>
