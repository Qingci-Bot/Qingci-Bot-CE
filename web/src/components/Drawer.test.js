// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

import { afterEach, describe, expect, it, vi } from 'vitest';
import { h, nextTick } from 'vue';
import Drawer from './Drawer.vue';
import { cleanupMounted, mount } from '../test-utils/mount.js';

afterEach(cleanupMounted);

function slots() {
  return {
    default: () => [
      h('button', { class: 'first' }, '第一项'),
      h('button', { class: 'last' }, '末项'),
    ],
  };
}

describe('Drawer', () => {
  it('以原生模态 <dialog> 打开并关联标题与关闭按钮', async () => {
    const view = mount(Drawer, { open: true, title: '插件配置' }, slots());
    await nextTick();

    const dialog = document.querySelector('dialog.drawer-dialog');
    expect(dialog).not.toBeNull();
    expect(dialog.hasAttribute('open')).toBe(true);
    expect(dialog.getAttribute('closedby')).toBe('any');
    expect(dialog.getAttribute('role')).toBeNull();
    expect(dialog.getAttribute('aria-modal')).toBeNull();

    const heading = document.getElementById(dialog.getAttribute('aria-labelledby'));
    expect(heading?.tagName).toBe('H1');
    expect(heading?.textContent).toContain('插件配置');
    expect(dialog.querySelector('.drawer-close')?.getAttribute('aria-label')).toBe('关闭对话框');
    view.unmount();
  });

  it('无标题时回退为 aria-label="对话框"', async () => {
    const view = mount(Drawer, { open: true }, slots());
    await nextTick();
    const dialog = document.querySelector('dialog.drawer-dialog');
    expect(dialog.getAttribute('aria-labelledby')).toBeNull();
    expect(dialog.getAttribute('aria-label')).toBe('对话框');
    view.unmount();
  });

  it('原生 cancel 事件拦截默认关闭并向父级发出 close', async () => {
    const onClose = vi.fn();
    const view = mount(Drawer, { open: true, title: 'Esc 测试', onClose }, slots());
    await nextTick();

    const dialog = document.querySelector('dialog.drawer-dialog');
    const cancelEvent = new Event('cancel', { cancelable: true });
    dialog.dispatchEvent(cancelEvent);
    expect(cancelEvent.defaultPrevented).toBe(true);
    expect(onClose).toHaveBeenCalledTimes(1);

    await view.setProps({ open: false });
    await nextTick();
    expect(dialog.hasAttribute('open')).toBe(false);
    expect(dialog.querySelector('.drawer-panel')).toBeNull();
    view.unmount();
  });

  it('点击关闭按钮向父级发出 close', async () => {
    const onClose = vi.fn();
    const view = mount(Drawer, { open: true, title: '按钮关闭', onClose }, slots());
    await nextTick();

    document.querySelector('.drawer-close').click();
    expect(onClose).toHaveBeenCalledTimes(1);
    view.unmount();
  });

  it('卸载时清理打开状态', async () => {
    const view = mount(Drawer, { open: true, title: '卸载测试' }, slots());
    await nextTick();
    const dialog = document.querySelector('dialog.drawer-dialog');
    expect(dialog.hasAttribute('open')).toBe(true);
    view.unmount();
    expect(document.querySelector('dialog.drawer-dialog')).toBeNull();
  });
});
