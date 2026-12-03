// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

import { afterEach, describe, expect, it } from 'vitest';
import { nextTick } from 'vue';
import AppCheckbox from './AppCheckbox.vue';
import AppSelect from './AppSelect.vue';
import AppSlider from './AppSlider.vue';
import AppSwitch from './AppSwitch.vue';
import { cleanupMounted, keydown, mount, pointer } from '../../test-utils/mount.js';

afterEach(cleanupMounted);

async function flush() {
  await nextTick();
  // 让 Vue Transition 的下一帧与离场结束回调跑完，断言最终 DOM
  await new Promise((resolve) => setTimeout(resolve, 160));
  await nextTick();
}

describe('AppSelect', () => {
  it('焦点留在触发器，方向键移动高亮，Enter 选择并归还焦点', async () => {
    const view = mount(AppSelect, {
      modelValue: 'a',
      options: ['a', 'b', 'c'],
      ariaLabel: '测试选项',
    });
    const trigger = view.host.querySelector('[role="combobox"]');
    trigger.focus();

    keydown(trigger, 'ArrowDown');
    await flush();
    expect(document.activeElement).toBe(trigger);
    expect(trigger.getAttribute('aria-expanded')).toBe('true');
    const active = trigger.getAttribute('aria-activedescendant');
    expect(document.getElementById(active).textContent).toContain('a');

    keydown(trigger, 'ArrowDown');
    await flush();
    keydown(trigger, 'Enter');
    await flush();
    expect(view.current.modelValue).toBe('a'); // props 不会被组件反向改写
    expect(document.activeElement).toBe(trigger);
    expect(view.host.querySelector('[role="listbox"]')).toBeNull();
  });

  it('把选择结果通过 update:modelValue 发出', async () => {
    const values = [];
    const view = mount(AppSelect, {
      modelValue: 'a',
      options: ['a', 'b'],
      'onUpdate:modelValue': (value) => values.push(value),
    });
    const trigger = view.host.querySelector('button');
    trigger.click();
    await flush();
    keydown(trigger, 'ArrowDown');
    keydown(trigger, 'Enter');
    await flush();
    expect(values).toEqual(['b']);
  });

  it('空选项 Enter 安全无操作，Esc 可关闭', async () => {
    const view = mount(AppSelect, { options: [], placeholder: '空列表' });
    const trigger = view.host.querySelector('button');
    trigger.click();
    await flush();
    expect(view.host.querySelector('[role="listbox"]')).not.toBeNull();
    keydown(trigger, 'Enter');
    await flush();
    expect(view.host.querySelector('[role="listbox"]')).not.toBeNull();
    keydown(trigger, 'Escape');
    await flush();
    expect(view.host.querySelector('[role="listbox"]')).toBeNull();
  });

  it('禁用时不响应鼠标和键盘', async () => {
    const view = mount(AppSelect, { options: ['a'], disabled: true });
    const trigger = view.host.querySelector('button');
    trigger.click();
    keydown(trigger, 'ArrowDown');
    await flush();
    expect(trigger.disabled).toBe(true);
    expect(view.host.querySelector('[role="listbox"]')).toBeNull();
  });
});

describe('AppSlider', () => {
  it('支持方向键与 Home/End，并消除浮点步进误差', () => {
    const changes = [];
    const view = mount(AppSlider, {
      modelValue: 0.5,
      min: 0,
      max: 2,
      step: 0.1,
      'onUpdate:modelValue': (value) => changes.push(value),
    });
    const slider = view.host.querySelector('[role="slider"]');
    keydown(slider, 'ArrowRight');
    keydown(slider, 'End');
    expect(changes).toEqual([0.6, 2]);
  });

  it('禁用后移出 Tab 顺序且不响应键盘', () => {
    const changes = [];
    const view = mount(AppSlider, {
      modelValue: 1,
      disabled: true,
      'onUpdate:modelValue': (value) => changes.push(value),
    });
    const slider = view.host.querySelector('[role="slider"]');
    expect(slider.tabIndex).toBe(-1);
    keydown(slider, 'ArrowRight');
    expect(changes).toEqual([]);
  });

  it('拖动结束提交最终值，pointercancel 只清理状态', async () => {
    const changes = [];
    const view = mount(AppSlider, {
      modelValue: 0,
      min: 0,
      max: 100,
      'onUpdate:modelValue': (value) => changes.push(value),
    });
    const slider = view.host.querySelector('[role="slider"]');
    slider.getBoundingClientRect = () => ({ left: 0, width: 100 });

    pointer(slider, 'pointerdown', { clientX: 20 });
    pointer(window, 'pointermove', { clientX: 60 });
    pointer(window, 'pointerup', { clientX: 80 });
    await flush();
    expect(changes).toEqual([20, 60, 80]);
    expect(slider.classList.contains('is-dragging')).toBe(false);

    pointer(slider, 'pointerdown', { clientX: 10 });
    await flush();
    expect(changes).toEqual([20, 60, 80, 10]); // pointerdown 本身会立即更新当前值
    pointer(window, 'pointercancel', { clientX: 10 });
    await flush();
    expect(slider.classList.contains('is-dragging')).toBe(false);
    expect(changes).toHaveLength(4); // cancel 不额外提交最终值
  });
});

describe('AppSwitch / AppCheckbox', () => {
  it('有可访问名称并发出切换结果', async () => {
    const values = [];
    const view = mount(AppSwitch, {
      modelValue: false,
      ariaLabel: '启用图片输入',
      'onUpdate:modelValue': (value) => values.push(value),
    });
    const button = view.host.querySelector('[role="switch"]');
    expect(button.getAttribute('aria-label')).toBe('启用图片输入');
    button.click();
    expect(values).toEqual([true]);
  });

  it('勾选框优先使用显式名称', () => {
    const view = mount(AppCheckbox, {
      label: '显示标签',
      ariaLabel: '实际可访问名称',
    });
    expect(view.host.querySelector('[role="checkbox"]').getAttribute('aria-label')).toBe(
      '实际可访问名称',
    );
  });
});
