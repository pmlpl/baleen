<script setup lang="ts">
/**
 * 项目选择器(问答页「📁」按钮唤起的弹层)。
 * 与 NotePicker 同构的受控展示组件:打开状态、项目清单、动作全由父组件持有,
 * 本组件只渲染遮罩 + 列表,选择经 select 交回父组件(父组件调 PATCH 落到会话)。
 */
interface ProjectRow {
  id: number
  name: string
  root: string
}

defineProps<{
  /** 选择器是否打开 */
  open: boolean
  /** 该用户已添加的项目(设置页管理) */
  projects: ProjectRow[]
  /** 加载中(拉清单) */
  loading: boolean
}>()

const emit = defineEmits<{
  close: []
  /** 点了某个项目:父组件把它设为本会话的项目(null = 取消选用) */
  select: [project: { id: number; name: string } | null]
}>()
</script>

<template>
  <div v-if="open" class="picker-mask" @click.self="emit('close')">
    <div class="picker-panel" role="dialog" aria-label="选择项目">
      <h3 class="picker-title">选择项目</h3>
      <p v-if="loading" class="picker-empty">加载中…</p>
      <p v-else-if="projects.length === 0" class="picker-empty">
        还没有项目,在设置页添加。
      </p>
      <ul v-else class="picker-list">
        <li v-for="p in projects" :key="p.id">
          <button class="picker-row" type="button" @click="emit('select', p)">
            <span class="picker-row-name">{{ p.name }}</span>
            <span class="picker-row-path">{{ p.root }}</span>
          </button>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.picker-mask {
  position: fixed;
  inset: 0;
  z-index: 40;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 12vh 16px 0;
  background: color-mix(in srgb, var(--ink) 32%, transparent);
}

.picker-panel {
  width: min(560px, 100%);
  max-height: 60vh;
  overflow: auto;
  padding: 18px 20px;
  border-radius: 12px;
  background: var(--paper);
  box-shadow: 0 18px 48px rgb(0 0 0 / 0.28);
}

.picker-title {
  margin: 0 0 12px;
  font-size: 15px;
}

.picker-empty {
  margin: 0;
  padding: 14px 0;
  color: var(--ink-2);
  font-size: 13.5px;
  text-align: center;
}

.picker-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.picker-row {
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 100%;
  padding: 9px 10px;
  border: 0;
  border-radius: 8px;
  background: none;
  cursor: pointer;
  text-align: left;
}

.picker-row:hover {
  background: color-mix(in srgb, var(--accent) 12%, transparent);
}

.picker-row-name {
  color: var(--ink);
  font-size: 14px;
  font-weight: 600;
}

.picker-row-path {
  color: var(--ink-2);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>