<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<!--
  自定义下拉选择，替代原生 <select>。

  为什么不用原生的：原生下拉在暗色主题下由操作系统绘制，Windows 上是白底、
  macOS 上会跟随系统外观但与页面配色不一致，Linux 各发行版差异更大；展开面板
  的字号/行高也不受页面控制。这里用按钮 + 绝对定位面板，样式与页面完全一致。

  可访问性：触发器使用 combobox 语义，焦点始终留在触发器上，通过
  aria-activedescendant 指向高亮项；支持 ↑↓ 移动、Enter/Space 选择、
  Esc 关闭并归还焦点、Tab 正常离开、点击外部关闭。空选项安全无操作。
-->
<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue';

const props = defineProps({
  modelValue: { type: [String, Number, Boolean], default: '' },
  // 支持 ['a','b'] 或 [{ value, label }]
  options: { type: Array, default: () => [] },
  placeholder: { type: String, default: '请选择' },
  disabled: { type: Boolean, default: false },
  ariaLabel: { type: String, default: '' },
});

const emit = defineEmits(['update:modelValue', 'change']);

const rootRef = ref(null);
const triggerRef = ref(null);
const open = ref(false);
const hoverIndex = ref(-1);
const instanceId = useId();
const listboxId = `as-listbox-${instanceId}`;
const optionId = (index) => `as-option-${instanceId}-${index}`;

const normalized = computed(() =>
  props.options.map((opt) =>
    typeof opt === 'object' && opt !== null
      ? { value: opt.value, label: opt.label ?? String(opt.value) }
      : { value: opt, label: String(opt) },
  ),
);

const selectedLabel = computed(() => {
  const hit = normalized.value.find((o) => o.value === props.modelValue);
  return hit ? hit.label : '';
});

function close(restoreFocus = true) {
  if (!open.value) return;
  open.value = false;
  // 点击外部或 Tab 离开时不抢焦点；Esc/选中/再次点击触发器时归还焦点
  if (restoreFocus) nextTick(() => triggerRef.value?.focus());
}

function toggle() {
  if (props.disabled) return;
  if (open.value) {
    close();
    return;
  }
  open.value = true;
  // 焦点留在触发器：键盘事件不会随焦点跑进面板而失效
  const idx = normalized.value.findIndex((o) => o.value === props.modelValue);
  hoverIndex.value = normalized.value.length ? (idx >= 0 ? idx : 0) : -1;
}

function pick(opt) {
  if (!opt) return; // 空选项时 Enter/Space 不应访问 undefined
  if (opt.value !== props.modelValue) {
    emit('update:modelValue', opt.value);
    emit('change', opt.value);
  }
  close();
}

function move(step) {
  if (!normalized.value.length) return;
  const next = (hoverIndex.value + step + normalized.value.length) % normalized.value.length;
  hoverIndex.value = next;
}

function onTriggerKeydown(e) {
  if (props.disabled) return;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault();
    if (!open.value) {
      toggle();
      return;
    }
    move(e.key === 'ArrowDown' ? 1 : -1);
  } else if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault();
    if (!open.value) {
      toggle();
    } else if (hoverIndex.value >= 0) {
      pick(normalized.value[hoverIndex.value]);
    }
  } else if (e.key === 'Escape') {
    if (open.value) e.preventDefault();
    close();
  } else if (e.key === 'Tab') {
    close(false); // 不归还焦点，让 Tab 按正常顺序离开
  }
}

function onDocClick(e) {
  if (open.value && rootRef.value && !rootRef.value.contains(e.target)) close(false);
}

// 高亮变化时把目标滚入可视区；jsdom 没有布局，可选链调用即可
watch(hoverIndex, async (index) => {
  if (!open.value || index < 0) return;
  await nextTick();
  const option = document.getElementById(optionId(index));
  option?.scrollIntoView?.({ block: 'nearest' });
});

// 值被外部改动（如切换预设回填）时，高亮跟随
watch(
  () => props.modelValue,
  () => {
    const idx = normalized.value.findIndex((o) => o.value === props.modelValue);
    if (idx >= 0) hoverIndex.value = idx;
  },
);

onMounted(() => document.addEventListener('mousedown', onDocClick));
onBeforeUnmount(() => document.removeEventListener('mousedown', onDocClick));
</script>

<template>
  <div ref="rootRef" class="app-select" :class="{ 'is-open': open, 'is-disabled': disabled }">
    <button
      ref="triggerRef"
      type="button"
      class="as-trigger"
      role="combobox"
      :disabled="disabled"
      :aria-expanded="open"
      :aria-controls="listboxId"
      :aria-activedescendant="open && hoverIndex >= 0 ? optionId(hoverIndex) : undefined"
      :aria-label="ariaLabel || placeholder"
      aria-haspopup="listbox"
      @click="toggle"
      @keydown="onTriggerKeydown"
    >
      <span class="as-value" :class="{ 'is-placeholder': !selectedLabel }">
        {{ selectedLabel || placeholder }}
      </span>
      <span class="as-caret" aria-hidden="true">▾</span>
    </button>

    <transition name="as-pop">
      <ul v-if="open" :id="listboxId" class="as-panel" role="listbox" tabindex="-1">
        <li
          v-for="(opt, i) in normalized"
          :id="optionId(i)"
          :key="String(opt.value)"
          class="as-option"
          :class="{ 'is-selected': opt.value === modelValue, 'is-hover': i === hoverIndex }"
          role="option"
          :aria-selected="opt.value === modelValue"
          @mouseenter="hoverIndex = i"
          @click="pick(opt)"
        >
          <span class="as-option-label">{{ opt.label }}</span>
          <span v-if="opt.value === modelValue" class="as-option-check" aria-hidden="true">✓</span>
        </li>
        <li v-if="!normalized.length" class="as-empty">无可选项</li>
      </ul>
    </transition>
  </div>
</template>

<style scoped>
.app-select {
  position: relative;
  min-width: 0;
}

.as-trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  padding: 11px 14px;
  background: rgba(15, 23, 42, 0.6);
  border: 1px solid var(--border-control);
  border-radius: var(--radius-sm);
  color: var(--text-primary);
  font-size: 14px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease;
}

.as-trigger:hover:not(:disabled) {
  border-color: var(--border-active);
}

.as-trigger:focus-visible,
.is-open .as-trigger {
  outline: 2px solid transparent;
  border-color: var(--accent);
  box-shadow: 0 0 0 3px rgba(251, 191, 36, 0.16);
}

.as-value {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.as-value.is-placeholder {
  color: var(--text-muted);
}

.as-caret {
  flex-shrink: 0;
  font-size: 12px;
  line-height: 1;
  color: var(--text-secondary);
  transition: transform 0.15s ease;
}

.is-open .as-caret {
  transform: rotate(180deg);
}

.as-panel {
  position: absolute;
  z-index: 60;
  top: calc(100% + 6px);
  left: 0;
  right: 0;
  max-height: 260px;
  overflow-y: auto;
  margin: 0;
  padding: 6px;
  list-style: none;
  background: #131a2b;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.5);
}

.as-option {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 10px;
  border-radius: 6px;
  font-size: 13px;
  color: var(--text-primary);
  cursor: pointer;
}

.as-option.is-hover {
  background: var(--bg-hover);
}

.as-option.is-selected {
  color: var(--accent);
  font-weight: 600;
}

.as-option-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.as-option-check {
  flex-shrink: 0;
  font-size: 12px;
}

.as-empty {
  padding: 10px;
  font-size: 12px;
  color: var(--text-muted);
  text-align: center;
}

.is-disabled .as-trigger {
  opacity: 0.55;
  cursor: not-allowed;
}

.as-pop-enter-active,
.as-pop-leave-active {
  transition:
    opacity 0.12s ease,
    transform 0.12s ease;
}

.as-pop-enter-from,
.as-pop-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

@media (prefers-reduced-motion: reduce) {
  .as-caret,
  .as-pop-enter-active,
  .as-pop-leave-active {
    transition: none;
  }
}
</style>
