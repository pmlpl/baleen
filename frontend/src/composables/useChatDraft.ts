/**
 * 会话草稿 + URL 同步(2026-11-29 从 QaView 拆出,石头③)。
 *
 * 只做两件小事,但它们是「切会话不丢草稿」与「刷新能回到同一会话」的全部实现:
 * - 草稿按会话存 localStorage(DRAFT_KEY_PREFIX + 会话 id,新会话用 'new')
 * - 会话 id 同步到 URL 查询串 ?session=N
 *
 * 草稿随打字持久化;picker/slash 模式下输入框被复用为筛选/命令词,不存。
 * ⚠️ slashOpen 不能当唯一判据:它在 @input 的 updateSlash 里才置位,而 v-model 的
 * 赋值监听先于 updateSlash 执行,watch 的 flush 可能落在两者之间的窗口里(C2 探针
 * 实测:fill 整词与逐字键入都复现)——窗口内 slashOpen 仍是 false,命令词会被当草稿
 * 写进 localStorage,之后 /新对话 一执行,loadDraft() 又把命令词还原进输入框。
 * 所以再加一道值判据:以 / 开头的输入就是命令词(updateSlash 对每个输入事件都会
 * 重算 slashOpen = startsWith('/')),一律不存,不依赖置位时序。
 */

import { watch, type Ref } from 'vue'
import type { RouteLocationNormalizedLoaded, Router } from 'vue-router'

const DRAFT_KEY_PREFIX = 'baleen-qa-draft::'

export interface DraftDeps {
  input: Ref<string>
  currentSessionId: Ref<number | null>
  /** 笔记选择器开着时输入框被复用为筛选词 */
  notePicker: Ref<boolean>
  slashOpen: Ref<boolean>
  router: Router
  route: RouteLocationNormalizedLoaded
}

export function useChatDraft(deps: DraftDeps) {
  const { input, currentSessionId, notePicker, slashOpen, router, route } = deps

  /** 当前会话对应的草稿 key;新会话(未落库)用 'new' */
  function draftKey(): string {
    return DRAFT_KEY_PREFIX + (currentSessionId.value === null ? 'new' : String(currentSessionId.value))
  }

  /** 恢复当前会话的输入草稿(挂载/openSession/startNew 时调用) */
  function loadDraft(): void {
    let saved = ''
    try {
      saved = localStorage.getItem(draftKey()) ?? ''
    } catch {
      /* storage 禁用/满:跳过恢复,不影响主流程 */
    }
    input.value = saved
  }

  watch(input, () => {
    if (notePicker.value || slashOpen.value || input.value.startsWith('/')) return
    try {
      localStorage.setItem(draftKey(), input.value)
    } catch {
      /* storage 禁用/满:跳过持久化 */
    }
  })

  /** 会话 id 同步到 URL(?session=N):刷新/分享都能回到同一会话 */
  function syncSessionUrl(id: number | null): void {
    void router.replace({
      query: { ...route.query, session: id === null ? undefined : String(id) },
    })
  }

  return { loadDraft, syncSessionUrl, draftKey }
}
