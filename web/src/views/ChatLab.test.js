// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createApp, h, nextTick, ref } from 'vue';

let wsMessageHandler = null;
const wsSendMock = vi.fn();

vi.mock('../composables/useWebSocket', () => ({
  useWebSocket: (_url, opts = {}) => {
    wsMessageHandler = opts.onMessage;
    return {
      connected: ref(true),
      connect: vi.fn(),
      disconnect: vi.fn(),
      close: vi.fn(),
      send: wsSendMock,
    };
  },
}));

import ChatLab from './ChatLab.vue';

let host = null;
let app = null;

function mountChatLab() {
  const pinia = createPinia();
  setActivePinia(pinia);
  host = document.createElement('div');
  document.body.appendChild(host);
  app = createApp({ render: () => h(ChatLab) });
  app.use(pinia);
  app.mount(host);
}

describe('views/ChatLab', () => {
  beforeEach(() => {
    wsMessageHandler = null;
    wsSendMock.mockReset();
    globalThis.fetch = vi.fn(async (url) => {
      if (String(url).includes('/memory/list')) {
        return { ok: true, status: 200, json: async () => ({ items: [] }), text: async () => '' };
      }
      if (String(url).includes('/memory/emotion')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            enabled: true,
            state: { description: '平静', mood: 0.2, affinity: 0.5, turns: 1 },
          }),
          text: async () => '',
        };
      }
      return { ok: true, status: 200, json: async () => ({}), text: async () => '' };
    });
  });

  afterEach(() => {
    if (app) app.unmount();
    if (host) host.remove();
    app = null;
    host = null;
    document.body.replaceChildren();
  });

  it('收到工具调用事件与流式回复后渲染可折叠 details 轨迹与耗时', async () => {
    mountChatLab();
    await nextTick();

    const emit = (payload) => wsMessageHandler({ data: JSON.stringify(payload) });
    emit({ type: 'tool', phase: 'start', name: 'kb_search', arguments: { query: '猫' }, round: 1 });
    emit({
      type: 'tool',
      phase: 'end',
      name: 'kb_search',
      arguments: { query: '猫' },
      result: '找到 2 条资料',
      duration_ms: 15.6,
      round: 1,
    });
    emit({ type: 'delta', text: '我查到了猫的资料。' });
    emit({ type: 'done' });
    await nextTick();

    const details = document.querySelector('details.tool-trace');
    expect(details).not.toBeNull();
    expect(details.textContent).toContain('kb_search');
    expect(details.textContent).toContain('15.6 ms');
    expect(details.textContent).toContain('已完成');
    expect(details.textContent).toContain('找到 2 条资料');
    expect(document.querySelector('.chat-text')?.textContent).toContain('我查到了猫的资料。');
  });

  it('记忆面板按钮正确同步 aria-expanded 状态', async () => {
    mountChatLab();
    await new Promise((r) => setTimeout(r, 10));
    await nextTick();

    const toggleBtn = Array.from(document.querySelectorAll('button')).find((b) =>
      b.textContent.includes('记忆'),
    );
    expect(toggleBtn).not.toBeUndefined();
    expect(toggleBtn.getAttribute('aria-expanded')).toBe('false');

    toggleBtn.click();
    await nextTick();
    expect(toggleBtn.getAttribute('aria-expanded')).toBe('true');
    expect(document.querySelector('.memory-panel')).not.toBeNull();
  });

  it('收到 attachment 帧时渲染工具生成的图片与语音控件', async () => {
    mountChatLab();
    await nextTick();

    const emit = (payload) => wsMessageHandler({ data: JSON.stringify(payload) });
    emit({ type: 'delta', text: '已生成图片和语音' });
    emit({ type: 'attachment', media_type: 'image', src: 'data:image/png;base64,QUJD' });
    emit({ type: 'attachment', media_type: 'voice', src: 'data:audio/mpeg;base64,REVF' });
    emit({ type: 'done' });
    await nextTick();

    const img = document.querySelector('img.assistant-img');
    const audio = document.querySelector('audio.assistant-audio');
    expect(img?.getAttribute('src')).toBe('data:image/png;base64,QUJD');
    expect(audio?.getAttribute('src')).toBe('data:audio/mpeg;base64,REVF');
  });
});
