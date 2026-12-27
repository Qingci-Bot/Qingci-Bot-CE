// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

/**
 * 平台元数据单一事实源（与后端 SUPPORTED_PLATFORMS / EXTRA_PLATFORM_NAMES 保持一致）
 */

export const PLATFORM_OPTIONS = [
  {
    value: 'onebot',
    label: 'OneBot 11',
    hint: '反向 WebSocket，对接 OneBot 11 协议端（如 LLBot / NapCat）',
    wizardDesc: 'NapCat / LLBot / go-cqhttp 反向 WS',
    adminPlaceholder: '例如：10001（QQ 号）',
  },
  {
    value: 'onebot12',
    label: 'OneBot 12',
    hint: '原生反向 WebSocket，对接 OneBot 12 协议端（如 NapCat / Lagrange.OneBot）',
    wizardDesc: '原生 OneBot 12 反向 WebSocket',
    adminPlaceholder: '平台用户 ID（如 QQ 号）',
  },
  {
    value: 'telegram',
    label: 'Telegram',
    hint: 'Bot API 长轮询（创建后在「系统设置」中填写 token）',
    wizardDesc: 'Telegram Bot API 长轮询接入',
    adminPlaceholder: '例如：123456789（Telegram User ID）',
  },
  {
    value: 'qq',
    label: 'QQ 官方机器人',
    hint: 'QQ 开放平台 Bot API v2（创建后在「系统设置」中填写 AppID / AppSecret）',
    wizardDesc: 'QQ 开放平台官方 Bot API v2',
    adminPlaceholder: '入群/单聊后发 /whoami 查看 OpenID',
  },
  {
    value: 'feishu',
    label: '飞书 / Lark',
    hint: '官方 WebSocket 长连接（创建后在「系统设置」中填写 App ID / App Secret）',
    wizardDesc: '飞书 / Lark 官方长连接（无需公网 IP）',
    adminPlaceholder: '入群/单聊后发 /whoami 查看内部 ID',
  },
];

export const WIZARD_PLATFORMS = [
  ...PLATFORM_OPTIONS.map(({ value, label, wizardDesc, adminPlaceholder }) => ({
    value,
    label,
    desc: wizardDesc,
    adminPlaceholder,
  })),
  {
    value: 'none',
    label: '暂不配置平台',
    desc: '仅使用 Web 调试台，稍后在设置页配置',
    adminPlaceholder: '可选，稍后在系统设置填写',
  },
];

export const FEISHU_DOMAINS = [
  { value: 'feishu', label: '飞书（国内 open.feishu.cn）' },
  { value: 'lark', label: 'Lark（国际 open.larksuite.com）' },
];

export function platformLabel(value) {
  const opt = PLATFORM_OPTIONS.find((o) => o.value === value);
  return opt ? opt.label : value;
}

export function enabledAdapters(adapters) {
  if (!adapters) return [];
  return PLATFORM_OPTIONS.filter((o) => adapters[o.value]).map(({ value, label }) => ({
    key: value,
    label,
  }));
}
