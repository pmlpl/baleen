/**
 * 会话管理(2026-11-29 从 QaView 拆出,石头③)。
 *
 * 侧栏列表 / 打开会话 / 新会话 / 重命名回传 / 删除回传 —— 与聊天主流程只在
 * 「当前会话是哪个」相交,所以整体收进一个 composable,页面只留装配。
 *
 * 打开会话的滚动策略(主人 2026-11-29:「打开会话停在顶部要自己滚」):
 * 渲染器是异步的,渲染完会把列表撑高,只调一次 scrollBottom 就被撑回中间 ——
 * 所以渲染完 + 双帧后各钉一次。渲染器对已渲染块幂等,重复调用安全。
 */

import { nextTick, type Ref } from 'vue'

import { ApiError, describeApiError } from '../api/http'
import { getSession, listSessions, type QaSessionItem } from '../api/qa'
import type { ChatMessage } from './useChatSend'
import { renderDemosIn } from '../utils/demo'
import { renderMermaidIn } from '../utils/mermaid'
import { renderMindmapsIn } from '../utils/mindmap'
import { renderSvgsIn } from '../utils/svg'

export interface ChatSessionsDeps {
  sessions: Ref<QaSessionItem[]>
  currentSessionId: Ref<number | null>
  messages: Ref<ChatMessage[]>
  errorText: Ref<string>
  sending: Ref<boolean>
  loadingSession: Ref<boolean>
  msgListEl: Ref<HTMLElement | null>
  referencedNotes: Ref<{ id: number; title: string }[]>
  attachments: Ref<{ name: string; text: string }[]>
  imageAttachments: Ref<{ name: string; mime: string; data_url: string }[]>
  /** 本会话选用的项目(ADR 0011):新对话清空,打开会话按 detail 回显 */
  activeProject: Ref<{ id: number; name: string } | null>
  cancelNotePlan: () => void
  loadDraft: () => void
  scrollBottom: () => void
  syncSessionUrl: (id: number | null) => void
}

export function useChatSessions(deps: ChatSessionsDeps) {
  const {
    sessions,
    currentSessionId,
    messages,
    errorText,
    sending,
    loadingSession,
    msgListEl,
    referencedNotes,
    attachments,
    imageAttachments,
    activeProject,
    cancelNotePlan,
    loadDraft,
    scrollBottom,
    syncSessionUrl,
  } = deps

  async function refreshSessions(): Promise<void> {
    try {
      sessions.value = (await listSessions()).items
    } catch {
      /* 侧栏拉取失败不打断聊天主流程 */
    }
  }

  function startNew(): void {
    currentSessionId.value = null
    messages.value = []
    errorText.value = ''
    referencedNotes.value = []
    attachments.value = []
    imageAttachments.value = []
    activeProject.value = null // 新对话不带项目(要带再从「📁」选)
    cancelNotePlan()
    loadDraft() // 新会话恢复自己的草稿
    syncSessionUrl(null)
  }

  async function openSession(id: number): Promise<void> {
    if (sending.value) return
    loadingSession.value = true
    errorText.value = ''
    try {
      const detail = await getSession(id)
      currentSessionId.value = detail.id
      messages.value = detail.messages
      // 回显这个会话选用的项目(ADR 0011):detail 带了 id+name(v49),「📁」chip 才不会丢
      activeProject.value =
        detail.active_project_id !== null
          ? { id: detail.active_project_id, name: detail.active_project_name ?? '' }
          : null
      syncSessionUrl(id)
      loadDraft() // 恢复这个会话自己的输入草稿
      scrollBottom()
      // 历史消息里可能有 mermaid 图 / SVG 插图。渲染器是异步的,渲染完会把列表撑高,
      // 只调一次 scrollBottom 就被撑回中间 —— 所以渲染完 + 双帧后各钉一次。
      await nextTick()
      if (msgListEl.value !== null) {
        await Promise.all([
          renderDemosIn(msgListEl.value),
          renderMermaidIn(msgListEl.value),
          renderMindmapsIn(msgListEl.value),
          renderSvgsIn(msgListEl.value),
        ])
        await nextTick()
        scrollBottom()
        await new Promise<void>((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
        )
        scrollBottom()
      }
    } catch (error) {
      // 旧会话可能已被保留策略清理(每用户只留最近 50 个;别的标签页里建新会话会顶掉它):
      // 落到新对话并给一句人话,别让用户对着「接口还没就绪」猜
      if (error instanceof ApiError && error.status === 404) {
        startNew()
        errorText.value = '这个会话已被清理(系统只保留最近 50 个会话),已开新对话。'
        return
      }
      errorText.value = describeApiError(error)
    } finally {
      loadingSession.value = false
    }
  }

  /**
   * 重命名成功:只改本地那一行。后端刻意不刷 updated_at(位次不动),
   * 所以无需重拉列表 —— 这也是侧栏把它作为事件回传而非直接改 prop 的原因。
   */
  function onSessionRenamed(id: number, title: string): void {
    const row = sessions.value.find((s) => s.id === id)
    if (row !== undefined) row.title = title
  }

  /** 会话已删除:若删的是当前会话则回到新对话,然后重拉列表让位次补齐 */
  async function onSessionDeleted(id: number): Promise<void> {
    if (currentSessionId.value === id) startNew()
    await refreshSessions()
  }

  return {
    refreshSessions,
    startNew,
    openSession,
    onSessionRenamed,
    onSessionDeleted,
  }
}
