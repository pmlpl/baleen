<script setup lang="ts">
/**
 * 项目选择器(问答页「📁」按钮唤起的弹层,ADR 0011 v50)。
 * web 版目录浏览器:地址栏 + 目录列表逐层点选 + 「选定此文件夹」——浏览器安全模型
 * 拿不到文件夹选择对话框的绝对路径,所以由后端(就在本机)列目录。
 * 名称自动取末段文件夹名,不填;已导入的项目仍在弹层底部点选。
 * 弹层样式用全局 `.slash-menu card` + `.picker-mask`(与笔记选择器同一套,零副本)。
 * 受控组件:浏览数据由父组件持有,本组件零 API 调用(与 NotePicker 同纪律)。
 */
import { ref, watch } from 'vue'

import type { BrowseResult, ProjectItem } from '../api/projects'

const props = defineProps<{
  /** 选择器是否打开 */
  open: boolean
  /** 该用户已添加的项目(点选即用) */
  projects: ProjectItem[]
  /** 当前浏览层(盘符根/某目录);null = 还没拉 */
  browse: BrowseResult | null
  /** 拉目录进行中 */
  browsing: boolean
  /** 浏览报错(路径不存在/没权限),显示在地址栏下 */
  browseError: string
  /** 「选定此文件夹」进行中(父组件建项目) */
  selecting: boolean
}>()

const emit = defineEmits<{
  close: []
  /** 点了已导入的项目:父组件把它设为本会话的项目 */
  select: [project: ProjectItem]
  /** 进入一个目录/盘符(地址栏回车也走这里,parent 为 null 时回盘符根) */
  navigate: [path: string | null]
  /** 选定当前浏览的文件夹:父组件建项目(名称自动取末段)并选中 */
  pickFolder: [root: string]
}>()

// 地址栏输入:跟随浏览位置变化;回车 = 跳到输入的路径
const address = ref('')

watch(
  () => [props.open, props.browse?.path] as const,
  ([, path]) => {
    if (path !== undefined) address.value = path ?? ''
  },
  { immediate: true },
)

function onEnter(): void {
  const target = address.value.trim()
  emit('navigate', target === '' ? null : target)
}
</script>

<template>
  <div v-if="open" class="picker-mask" aria-hidden="true" @click="emit('close')"></div>
  <div v-if="open" class="slash-menu card pp-menu">
    <div class="picker-head">
      <span class="picker-title muted">选择项目文件夹</span>
      <button class="np-cancel" type="button" @click="emit('close')">取消</button>
    </div>
    <!-- 地址栏:上一级 + 当前路径(可直接粘贴路径回车) + 选定 -->
    <div class="pp-bar">
      <button
        class="btn pp-up"
        type="button"
        title="上一级"
        aria-label="上一级"
        :disabled="browse === null || browse.is_root"
        @click="emit('navigate', browse?.parent ?? null)"
      >
        ↑
      </button>
      <input
        v-model="address"
        class="input pp-address"
        type="text"
        placeholder="粘贴路径或逐层点选"
        aria-label="目录路径"
        @keydown.enter.prevent="onEnter"
      />
      <button
        class="btn btn--primary pp-pick"
        type="button"
        :disabled="browsing || selecting || browse === null || browse.is_root"
        title="把当前文件夹作为项目(名称自动取文件夹名)"
        @click="emit('pickFolder', browse?.path ?? '')"
      >
        {{ selecting ? '选定中…' : '选定此文件夹' }}
      </button>
    </div>
    <p v-if="browseError !== ''" class="pp-error">{{ browseError }}</p>
    <!-- 目录列表:盘符根列盘符;目录层列子目录(只目录,不含文件) -->
    <p v-if="browsing" class="muted slash-empty">读取目录中…</p>
    <template v-else-if="browse !== null">
      <button
        v-for="d in browse.is_root ? browse.drives : browse.entries"
        :key="d"
        class="slash-item pp-dir"
        type="button"
        @click="emit('navigate', browse.is_root ? d : `${browse.path}\\${d}`)"
      >
        <span class="pp-dir-icon">📁</span>
        <span class="slash-name">{{ d }}</span>
      </button>
      <p v-if="!browse.is_root && browse.entries.length === 0" class="muted slash-empty">
        这个文件夹里没有子文件夹了——如果项目就是它,点右上「选定此文件夹」。
      </p>
    </template>
    <!-- 已导入的项目:点了直接用,不用重新选文件夹 -->
    <div v-if="projects.length > 0" class="pp-known">
      <button
        v-for="p in projects"
        :key="p.id"
        class="slash-item pp-known-row"
        type="button"
        :title="p.root"
        @click="emit('select', p)"
      >
        <span class="slash-name">{{ p.name }}</span>
        <span class="slash-desc">{{ p.root }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
/* 弹层本体(.slash-menu card)与遮罩与 NotePicker 同款;目录浏览器要装地址栏+两层列表,高度放宽一截 */
.picker-mask {
  position: fixed;
  inset: 0;
  z-index: 29;
  background: rgba(20, 24, 33, 0.18);
}

.pp-menu {
  max-height: 400px;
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

/* 地址栏:上一级(定宽) + 路径(占满) + 选定(主按钮) */
.pp-bar {
  display: flex;
  gap: 6px;
  padding: 2px 4px 6px;
}

.pp-address {
  min-width: 0;
  flex: 1;
  font-size: 12.5px;
}

.pp-up {
  flex: 0 0 auto;
  padding: 4px 9px;
}

.pp-pick {
  flex: 0 0 auto;
  font-size: 12.5px;
  padding: 4px 10px;
  white-space: nowrap;
}

.pp-error {
  margin: 0 6px 4px;
  color: var(--err);
  font-size: 12px;
}

.pp-dir .pp-dir-icon {
  margin-right: 2px;
}

.pp-known {
  margin-top: 4px;
  padding-top: 4px;
  border-top: 1px solid var(--line);
}

.pp-known-row .slash-desc {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>