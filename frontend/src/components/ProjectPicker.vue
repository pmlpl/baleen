<script setup lang="ts">
/**
 * 项目选择器(问答页「📁」按钮唤起的弹层,ADR 0011)。
 * 与 NotePicker 同构的受控展示组件:打开状态、项目清单由父组件持有,本组件零 API 调用;
 * 弹层样式用全局 `.slash-menu card`(挂输入区上方)+ `.picker-mask`(浅色遮罩),
 * 与笔记选择器/斜杠菜单同一套 —— 不自带面板样式副本(C2 批教训:.slash-* 样式副本是挂账)。
 */
import { ref } from 'vue'

interface ProjectRow {
  id: number
  name: string
  root: string
}

defineProps<{
  /** 选择器是否打开 */
  open: boolean
  /** 该用户已添加的项目(设置页只做管理,导入在这个弹层) */
  projects: ProjectRow[]
  /** 拉清单进行中 */
  loading: boolean
  /** 导入进行中(父组件调 createProject;禁住按钮防重复提交) */
  adding: boolean
}>()

const emit = defineEmits<{
  close: []
  /** 点了某个项目:父组件把它设为本会话的项目(无会话时暂存,首问带上) */
  select: [project: ProjectRow]
  /** 「导入」:父组件调 createProject,成功后即视为选中 */
  add: [form: { name: string; root: string }]
}>()

// 导入表单是纯展示状态,住在本组件;失败不清空(填过的路径不能丢),成功由父组件关弹层
const newName = ref('')
const newRoot = ref('')

function onAdd(): void {
  if (newName.value.trim() === '' || newRoot.value.trim() === '') return
  emit('add', { name: newName.value.trim(), root: newRoot.value.trim() })
}
</script>

<template>
  <div v-if="open" class="picker-mask" aria-hidden="true" @click="emit('close')"></div>
  <div v-if="open" class="slash-menu card">
    <div class="picker-head">
      <span class="picker-title muted">选择项目(代码/文档)</span>
      <button class="np-cancel" type="button" @click="emit('close')">取消</button>
    </div>
    <!-- 导入:名称 + 本机目录绝对路径(浏览器拿不到文件夹对话框的真实路径,只能填/粘贴) -->
    <div class="pp-add">
      <input v-model="newName" class="input pp-add-name" type="text" placeholder="名称" aria-label="项目名称" />
      <input v-model="newRoot" class="input" type="text" placeholder="目录路径,如 D:\code\my-project" aria-label="项目目录路径" />
      <button
        class="btn"
        type="button"
        :disabled="adding || newName.trim() === '' || newRoot.trim() === ''"
        @click="onAdd"
      >
        {{ adding ? '导入中…' : '导入' }}
      </button>
    </div>
    <p v-if="loading" class="muted slash-empty">加载中…</p>
    <p v-else-if="projects.length === 0" class="muted slash-empty">还没有项目,填上面导入。</p>
    <button
      v-for="p in projects"
      :key="p.id"
      class="slash-item"
      type="button"
      :title="p.root"
      @click="emit('select', p)"
    >
      <span class="slash-name">{{ p.name }}</span>
      <span class="slash-desc">{{ p.root }}</span>
    </button>
  </div>
</template>

<style scoped>
/* 弹层本体(.slash-menu card)与遮罩基础形态与 NotePicker 同款;这里只留选择器私有布局 */
.picker-mask {
  position: fixed;
  inset: 0;
  z-index: 29;
  background: rgba(20, 24, 33, 0.18);
}

.picker-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 6px 6px;
}

.picker-title {
  font-size: 12.5px;
}

.picker-head .np-cancel {
  margin-top: 0;
}

/* 导入行:名称(定宽)+ 路径(占满)+ 导入按钮 */
.pp-add {
  display: flex;
  gap: 6px;
  padding: 2px 4px 8px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 6px;
}

.pp-add .input {
  min-width: 0;
  font-size: 12.5px;
}

.pp-add-name {
  flex: 0 0 92px;
}

.pp-add .input:not(.pp-add-name) {
  flex: 1;
}

.pp-add .btn {
  flex: 0 0 auto;
  font-size: 12.5px;
  padding: 4px 10px;
}

.slash-desc {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 60%;
}
</style>