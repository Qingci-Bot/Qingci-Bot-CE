// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

import { afterEach, describe, expect, it } from 'vitest';
import { h, nextTick } from 'vue';
import Drawer from './Drawer.vue';
import { cleanupMounted, keydown, mount } from '../test-utils/mount.js';

afterEach(cleanupMounted);

async function flush() {
  await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 280));
  await nextTick();
}

function slots() {
  return {
    default: () => [
      h('button', { class: 'first' }, '第一项'),
      h('button', { class: 'last' }, '末项'),
    ],
  };
}

describe('Drawer', () => {
  it('以模态对话框打开：锁定背景、移入焦点并关联标题', async () => {
    const trigger = document.createElement('button');
    document.body.appendChild(trigger);
    trigger.focus();
    const view = mount(Drawer, { open: true, title: '插件配置' }, slots());
    await flush();

    const dialog = document.body.querySelector('[role="dialog"]');
    expect(dialog).not.toBeNull();
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect(document.getElementById(dialog.getAttribute('aria-labelledby')).textContent).toContain(
      '插件配置',
    );
    expect(document.activeElement).toBe(dialog);
    expect(document.body.style.overflow).toBe('hidden');
    expect(document.body.querySelector('.drawer-close').getAttribute('aria-label')).toBe(
      '关闭对话框',
    );
    view.unmount();
  });

  it('Tab 与 Shift+Tab 在抽屉内部循环', async () => {
    mount(Drawer, { open: true, title: '焦点测试' }, slots());
    await flush();
    const first = document.body.querySelector('.drawer-close'); // 关闭按钮是首个可聚焦项
    const last = document.body.querySelector('.last');

    last.focus();
    keydown(document, 'Tab');
    expect(document.activeElement).toBe(first);
    keydown(document, 'Tab', { shiftKey: true });
    expect(document.activeElement).toBe(last);
  });

  it('Esc 关闭后恢复背景滚动并把焦点归还触发器', async () => {
    const trigger = document.createElement('button');
    document.body.appendChild(trigger);
    trigger.focus();
    const view = mount(Drawer, { open: true, title: '关闭测试' }, slots());
    await flush();
    await view.setProps({ open: false });
    keydown(document, 'Escape'); // 已关闭时不得干扰其他组件
    expect(document.body.style.overflow).toBe('');
    await flush();
    expect(document.activeElement).toBe(trigger);
    expect(document.body.querySelector('[role="dialog"]')).toBeNull();
  });

  it('Esc 向父级发出 close，由父级关闭后恢复状态', async () => {
    const trigger = document.createElement('button');
    document.body.appendChild(trigger);
    trigger.focus();
    const view = mount(Drawer, {
      open: true,
      title: 'Esc 测试',
      onClose: () => view.setProps({ open: false }),
    });
    await flush();
    keydown(document, 'Escape');
    await flush();
    await flush();
    expect(view.current.open).toBe(false);
    expect(document.body.style.overflow).toBe('');
    expect(document.activeElement).toBe(trigger);
  });

  it('打开状态直接卸载也会释放背景滚动', async () => {
    const view = mount(Drawer, { open: true, title: '卸载测试' });
    await flush();
    expect(document.body.style.overflow).toBe('hidden');
    view.unmount();
    expect(document.body.style.overflow).toBe('');
  });
});
