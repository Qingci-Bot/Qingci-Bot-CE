// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

import { describe, expect, it } from 'vitest';
import {
  FEISHU_DOMAINS,
  PLATFORM_OPTIONS,
  WIZARD_PLATFORMS,
  enabledAdapters,
  platformLabel,
} from './platforms';

describe('platforms metadata', () => {
  it('exposes consistent platform lists for instances and setup wizard', () => {
    expect(PLATFORM_OPTIONS.map((p) => p.value)).toEqual([
      'onebot',
      'onebot12',
      'telegram',
      'qq',
      'feishu',
    ]);
    expect(WIZARD_PLATFORMS.map((p) => p.value)).toEqual([
      'onebot',
      'onebot12',
      'telegram',
      'qq',
      'feishu',
      'none',
    ]);
    expect(FEISHU_DOMAINS.map((d) => d.value)).toEqual(['feishu', 'lark']);
  });

  it('maps platform labels and falls back to raw value', () => {
    expect(platformLabel('feishu')).toBe('飞书 / Lark');
    expect(platformLabel('unknown')).toBe('unknown');
  });

  it('filters enabled adapters preserving canonical order', () => {
    expect(enabledAdapters(null)).toEqual([]);
    expect(enabledAdapters({ feishu: true, onebot: false, telegram: true })).toEqual([
      { key: 'telegram', label: 'Telegram' },
      { key: 'feishu', label: '飞书 / Lark' },
    ]);
  });
});
