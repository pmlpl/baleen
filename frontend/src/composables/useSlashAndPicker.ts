/**
 * 斜杠命令 + 引用笔记选择器(2026-11-29 从 QaView 拆出,石头③)。
 *
 * 两块 UI 组件早已拆走(components/SlashMenu.vue、components/NotePicker.vue),
 * 但**共享同一个输入框**——开关/过滤/键盘路由/草稿交接仍留在页面逻辑里,本文件收编它们。
 *
 * 斜杠命令(**只留唯一入口的**,主人 2026-11-25 铁律「不重叠功能和内容」):
 * 已删 `/新对话`(侧栏「+ 新对话」按钮)与 `/导出`(会话行右键菜单),
 * 它们各自已有别的入口,留着就是同一功能的第二个入口。
 */

import { computed, type Ref } from 'vue'

import { listNotes } from '../api/notes'
import type { NoteListItem } from '../api/notes'

export interface ChatCommand {
  name: string
  desc: string
  keywords: string[]
  run: () => void
}

export interface NoteRef {
  id: number
  title: string
}

export interface SlashDeps {
  input: Ref<string>
  slashOpen: Ref<boolean>
  slashActive: Ref<number>
  notePicker: Ref<boolean>
  pickerNotes: Ref<NoteListItem[]>
  pickerLoading: Ref<boolean>
  referencedNotes: Ref<NoteRef[]>
  /** 页面动作注入(命令本体只是入口,真正的活住在会话/笔记域里) */
  saveAsNote: () => void | Promise<void>
}

export function useSlashAndPicker(deps: SlashDeps) {
  const {
    input,
    slashOpen,
    slashActive,
    notePicker,
    pickerNotes,
    pickerLoading,
    referencedNotes,
    saveAsNote,
  } = deps

  /** 进笔记选择器前的草稿:picker 复用输入框当筛选词,退出时还原 */
  let draftBeforePicker = ''
  let pickerSeq = 0

  // ---------------- 引用笔记(告诉 AI「在问什么」;检索仍会跑找关联笔记) ----------------

  function openNotePicker(): void {
    draftBeforePicker = input.value
    notePicker.value = true
    input.value = ''
    void loadPickerNotes('')
  }

  function closeNotePicker(): void {
    notePicker.value = false
    pickerNotes.value = []
    input.value = draftBeforePicker // 还原进 picker 前的草稿
  }

  function toggleNoteRef(note: NoteRef): void {
    const idx = referencedNotes.value.findIndex((r) => r.id === note.id)
    if (idx >= 0) referencedNotes.value.splice(idx, 1)
    else referencedNotes.value.push(note)
  }

  /** 从选择器选中一篇笔记:回填引用 chip → 关选择器(还原草稿) → 清输入。
   * 列表点击(NotePicker 的 select 事件)与 Enter 选第一篇走同一条路。 */
  function pickNote(note: NoteRef): void {
    toggleNoteRef(note)
    closeNotePicker()
    input.value = ''
  }

  function removeNoteRef(id: number): void {
    referencedNotes.value = referencedNotes.value.filter((r) => r.id !== id)
  }

  /** 输入文字 → 按标题筛笔记(300ms 防抖;过期响应丢弃) */
  async function loadPickerNotes(query: string): Promise<void> {
    const seq = ++pickerSeq
    pickerLoading.value = true
    try {
      const resp = await listNotes({ q: query === '' ? undefined : query, limit: 8 })
      if (seq !== pickerSeq) return
      pickerNotes.value = resp.items
    } catch {
      if (seq === pickerSeq) pickerNotes.value = []
    } finally {
      if (seq === pickerSeq) pickerLoading.value = false
    }
  }

  let pickerDebounce: ReturnType<typeof setTimeout> | undefined

  function onPickerInput(): void {
    if (!notePicker.value) return
    if (pickerDebounce !== undefined) clearTimeout(pickerDebounce)
    pickerDebounce = setTimeout(() => {
      void loadPickerNotes(input.value.trim())
    }, 300)
  }

  /** 选择器开着时:Enter 选第一篇,Esc 关闭;不发送消息 */
  function onPickerKeydown(event: KeyboardEvent): void {
    if (!notePicker.value) return
    if (event.key === 'Escape') {
      event.preventDefault()
      closeNotePicker()
      return
    }
    if (event.key === 'Enter') {
      event.preventDefault()
      const first = pickerNotes.value[0]
      if (first !== undefined) {
        pickNote({ id: first.id, title: first.title })
      }
    }
  }

  // ---------------- 斜杠命令 ----------------

  const CHAT_COMMANDS: ChatCommand[] = [
    {
      name: '/存为笔记',
      desc: '分析本次对话,给出生成选项',
      keywords: ['笔记', '存', '整理', 'note'],
      run: () => {
        void saveAsNote()
      },
    },
    {
      name: '/检索',
      desc: '找一篇笔记引用到提问,AI 直接围绕它回答',
      keywords: ['检索', '引用', '搜索', '找', 'search'],
      run: () => {
        openNotePicker()
      },
    },
  ]

  /** 按命令名或关键词过滤;query 为空时展示全部 */
  const slashMatches = computed<ChatCommand[]>(() => {
    const query = input.value.slice(1).trim().toLowerCase()
    if (query === '') return CHAT_COMMANDS
    return CHAT_COMMANDS.filter(
      (c) =>
        c.name.toLowerCase().includes(query) || c.keywords.some((k) => k.toLowerCase().includes(query)),
    )
  })

  function closeSlash(): void {
    slashOpen.value = false
    slashActive.value = 0
  }

  function updateSlash(): void {
    if (notePicker.value) return // 笔记选择器开着时输入的是筛选词,不再拉起命令菜单
    slashOpen.value = input.value.startsWith('/')
    slashActive.value = 0
  }

  function executeSlash(cmd: ChatCommand): void {
    // 先清输入再关菜单:此刻 slash 还开着,watch 不会把空串写进草稿(保住原本的问题草稿)
    input.value = ''
    closeSlash()
    cmd.run()
  }

  /** 菜单打开时接管方向键/回车/Tab/Esc;Enter 不再提交表单 */
  function onSlashKeydown(event: KeyboardEvent): void {
    if (!slashOpen.value) return
    const matches = slashMatches.value
    if (event.key === 'Escape') {
      closeSlash()
      return
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      if (matches.length > 0) slashActive.value = (slashActive.value + 1) % matches.length
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      if (matches.length > 0) {
        slashActive.value = (slashActive.value - 1 + matches.length) % matches.length
      }
      return
    }
    if (event.key === 'Enter' || event.key === 'Tab') {
      event.preventDefault()
      const picked = matches[slashActive.value]
      if (picked !== undefined) executeSlash(picked)
    }
  }

  return {
    // 引用笔记选择器
    openNotePicker,
    closeNotePicker,
    pickNote,
    removeNoteRef,
    loadPickerNotes,
    onPickerInput,
    onPickerKeydown,
    // 斜杠命令
    slashMatches,
    closeSlash,
    updateSlash,
    executeSlash,
    onSlashKeydown,
  }
}
