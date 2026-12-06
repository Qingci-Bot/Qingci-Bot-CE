// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

import { createRouter, createWebHashHistory } from 'vue-router';

const routes = [
  {
    path: '/',
    name: 'dashboard',
    meta: { title: '仪表盘' },
    component: () => import('../views/Dashboard.vue'),
  },
  {
    path: '/config',
    name: 'chat',
    meta: { title: 'LLM 配置' },
    component: () => import('../views/ChatConfig.vue'),
  },
  {
    path: '/lab',
    name: 'chatlab',
    meta: { title: '对话调试' },
    component: () => import('../views/ChatLab.vue'),
  },
  {
    path: '/groups',
    name: 'groups',
    meta: { title: '群组配置' },
    component: () => import('../views/GroupConfig.vue'),
  },
  {
    path: '/plugins',
    name: 'plugins',
    meta: { title: '插件管理' },
    component: () => import('../views/PluginManager.vue'),
  },
  {
    path: '/logs',
    name: 'logs',
    meta: { title: '消息日志' },
    component: () => import('../views/MessageLog.vue'),
  },
  {
    path: '/runlog',
    name: 'runlog',
    meta: { title: '运行日志' },
    component: () => import('../views/RuntimeLog.vue'),
  },
  {
    path: '/settings',
    name: 'settings',
    meta: { title: '系统设置' },
    component: () => import('../views/Settings.vue'),
  },
  {
    path: '/about',
    name: 'about',
    meta: { title: '关于' },
    component: () => import('../views/About.vue'),
  },
  {
    path: '/setup',
    name: 'setup',
    meta: { title: '首次配置引导' },
    component: () => import('../views/SetupWizard.vue'),
  },
  {
    path: '/instances',
    name: 'instances',
    meta: { title: '实例管理' },
    component: () => import('../views/Instances.vue'),
  },
  {
    path: '/login',
    name: 'login',
    meta: { title: '登录' },
    component: () => import('../views/Login.vue'),
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'notFound',
    meta: { title: '页面不存在' },
    component: () => import('../views/NotFound.vue'),
  },
];

const router = createRouter({
  history: createWebHashHistory(),
  routes,
});

// 鉴权状态缓存（模块变量，避免每次路由跳转重复请求；带时间戳，TTL 60 秒）
let authStatusCache = null;
let cacheTs = 0;
const CACHE_TTL_MS = 60000;

// 供 store 在收到 401 时失效缓存：服务端中途启用 api_key 后
// 无需整页刷新即可重新拉取鉴权状态（router 不依赖 store，无循环引用）
export function invalidateAuthStatusCache() {
  authStatusCache = null;
  cacheTs = 0;
}

async function fetchAuthRequired() {
  if (authStatusCache !== null && Date.now() - cacheTs < CACHE_TTL_MS) {
    return authStatusCache;
  }
  try {
    const res = await fetch('/api/auth/status');
    if (res.ok) {
      const data = await res.json();
      authStatusCache = !!data.auth_required;
      cacheTs = Date.now();
      return authStatusCache;
    }
  } catch (e) {
    // 网络异常时放行，后续请求若 401 会由 store 跳转登录页
  }
  return false;
}

// 是否需要引导配置的缓存（TTL 120 秒，首次启动更长以覆盖 config 生成耗时）
let wizardStatusCache = null;
let wizardCacheTs = 0;
const WIZARD_CACHE_TTL_MS = 120000;

export function invalidateWizardStatusCache() {
  wizardStatusCache = null;
  wizardCacheTs = 0;
}

async function fetchWizardNeeded() {
  if (wizardStatusCache !== null && Date.now() - wizardCacheTs < WIZARD_CACHE_TTL_MS) {
    return wizardStatusCache;
  }
  try {
    const res = await fetch('/api/config/wizard/status');
    if (res.ok) {
      const data = await res.json();
      wizardStatusCache = !!data.needs_setup;
      wizardCacheTs = Date.now();
      return wizardStatusCache;
    }
  } catch (e) {
    // 网络异常时放行
  }
  return false;
}

router.beforeEach(async (to) => {
  if (to.path === '/setup') return true;
  if (to.path === '/login') return true;

  const wizardNeeded = await fetchWizardNeeded();
  if (wizardNeeded) return '/setup';

  const authRequired = await fetchAuthRequired();
  const hasKey = !!localStorage.getItem('qingci_api_key');
  if (authRequired && !hasKey) return '/login';
  return true;
});

router.afterEach((to) => {
  const pageTitle = to.meta?.title;
  document.title = pageTitle ? `${pageTitle} | Qingci-Bot CE` : 'Qingci-Bot CE';
});

export default router;
