<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
import AppSelect from '../components/form/AppSelect.vue';
import AppSwitch from '../components/form/AppSwitch.vue';
import { ref, onMounted } from 'vue';
import { useAppStore } from '../stores/app';
import { useToast } from '../composables/useToast';

const store = useAppStore();
const { showToast } = useToast();
const defaults = ref({ enabled: true, trigger_mode: null });
const groups = ref([]);
const loading = ref(false);
const loadError = ref('');
const savingId = ref(null);
const newGroupId = ref('');

const triggerOptions = [
  { value: '', label: '跟随全局' },
  { value: 'always', label: '所有消息都回复' },
  { value: 'at', label: '被 @ 时回复' },
  { value: 'keyword', label: '关键词触发' },
];

// 全局默认触发模式的中文标签（底部提示与下拉框保持同一叫法）
function triggerLabel(value) {
  const opt = triggerOptions.find((o) => o.value === value);
  return opt ? opt.label : value || '（未设置）';
}

onMounted(() => {
  loadGroups();
});

async function loadGroups() {
  loading.value = true;
  loadError.value = '';
  try {
    const data = await store.apiFetch('/api/group/list');
    if (data.defaults) defaults.value = data.defaults;
    groups.value = (data.groups || []).map((g) => ({
      group_id: g.group_id,
      enabled: g.enabled !== false,
      triggerValue: g.trigger_mode || '',
    }));
  } catch (e) {
    loadError.value = e.message || '加载群列表失败';
    showToast('error', `加载群列表失败：${e.message}`);
  } finally {
    loading.value = false;
  }
}

async function updateGroup(group, payload) {
  savingId.value = group.group_id;
  try {
    const data = await store.apiFetch(`/api/group/${group.group_id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    group.enabled = data.enabled !== false;
    group.triggerValue = data.trigger_mode || '';
    showToast('success', `群组 ${group.group_id} 配置已更新`);
  } catch (e) {
    showToast('error', `保存失败：${e.message}`);
    await loadGroups();
  } finally {
    savingId.value = null;
  }
}

function onEnabledChange(group, newValue) {
  // 开关是受控的：组件把「新的值」作为事件参数传出，这里同步到本地行并提交
  group.enabled = newValue;
  updateGroup(group, { enabled: newValue });
}

function onTriggerChange(group) {
  // "跟随全局" 对应显式传 null，清除群级覆盖
  const payload =
    group.triggerValue === '' ? { trigger_mode: null } : { trigger_mode: group.triggerValue };
  updateGroup(group, payload);
}

async function addGroup() {
  const id = String(newGroupId.value ?? '').trim();
  if (!id) {
    showToast('error', '请输入有效的群组 ID');
    return;
  }
  // 群 ID 必须为纯数字，避免提交后直接被后端 422 拒绝
  if (!/^\d+$/.test(id)) {
    showToast('error', `群组 ID「${id}」无效：必须为纯数字`);
    return;
  }
  if (groups.value.some((g) => String(g.group_id) === id)) {
    showToast('info', `群组 ${id} 已在列表中`);
    newGroupId.value = '';
    return;
  }
  const group = { group_id: id, enabled: true, triggerValue: '' };
  await updateGroup(group, { enabled: true, trigger_mode: null });
  newGroupId.value = '';
  await loadGroups();
}

async function removeGroup(group) {
  if (!window.confirm(`确定删除群组 ${group.group_id} 的配置吗？删除后将恢复为全局默认行为。`)) {
    return;
  }
  savingId.value = group.group_id;
  try {
    await store.apiFetch(`/api/group/${group.group_id}`, { method: 'DELETE' });
    showToast('success', `群组 ${group.group_id} 配置已删除`);
    await loadGroups();
  } catch (e) {
    showToast('error', `删除失败：${e.message}`);
  } finally {
    savingId.value = null;
  }
}
</script>

<template>
  <div class="page-header">
    <h1>群组配置</h1>
    <p>按群组粒度覆盖启用状态与触发模式（未单独配置的群组跟随全局设置）</p>
  </div>

  <div class="page-body">
    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">群组列表</div>
        <div class="action-bar">
          <div class="input-group">
            <div class="form-group">
              <input
                v-model="newGroupId"
                type="text"
                placeholder="输入群组 ID 添加"
                aria-label="要添加的群组 ID"
                @keydown.enter="(e) => !(e.isComposing || e.keyCode === 229) && addGroup()"
              />
            </div>
            <button
              class="btn btn-secondary btn-sm"
              :disabled="savingId !== null"
              @click="addGroup"
            >
              <span>＋</span> 添加群
            </button>
          </div>
          <button class="btn btn-secondary btn-sm" :disabled="loading" @click="loadGroups">
            <span style="display: inline-block" :class="{ spin: loading }">↻</span> 刷新
          </button>
        </div>
      </div>

      <div class="hint-text">
        <strong>全局默认：</strong>{{ defaults.enabled === false ? '停用' : '启用' }} · 触发模式
        {{
          triggerLabel(defaults.trigger_mode || store.config.bot?.trigger_mode)
        }}。触发模式选择「跟随全局」表示清除该群的独立设置。
      </div>

      <div v-if="loadError" class="empty-state">
        <div class="icon">⚠</div>
        <div>群组列表加载失败：{{ loadError }}</div>
        <button class="btn btn-secondary btn-sm" style="margin-top: 12px" @click="loadGroups">
          <span>↻</span> 重试
        </button>
      </div>

      <div v-else-if="groups.length === 0" class="empty-state">
        <div class="icon">▣</div>
        <div>暂无已配置的群</div>
        <div style="font-size: 12px; margin-top: 6px">可在上方输入群组 ID 手动添加</div>
      </div>

      <table v-else class="table">
        <caption class="visually-hidden">
          群组独立配置列表
        </caption>
        <thead>
          <tr>
            <th scope="col" class="col-group-id">群组 ID</th>
            <th scope="col" class="col-enabled">启用</th>
            <th scope="col">触发模式</th>
            <th scope="col" class="col-actions">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="group in groups" :key="group.group_id">
            <td style="font-family: var(--font-mono); font-weight: 600">{{ group.group_id }}</td>
            <td>
              <AppSwitch
                :model-value="group.enabled"
                :disabled="savingId === group.group_id"
                :aria-label="`启用群 ${group.group_id} 的聊天功能`"
                @change="onEnabledChange(group, $event)"
              />
            </td>
            <td>
              <AppSelect
                v-model="group.triggerValue"
                class="inline-select"
                :disabled="savingId === group.group_id"
                :options="triggerOptions"
                :aria-label="`群 ${group.group_id} 的触发模式`"
                @change="onTriggerChange(group)"
              />
            </td>
            <td>
              <button
                class="btn btn-danger btn-sm"
                :disabled="savingId === group.group_id"
                @click="removeGroup(group)"
              >
                <span>✕</span> 删除
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.col-group-id {
  width: 180px;
}
.col-enabled {
  width: 120px;
}
.col-actions {
  width: 90px;
}

.inline-select {
  padding: 7px 12px;
  min-width: 180px;
  background: rgba(15, 23, 42, 0.6);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  color: var(--text-primary);
  font-size: 13px;
  font-family: inherit;
  transition:
    background-color 0.16s var(--ease-out),
    border-color 0.16s var(--ease-out),
    color 0.16s var(--ease-out);
  outline: none;
}

.inline-select:hover {
  border-color: var(--border-active);
}

.inline-select:focus {
  border-color: var(--blue);
  box-shadow: 0 0 0 3px var(--blue-bg);
}

.inline-select:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
