// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

// 轻量组件挂载器：测试直接运行真实 SFC，不引入 @vue/test-utils 额外依赖。
import { createApp, defineComponent, h, reactive } from 'vue';

const mounted = [];

export function mount(component, props = {}, slots = {}) {
  const current = reactive({ ...props });
  const host = document.createElement('div');
  document.body.appendChild(host);
  const app = createApp(
    defineComponent({
      render: () => h(component, current, slots),
    }),
  );
  app.mount(host);
  const record = {
    app,
    host,
    current,
    async setProps(patch) {
      Object.assign(current, patch);
      await Promise.resolve();
    },
    unmount() {
      app.unmount();
      host.remove();
      const index = mounted.indexOf(record);
      if (index >= 0) mounted.splice(index, 1);
    },
  };
  mounted.push(record);
  return record;
}

export function cleanupMounted() {
  for (const record of [...mounted]) record.unmount();
  document.body.replaceChildren();
  document.body.style.overflow = '';
}

export function keydown(target, key, options = {}) {
  target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, ...options }));
}

export function pointer(target, type, options = {}) {
  // jsdom 尚未完整实现 PointerEvent；Event + 业务所需字段足够覆盖组件逻辑
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.assign(event, { pointerId: 1, clientX: 0, ...options });
  target.dispatchEvent(event);
}
