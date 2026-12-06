<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
/**
 * 通用右侧抽屉（基于原生 <dialog>.showModal()，位于 Top Layer）
 *
 * 用法：
 *   <Drawer :open="open" icon="📊" title="标题" @close="open = false">
 *     抽屉内容（slot）
 *   </Drawer>
 *
 * 交互契约：原生 <dialog> 模态模式自动提供 Top Layer、外部页面 inert、
 * 焦点限制、Esc / 移动端返回手势关闭及焦点归还；closedby="any" 提供点击遮罩关闭，
 * 并在尚不支持 closedby 的浏览器中通过指针坐标判定提供回退。
 */
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue';

const props = defineProps({
  open: { type: Boolean, default: false },
  icon: { type: String, default: '◇' },
  title: { type: String, default: '' },
  bodyClass: { type: String, default: '' },
});
const emit = defineEmits(['close']);

const dialogRef = ref(null);
const titleId = `drawer-title-${useId()}`;
let pressedOutside = false;

function isOutsideDialog(e, dialog) {
  const r = dialog.getBoundingClientRect();
  return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
}

function onPointerDown(e) {
  if ('closedBy' in HTMLDialogElement.prototype) return;
  const dialog = dialogRef.value;
  pressedOutside = dialog ? isOutsideDialog(e, dialog) : false;
}

function onPointerUp(e) {
  if ('closedBy' in HTMLDialogElement.prototype) return;
  const dialog = dialogRef.value;
  if (pressedOutside && dialog && isOutsideDialog(e, dialog)) {
    emit('close');
  }
  pressedOutside = false;
}

function onCancel(e) {
  // 由父组件统一通过 open prop 控制关闭，保持单向数据流
  e.preventDefault();
  emit('close');
}

function onNativeClose() {
  // 原生 closedby="any" 点击遮罩关闭时同步通知父组件
  if (props.open) emit('close');
}

function syncDialog(open) {
  const el = dialogRef.value;
  if (!el) return;
  if (open) {
    if (!el.open) {
      if (typeof el.showModal === 'function') {
        el.showModal();
      } else {
        el.setAttribute('open', '');
      }
    }
  } else if (el.open) {
    if (typeof el.close === 'function') {
      el.close();
    } else {
      el.removeAttribute('open');
    }
  }
}

watch(
  () => props.open,
  async (open) => {
    await nextTick();
    syncDialog(open);
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  syncDialog(false);
});
</script>

<template>
  <dialog
    ref="dialogRef"
    class="drawer-dialog"
    closedby="any"
    :aria-labelledby="title ? titleId : undefined"
    :aria-label="title ? undefined : '对话框'"
    @cancel="onCancel"
    @close="onNativeClose"
    @pointerdown="onPointerDown"
    @pointerup="onPointerUp"
  >
    <div v-if="open" class="drawer-panel">
      <div class="drawer-header">
        <h1 :id="titleId" class="drawer-title">
          <span aria-hidden="true">{{ icon }}</span>
          <span>{{ title }}</span>
        </h1>
        <button
          type="button"
          class="drawer-close"
          aria-label="关闭对话框"
          autofocus
          @click="emit('close')"
        >
          ✕
        </button>
      </div>
      <div class="drawer-body" :class="bodyClass">
        <slot />
      </div>
    </div>
  </dialog>
</template>

<style scoped>
.drawer-dialog {
  margin: 0 0 0 auto;
  padding: 0;
  width: min(90vw, 900px);
  max-width: none;
  height: 100vh;
  height: 100dvh;
  max-height: none;
  border: none;
  border-left: 1px solid var(--border-color);
  background: var(--bg-primary);
  color: var(--text-primary);
  box-shadow: -4px 0 24px rgba(0, 0, 0, 0.4);
  overflow: hidden;
  transform: translateX(0);
  opacity: 1;
  transition:
    transform 0.25s ease,
    opacity 0.25s ease,
    overlay 0.25s allow-discrete,
    display 0.25s allow-discrete;
}

.drawer-dialog[open] {
  display: flex;
  flex-direction: column;
}

.drawer-dialog:modal {
  overscroll-behavior: contain;
}

.drawer-dialog::backdrop {
  background: rgba(0, 0, 0, 0.6);
  overflow: hidden;
  overscroll-behavior: contain;
  transition:
    background-color 0.25s ease,
    overlay 0.25s allow-discrete,
    display 0.25s allow-discrete;
}

@starting-style {
  .drawer-dialog[open] {
    transform: translateX(100%);
    opacity: 0;
  }
  .drawer-dialog[open]::backdrop {
    background: rgba(0, 0, 0, 0);
  }
}

.drawer-panel {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  min-height: 0;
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
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}

.drawer-close {
  position: relative;
  width: 32px;
  height: 32px;
  border: 1px solid var(--border-control);
  border-radius: 8px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 16px;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition:
    color 0.2s,
    border-color 0.2s,
    background-color 0.2s;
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

@media (prefers-reduced-motion: reduce) {
  .drawer-dialog,
  .drawer-dialog::backdrop,
  .drawer-close {
    transition: none;
  }
}
</style>
