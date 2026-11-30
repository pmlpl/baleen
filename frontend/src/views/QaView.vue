<script setup lang="ts">
/**
 * 问答页(聊天式多轮)·单列对话流:出血形态——整页就是一张摊满视口的宣纸(App.vue
 * stage--bleed 撤掉桌面留白并钳住视口高度),左书签绳(会话)、中间通栏对话列
 * (两侧只留 24px 呼吸边距;AI 回答文章式排版无气泡;用户提问右对齐轻量块,
 * 衬线+右缘朱砂细线)、底浅纸墨槽(输入,不再是大面积黑)。
 * 纸面高度钳在视口内,消息区 flex 撑满并内部滚动,输入栏永久钉在视口底部;
 * 思考状态复用输入区上方的状态行,不再插临时占位行进正文流。
 * assistant 消息渲染 markdown,出处只折叠在文末;点正文 [n]/[W n] 徽章 = 直接跳该出处
 * (库内笔记本页打开靠 keep-alive 保住对话,联网出处开新窗)。
 * 「缓存 xx%」是前缀缓存的会话平均命中率(Σhit/Σ(hit+miss)),首问没有缓存数据时不显示。
 * 数据全部来自 API(会话/消息已落库),本地 ref 不用 store,不引第三方库。
 *
 * 逻辑分层(2026-11-29 石头③拆分,页面只留编排与模板绑定):
 * - ``composables/useChatSend``  消息收发与 SSE 流式
 * - ``composables/useChatSessions`` 会话列表/打开/新建/重命名/删除
 * - ``composables/useSlashAndPicker`` 斜杠命令 + 引用笔记选择器
 * - ``composables/useChatAttach`` 对话附件(文档/图片两条通道)
 * - ``composables/useChatDraft`` 草稿持久化 + 会话 id 同步 URL
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { describeApiError } from '../api/http'
import { planSessionNote, saveSessionNote } from '../api/qa'

import type { NoteListItem } from '../api/notes'
import type {
  ChatAttachment,
  ChatImageAttachment,
  NotePlanResponse,
  QaSessionItem,
  SaveNoteRequest,
} from '../api/qa'
import { browsePath, createProject, listProjects, setSessionProject } from '../api/projects'
import type { BrowseResult, ProjectItem } from '../api/projects'
import { renderMarkdown } from '../utils/markdown'

import NotePicker from '../components/NotePicker.vue'
import ProjectPicker from '../components/ProjectPicker.vue'
import SessionSidebar from '../components/SessionSidebar.vue'
import SlashMenu from '../components/SlashMenu.vue'
import { useChatAttach } from '../composables/useChatAttach'
import { useChatDraft } from '../composables/useChatDraft'
import { useChatSend, type ChatMessage } from '../composables/useChatSend'
import { useChatSessions } from '../composables/useChatSessions'
import { useSlashAndPicker, type NoteRef } from '../composables/useSlashAndPicker'

const TOP_K = 5

const router = useRouter()
const route = useRoute()

const sessions = ref<QaSessionItem[]>([])
const currentSessionId = ref<number | null>(null)

// v37 起纸篓是后端软删除(status='archived'),而**所有检索查询本来就过滤
// status='active'** —— 纸篓里的笔记不可能被命中,所以原先那个「篓」标已无意义,删除。


const messages = ref<ChatMessage[]>([])
const input = ref('')
const sending = ref(false)
/** 引用/附件 chips 嵌进输入框后,真输入框藏在壳里;点壳的空白处要把它聚焦回来 */
const qaInputEl = ref<HTMLInputElement | null>(null)

function focusQaInput(): void {
  qaInputEl.value?.focus()
}

/**
 * 输入框里的「/」钮:等同于用户手打一个斜杠 —— 写入同一个 input,
 * 再走 updateSlash 把菜单打开,后续键盘路由与手打完全一致。
 * 草稿不用管:input 的 watch 已有「/ 开头一律不落盘」的值判据。
 */
function openSlashFromButton(): void {
  input.value = '/'
  updateSlash()
  focusQaInput()
}
const errorText = ref('')
const loadingSession = ref(false)
/** 交互式存笔记:主题计划(非 null 时输入框区域变成选项卡) */
const notePlan = ref<NotePlanResponse | null>(null)
const planningNote = ref(false)
const executingNote = ref(false)
const noteCustomMode = ref(false)
const noteCustomText = ref('')

// ---------------- 对话附件(参考文件给 AI 看,不入库) ----------------

const attachFileInput = ref<HTMLInputElement | null>(null)
/** 已挂的文本附件 chips;随下一次提问发给后端,发送后清空(与引用笔记同口径) */
const attachments = ref<ChatAttachment[]>([])
/** 已挂的图片附件 chips(走视觉通道);与文本附件同消耗口径 */
const imageAttachments = ref<ChatImageAttachment[]>([])

const { removeAttachment, removeImageAttachment, onAttachPicked, onChatDrop } = useChatAttach({
  attachments,
  imageAttachments,
  errorText,
})

// ---------------- 斜杠命令与引用笔记 ----------------

const slashOpen = ref(false)
const slashActive = ref(0)

/** 已引用的笔记 chips;随下一次提问发给后端 */
const referencedNotes = ref<NoteRef[]>([])
/** 笔记选择器开着时,输入框变成筛选框,上方列出匹配笔记 */
const notePicker = ref(false)
const pickerNotes = ref<NoteListItem[]>([])
const pickerLoading = ref(false)

/** 项目选择器(「📁」按钮唤起):web 版目录浏览器(后端在本机,由它列目录) */
const projectPicker = ref(false)
const projects = ref<ProjectItem[]>([])
/** 本会话选用的项目;null = 纯问答。
 *  已有会话立即落库;新会话(还没发过消息)暂存,首问创建会话时随 project_id 带上(v49)。 */
const activeProject = ref<ProjectItem | null>(null)
const browse = ref<BrowseResult | null>(null)
const browsing = ref(false)
const browseError = ref('')
const selectingFolder = ref(false)

async function loadBrowse(path: string | null): Promise<void> {
  browsing.value = true
  browseError.value = ''
  try {
    browse.value = await browsePath(path ?? '')
  } catch (error) {
    browseError.value = describeApiError(error)
  } finally {
    browsing.value = false
  }
}

async function openProjectPicker(): Promise<void> {
  projectPicker.value = true
  if (browse.value === null) await loadBrowse(null)
  try {
    projects.value = await listProjects()
  } catch (error) {
    errorText.value = describeApiError(error)
  }
}

/** 选用/取消:已有会话立即 PATCH 落库;新会话只暂存(首问生效) */
async function pickProject(project: ProjectItem | null): Promise<void> {
  projectPicker.value = false
  if (currentSessionId.value !== null) {
    try {
      activeProject.value = await setSessionProject(
        currentSessionId.value,
        project === null ? null : project.id,
      )
    } catch (error) {
      errorText.value = describeApiError(error)
    }
    return
  }
  activeProject.value = project
}

/** 浏览器里「选定此文件夹」:建项目(名称自动=文件夹名)并选中;
 *  已经添加过的(400)不报错,直接选中那一条 */
async function pickFolder(root: string): Promise<void> {
  if (selectingFolder.value || root === '') return
  selectingFolder.value = true
  try {
    const created = await createProject(root)
    projects.value = [created, ...projects.value]
    await pickProject(created)
  } catch {
    const hit = (await listProjects()).find((p) => p.root === root)
    if (hit !== undefined) await pickProject(hit)
    else browseError.value = `这个文件夹添加不了:${root}`
  } finally {
    selectingFolder.value = false
  }
}

// ---------------- 输入历史(↑ 召回上一条发送内容,↓ 回到草稿) ----------------

const sentHistory = ref<string[]>([])
const historyIndex = ref(-1)
let draftBeforeRecall = ''

function onHistoryKeydown(event: KeyboardEvent): void {
  if (event.key === 'ArrowUp') {
    if (sentHistory.value.length === 0) return
    if (historyIndex.value === -1) {
      draftBeforeRecall = input.value // 开始回溯前记住草稿
      historyIndex.value = sentHistory.value.length
    }
    if (historyIndex.value === 0) return // 已到最早一条
    historyIndex.value -= 1
    input.value = sentHistory.value[historyIndex.value] ?? ''
    event.preventDefault()
  } else if (event.key === 'ArrowDown') {
    if (historyIndex.value === -1) return // 不在回溯中,放行给光标
    if (historyIndex.value < sentHistory.value.length - 1) {
      historyIndex.value += 1
      input.value = sentHistory.value[historyIndex.value] ?? ''
    } else {
      historyIndex.value = -1
      input.value = draftBeforeRecall // 回到未发送前的草稿
    }
    event.preventDefault()
  }
}

/** 输入框键盘统一入口:笔记选择器 → 命令菜单 → 空输入 Backspace 删 chip → 历史回溯(前者拦截了就不往后传) */
function onInputKeydown(event: KeyboardEvent): void {
  // picker 优先:开着时 Esc 关的是 picker,不会先被 slash 菜单吃掉
  if (notePicker.value) {
    onPickerKeydown(event)
    if (event.defaultPrevented) return
  }
  if (slashOpen.value) {
    onSlashKeydown(event)
    if (event.defaultPrevented) return
  }
  // 输入框为空时 Backspace 从后往前删 chip:图片 → 文本附件 → 引用笔记
  if (event.key === 'Backspace' && input.value === '' && !notePicker.value && !slashOpen.value) {
    if (imageAttachments.value.length > 0) {
      imageAttachments.value.pop()
      event.preventDefault()
      return
    }
    if (attachments.value.length > 0) {
      attachments.value.pop()
      event.preventDefault()
      return
    }
    if (referencedNotes.value.length > 0) {
      referencedNotes.value.pop()
      event.preventDefault()
      return
    }
  }
  onHistoryKeydown(event)
}

const msgListEl = ref<HTMLElement | null>(null)

/** 思考计时:发问到收到第一个 delta 之间的秒数(让长等待看得见进展) */
const thinkingSec = ref(0)
let thinkingTimer: ReturnType<typeof setInterval> | undefined

function startThinkingTimer(): void {
  stopThinkingTimer()
  thinkingSec.value = 0
  thinkingTimer = setInterval(() => {
    thinkingSec.value += 1
  }, 1000)
}

function stopThinkingTimer(): void {
  if (thinkingTimer !== undefined) {
    clearInterval(thinkingTimer)
    thinkingTimer = undefined
  }
}

/** 已开始输出正文(收到首个 delta)→ 不再显示「思考中」 */
const streamingStarted = ref(false)
// agent 工具轮进度(status 事件,ADR 0010 v33):正文开始前显示「正在换词检索…/联网搜索…」
const agentStatus = ref('')

/** 本轮正在用的模型(meta 事件带来,回答完成后由 lastModel 接管) */
const pendingModel = ref<string | null>(null)

/** 最近一条助手消息用的模型(后端返回 model 字段);null = 还没有回答 */
const lastModel = computed<string | null>(() => {
  for (let i = messages.value.length - 1; i >= 0; i -= 1) {
    const m = messages.value[i]
    if (m.role === 'assistant' && m.model) return m.model
  }
  return null
})

/** 与 messages 一一对应的 assistant 消息 HTML(渲染器内部先 HTML 转义) */
const rendered = computed(() =>
  messages.value.map((m) => (m.role === 'assistant' ? renderMarkdown(m.content) : '')),
)

/** 会话级缓存命中率,分桶口径(token 加权 Σhit/Σ(hit+miss)):
 * - overall: 全部轮——真金白银的利用率
 * - kb: 纯库内轮——单次调用为主,无轮内命中稀释;首轮冷启动必 miss(空窗超缓存有效期+无历史
 *   可命中),每轮 fresh 检索块与上轮答案重放也是新字节;短会话样本少易被首轮拖低,
 *   真实水平看长会话逐轮爬升(实测 85~97%)
 * - web: 联网轮——每轮现抓网页内容天然未命中;但 agent 多次调用会把同一块 fresh 内容
 *   先计 miss 再计 hit,表面值反而偏高(命中是真金白银,不代表联网轮缓存做得更好)
 * 联网判定:出处带 url(库内出处 url=null)或 agent trace 有 search_web 步骤
 * (搜了但最终没引网页也算联网轮——稀释发生在内容进上下文那一刻,不看引没引)。
 * 旧注释「联网轮双 0 不进分母」是决策树时代行为,agent 模式联网轮带 miss 进分母,
 * 这正是要分桶的原因。桶里没有任何带缓存数据的轮 → 该桶 null */
const cacheRateBuckets = computed<{ overall: number | null; kb: number | null; web: number | null }>(
  () => {
    const all = [0, 0]
    const kb = [0, 0]
    const web = [0, 0]
    for (const m of messages.value) {
      if (m.role !== 'assistant') continue
      const isWeb =
        m.citations.some((c) => c.url !== null) ||
        (m.agent_trace?.some((s) => s.tool === 'search_web') ?? false)
      const bucket = isWeb ? web : kb
      bucket[0] += m.cache_hit_tokens
      bucket[1] += m.cache_miss_tokens
      all[0] += m.cache_hit_tokens
      all[1] += m.cache_miss_tokens
    }
    const rate = (hit: number, mis: number) => (hit + mis > 0 ? hit / (hit + mis) : null)
    return { overall: rate(all[0], all[1]), kb: rate(kb[0], kb[1]), web: rate(web[0], web[1]) }
  },
)

const avgCacheRate = computed<number | null>(() => cacheRateBuckets.value.overall)

/** 两桶都有数据才显示分层——单桶会话(全联网/全库内)总数即桶数,无对比意义 */
const cacheRateSplit = computed<string | null>(() => {
  const { kb, web } = cacheRateBuckets.value
  if (kb === null || web === null) return null
  return `库内轮 ${(kb * 100).toFixed(1)}% · 联网轮 ${(web * 100).toFixed(1)}%`
})

const hasAssistantMessage = computed(() => messages.value.some((m) => m.role === 'assistant'))

/** 状态行显示哪个模型:作答中显示本轮的,否则显示上一条回答用的 */
const displayModel = computed<string | null>(() => pendingModel.value ?? lastModel.value)

function scrollBottom(): void {
  void nextTick(() => {
    const el = msgListEl.value
    if (el !== null) el.scrollTop = el.scrollHeight
  })
}

// ── 对话帧:每个提问一帧,右侧轨道点一下跳到那一轮(找历史内容不再滚轮考古) ──
const frames = computed(() =>
  messages.value
    .map((m, i) => ({
      i,
      isUser: m.role === 'user',
      snippet: m.content.replace(/\s+/g, ' ').slice(0, 40),
    }))
    .filter((f) => f.isUser),
)
/** 当前所在轮(滚动时算,朱砂高亮那一帧) */
const nowFrame = ref(-1)

function jumpToFrame(index: number): void {
  const el = document.getElementById(`qa-leaf-${index}`)
  if (el === null) return
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

let frameScrollTimer: number | null = null
function onWeaveScroll(): void {
  if (frameScrollTimer !== null) return // 节流:120ms 算一次就够
  frameScrollTimer = window.setTimeout(() => {
    frameScrollTimer = null
    const root = msgListEl.value
    if (root === null) return
    const rootBottom = root.getBoundingClientRect().bottom
    let now = -1
    for (const f of frames.value) {
      const el = document.getElementById(`qa-leaf-${f.i}`)
      if (el === null) continue
      // 该轮提问已滚过视口下缘以上 → 它是「当前所在轮」;取最后一个满足的
      if (el.getBoundingClientRect().top < rootBottom - 160) now = f.i
    }
    nowFrame.value = now
  }, 120)
}

// ---------------- 存笔记(交互式:先出主题计划,再按用户选项生成) ----------------

/** 阶段4(D2=B):把当前会话整理成 Markdown 笔记,落 notes_out/ 并提交入库 */
async function saveAsNote(): Promise<void> {
  if (planningNote.value || executingNote.value || currentSessionId.value === null) return
  planningNote.value = true
  errorText.value = ''
  try {
    notePlan.value = await planSessionNote(currentSessionId.value)
    noteCustomMode.value = false
    noteCustomText.value = ''
  } catch (error) {
    errorText.value = describeApiError(error)
  } finally {
    planningNote.value = false
  }
}

function cancelNotePlan(): void {
  notePlan.value = null
  noteCustomMode.value = false
  noteCustomText.value = ''
}

/** 按用户选的方案生成;结果以助手气泡反馈,输入框恢复 */
async function executeNotePlan(req: SaveNoteRequest): Promise<void> {
  if (executingNote.value || currentSessionId.value === null) return
  executingNote.value = true
  errorText.value = ''
  try {
    const r = await saveSessionNote(currentSessionId.value, req)
    const names = r.notes.map((n) => `《${n.title}》`).join('、')
    const summary =
      r.notes.length > 1
        ? `已按主题生成 ${r.notes.length} 篇笔记:${names}。全部提交入库,可在笔记库查看。`
        : `已生成笔记 ${r.note_file}(整理 ${r.organized_chars} 字,已提交入库)。`
    messages.value.push({
      id: -Date.now(),
      role: 'assistant',
      content: summary,
      citations: [],
      model: null,
      cost_tokens: 0,
      cache_hit_rate: null,
      cache_hit_tokens: 0,
      cache_miss_tokens: 0,
    })
    cancelNotePlan()
    scrollBottom()
  } catch (error) {
    errorText.value = describeApiError(error)
  } finally {
    executingNote.value = false
  }
}

const { onPickerKeydown, onPickerInput, onSlashKeydown, slashMatches, updateSlash, executeSlash, closeNotePicker, pickNote, removeNoteRef } =
  useSlashAndPicker({
    input,
    slashOpen,
    slashActive,
    notePicker,
    pickerNotes,
    pickerLoading,
    referencedNotes,
    saveAsNote,
  })

const { loadDraft, syncSessionUrl } = useChatDraft({
  input,
  currentSessionId,
  notePicker,
  slashOpen,
  router,
  route,
})

const { refreshSessions, startNew, openSession, onSessionRenamed, onSessionDeleted } = useChatSessions({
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
})

onBeforeUnmount(() => {
  stopThinkingTimer()
})

onMounted(() => {
  void refreshSessions()
  // URL 带了 ?session=N → 直接恢复那个会话(草稿在 openSession 里恢复)
  const sid = Number(route.query.session)
  if (Number.isFinite(sid) && sid > 0) void openSession(sid)
  else loadDraft() // 没指定会话 → 恢复新会话草稿
})

/**
 * 发送一问:乐观上屏 → SSE 流式增量 → 结束/失败收尾。
 *
 * 逻辑整体住在 ``composables/useChatSend.ts``(2026-11-26 拆出):
 * 它读写 16 个本页状态,拆组件会变成 16 个 prop 的管道,所以用 composable
 * 共享同一份 ref。这里只留装配 —— 传入本页的 ref 与局部回调,
 * 模板里的 ``@submit.prevent="send()"`` 保持不变。
 */
const { send: sendChat } = useChatSend({
  input,
  sending,
  slashOpen,
  errorText,
  messages,
  currentSessionId,
  pendingModel,
  streamingStarted,
  agentStatus,
  sentHistory,
  historyIndex,
  referencedNotes,
  attachments,
  imageAttachments,
  activeProject,
  msgListEl,
  startThinkingTimer,
  stopThinkingTimer,
  scrollBottom,
  syncSessionUrl,
  startNew,
  refreshSessions,
})

function send(): void {
  void sendChat(TOP_K)
}

function openNote(noteId: number): void {
  void router.push(`/notes/${noteId}`)
}

/** 库内出处跳笔记详情;联网出处开新窗口 */
/**
 * 把 URL 显示成可读形式。
 *
 * 联网来源的地址里中文会被百分号编码(如 %E6%B8%AC%E8%AF%95),直接显示就是乱码。
 * 这里只用 decodeURI 还原可读字符;长度交给 CSS 截断(两行 + 省略号),
 * 完整地址挂在 title 上,鼠标悬停可见。
 *
 * 用 decodeURI 而非 decodeURIComponent:后者会把 %2C %2F 这类保留字也解掉,
 * 可能破坏 URL 结构。
 */
function prettyUrl(raw: string): string {
  try {
    return decodeURI(raw)
  } catch {
    // 非法百分号序列(如裸 % 的路径)→ 原样显示,不能让美化把链接搞坏
    return raw
  }
}

function openCitation(c: { note_id: number | null; url: string | null }): void {
  if (c.url !== null) {
    window.open(c.url, '_blank', 'noopener')
    return
  }
  if (c.note_id !== null) openNote(c.note_id)
}

/** 答案正文点击委托:点 [n]/[W n] 徽章 → 直接跳到该出处(库内笔记本页打开,联网出处开新窗) */
function onAnswerClick(m: ChatMessage, event: MouseEvent): void {
  // 图片灯箱(封面批同日尾巴):md-img 点开放大——与 NoteView 同一套 .img-lightbox
  const img = (event.target as HTMLElement | null)?.closest<HTMLImageElement>('.md-img')
  if (img != null && img.src !== '') {
    event.preventDefault()
    lightboxSrc.value = img.src
    return
  }
  const refEl = (event.target as HTMLElement | null)?.closest('.cite-ref')
  if (!(refEl instanceof HTMLElement)) return
  const raw = refEl.dataset.cite ?? ''
  if (raw === '') return
  const n = Number(raw.startsWith('W') ? raw.slice(1) : raw)
  if (!Number.isFinite(n)) return
  const citation = m.citations.find((c) => c.n === n)
  if (citation !== undefined) openCitation(citation)
}

/** 灯箱状态与关闭(NoteView 同款;样式在全局 styles.css 两页共用) */
const lightboxSrc = ref<string | null>(null)

function closeLightbox(): void {
  lightboxSrc.value = null
}
</script>


<template>
  <section class="page qa-page">
    <div class="qa-layout manuscript">
      <!-- 侧栏(会话列表/搜索/右键菜单/重命名)已拆成组件:
           它只操作列表自身,与聊天主流程仅通过「打开哪条会话」相连 -->
      <SessionSidebar
        :sessions="sessions"
        :current-session-id="currentSessionId"
        :sending="sending"
        @new="startNew"
        @open="openSession"
        @renamed="onSessionRenamed"
        @deleted="onSessionDeleted"
        @error="errorText = $event"
      />


      <div class="chat-main" @dragover.prevent @drop.prevent="onChatDrop">
        <!-- 新对话空态:只留一句「问什么」。操作入口不进这里 ——
             命令菜单靠输入框里的「/」钮、附件靠 📎,都在下面看得见 -->
        <div v-if="messages.length === 0 && !loadingSession" class="qa-empty">
          <p class="qa-empty-title">问点什么吧</p>
          <p class="qa-empty-sub">关于笔记库的问题,或任何想整理的资料</p>
        </div>
        <div v-else ref="msgListEl" class="msg-weave" @scroll.passive="onWeaveScroll">
          <!-- 单列对话流:问答同列按时间下行;问右对齐(朱砂缘),答通栏文章式 -->
          <div
            v-for="(m, i) in messages"
            :id="`qa-leaf-${i}`"
            :key="m.id"
            class="leaf"
            :class="m.role === 'user' ? 'leaf--note' : 'leaf--answer'"
          >
            <!-- 眉批:你的提问(衬线 + 朱砂问章),发出时带走的引用/附件跟在批注后 -->
            <template v-if="m.role === 'user'">
              <p class="note-text"><span class="note-seal" aria-hidden="true">问</span>{{ m.content }}</p>
              <div
                v-if="m.sent_extras !== undefined && (m.sent_extras.notes.length > 0 || m.sent_extras.files.length > 0 || m.sent_extras.images.length > 0)"
                class="note-extras"
              >
                <span
                  v-for="n in m.sent_extras.notes"
                  :key="`n${n.id}`"
                  class="note-chip"
                  :title="`引用了《${n.title}》`"
                >
                  《{{ n.title }}》
                </span>
                <span
                  v-for="f in m.sent_extras.files"
                  :key="`f${f}`"
                  class="note-chip"
                  :title="`附带了文件 ${f}`"
                >
                  {{ f }}
                </span>
                <span
                  v-for="im in m.sent_extras.images"
                  :key="`i${im.name}`"
                  class="note-chip note-chip--image"
                  :title="`附带了图片 ${im.name}`"
                >
                  <img class="note-chip-thumb" :src="im.data_url" alt="" />
                  {{ im.name }}
                </span>
              </div>
            </template>
            <!-- 正文:AI 回答文章式排版(无气泡),文末检索词 + 出处折叠 -->
            <template v-else>
              <p v-if="m.content === ''" class="muted leaf-waiting">正在落墨…</p>
              <template v-else>
                <p class="leaf-head"><span class="answer-seal" aria-hidden="true">答</span></p>
                <!-- 渲染器内部已先 HTML 转义,输出只含自己拼的标签,不是原文直接插进 DOM;
                     点击委托:点 [n]/[W n] 徽章 → 直接跳该出处 -->
                <article class="md answer-md" v-html="rendered[i]" @click="onAnswerClick(m, $event)" />
              </template>
              <p v-if="m.search_query" class="search-hint muted">
                检索词:{{ m.search_query }}
              </p>
              <details v-if="m.citations.length > 0" class="cite-fold" :open="i === messages.length - 1">
                <summary class="cite-summary">出处 {{ m.citations.length }} 条</summary>
                <ul class="cite-list">
                  <li
                    v-for="c in m.citations"
                    :key="c.n"
                    class="cite-item"
                    role="link"
                    tabindex="0"
                    @click="openCitation(c)"
                    @keydown.enter="openCitation(c)"
                  >
                    <span class="cite-n mono">{{ c.url !== null ? `[W${c.n}]` : `[${c.n}]` }}</span>
                    <span class="cite-title" :title="c.note_title">{{ c.note_title }}</span>
                    <span v-if="c.heading_path !== null" class="cite-path" :title="c.heading_path">
                      {{ c.heading_path }}
                    </span>
                    <span v-if="c.url !== null" class="cite-path" :title="prettyUrl(c.url)">
                      {{ prettyUrl(c.url) }}
                    </span>
                  </li>
                </ul>
              </details>
            </template>
          </div>
        </div>

        <!-- 对话帧:每个提问一枚帧点,点击跳到该轮;当前所在轮朱砂高亮。
             钉在对话列右侧可视区(不随滚动),长会话找历史内容不再滚轮考古 -->
        <nav v-if="frames.length >= 2" class="qa-frames" aria-label="对话帧导航">
          <button
            v-for="f in frames"
            :key="f.i"
            type="button"
            class="qa-frame"
            :class="{ 'qa-frame--now': f.i === nowFrame }"
            :title="f.snippet"
            @click="jumpToFrame(f.i)"
          />
        </nav>

        <p v-if="errorText !== ''" class="note note--error">{{ errorText }}</p>

        <!-- 附件文件选择器(隐藏,由 📎 按钮/拖放触发;仅文本类) -->
        <input
          ref="attachFileInput"
          class="visually-hidden"
          type="file"
          multiple
          accept=".txt,.md,.markdown,.json,.csv,.tsv,.xml,.yaml,.yml,.html,.htm,.css,.js,.mjs,.cjs,.ts,.jsx,.tsx,.py,.java,.c,.cpp,.cc,.h,.hpp,.rs,.go,.rb,.php,.sql,.sh,.bash,.zsh,.bat,.ps1,.ini,.toml,.cfg,.conf,.log,.env,.jpg,.jpeg,.png,.gif,.webp,.bmp,text/plain,text/markdown,application/json,text/csv,text/yaml,text/x-yaml,image/png,image/jpeg,image/gif,image/webp,image/bmp"
          aria-label="选择要附加的参考文件或图片"
          @change="onAttachPicked"
        />

        <!-- 思考中:复用输入区上方的状态行,不再往正文流插临时占位 -->
        <p v-if="sending && !streamingStarted" class="thinking-strip muted" aria-live="polite">
          <span class="thinking">思考中</span>
          <span class="thinking-dots" aria-hidden="true">…</span>
          <span v-if="thinkingSec > 0" class="thinking-sec">{{ thinkingSec }}s</span>
          <span v-if="pendingModel !== null" class="thinking-model">· {{ pendingModel }}</span>
          <span v-if="agentStatus !== ''" class="thinking-status">{{ agentStatus }}</span>
          <span v-if="thinkingSec >= 15" class="thinking-hint">（模型较慢，最长可能需要 2 分钟）</span>
        </p>

        <!-- 存笔记两段 LLM(提炼主题/生成笔记)的加载反馈,与思考中同一习语 -->
        <p v-if="planningNote || executingNote" class="thinking-strip muted" aria-live="polite">
          <span class="thinking">{{ planningNote ? '正在提炼可整理的主题' : '正在生成笔记' }}</span>
          <span class="thinking-dots" aria-hidden="true">…</span>
        </p>

        <!-- 交互式存笔记:选项卡取代输入框(最后一个选项是自己输入) -->
        <div v-if="notePlan !== null" class="note-plan card">
          <p class="np-title">
            这篇对话涉及 {{ notePlan.topics.length }} 个主题,想怎么整理?
            <span v-if="notePlan.suggestion === 'split'" class="muted np-hint">
              主题之间比较独立,建议拆开
            </span>
          </p>
          <div class="np-options">
            <button
              v-if="notePlan.topics.length > 1"
              class="np-option np-option--primary"
              type="button"
              :disabled="executingNote"
              @click="executeNotePlan({ mode: 'split' })"
            >
              拆成 {{ notePlan.topics.length }} 篇笔记
            </button>
            <button
              v-for="t in notePlan.topics"
              :key="t.id"
              class="np-option"
              type="button"
              :title="t.summary"
              :disabled="executingNote"
              @click="executeNotePlan({ mode: 'topics', topic_ids: [t.id] })"
            >
              只生成:{{ t.title }}
            </button>
            <button
              class="np-option"
              type="button"
              :disabled="executingNote"
              @click="executeNotePlan({ mode: 'single' })"
            >
              全部合成一篇
            </button>
            <button
              class="np-option np-option--custom"
              type="button"
              :disabled="executingNote"
              @click="noteCustomMode = !noteCustomMode"
            >
              都不满意,自己说
            </button>
          </div>
          <div v-if="noteCustomMode" class="np-custom">
            <textarea
              v-model="noteCustomText"
              class="input np-custom-input"
              rows="2"
              placeholder="说说你想怎么整理…(如:只要 axios 的部分 / 按项目拆成两篇)"
            />
            <div class="np-actions">
              <button class="btn btn--ghost" type="button" @click="noteCustomMode = false">
                返回选项
              </button>
              <button
                class="btn btn--primary"
                type="button"
                :disabled="noteCustomText.trim() === '' || executingNote"
                @click="executeNotePlan({ mode: 'split', instruction: noteCustomText.trim() })"
              >
                {{ executingNote ? '整理中…' : '按这个要求整理' }}
              </button>
            </div>
          </div>
          <button class="np-cancel" type="button" :disabled="executingNote" @click="cancelNotePlan">
            取消
          </button>
        </div>

        <form v-else class="chat-input chat-input--anchor" @submit.prevent="send">
          <!-- / 命令菜单(组件):开关/过滤/亮项在本页,选择与悬停经事件回传 -->
          <SlashMenu
            :open="slashOpen"
            :commands="slashMatches"
            :active="slashActive"
            @select="executeSlash"
            @hover="slashActive = $event"
          />
          <!-- /检索 的笔记选择器(组件):候选/筛选词在本页,关闭与选择经事件回传;
               全屏遮罩兜底「点外部也能退出」,菜单本体盖在遮罩之上 -->
          <NotePicker
            :open="notePicker"
            :notes="pickerNotes"
            :loading="pickerLoading"
            :query="input"
            @close="closeNotePicker"
            @select="pickNote"
          />
          <!-- 项目选择器:web 版目录浏览器(后端列目录),选定后整段会话带项目,
               AI 用 list_dir/read_file/grep_code 自己翻代码和文档 -->
          <ProjectPicker
            :open="projectPicker"
            :projects="projects"
            :browse="browse"
            :browsing="browsing"
            :browse-error="browseError"
            :selecting="selectingFolder"
            @close="projectPicker = false"
            @select="pickProject"
            @navigate="loadBrowse"
            @pick-folder="pickFolder"
          />
          <!-- 输入壳:chips 和文字同框(用户视角 = 文件圆角框嵌在句子里);
               壳本身长得像 input,真输入框无边框透明藏在里面 -->
          <div class="input-shell" @click="focusQaInput">
            <!-- 本会话选用的项目 chip(点了 × 取消选用,回纯问答) -->
            <div v-if="activeProject !== null" class="ref-chips">
              <span
                class="ref-chip ref-chip--project"
                :title="`取消选用项目《${activeProject.name}》`"
              >
                📁 {{ activeProject.name }}
                <button
                  class="ref-chip-x"
                  type="button"
                  aria-label="取消选用项目"
                  @click="pickProject(null)"
                >
                  ×
                </button>
              </span>
            </div>
            <!-- 已引用的笔记 chips(黛青 = 库内笔记) -->
            <div v-if="referencedNotes.length > 0" class="ref-chips">
              <span
                v-for="r in referencedNotes"
                :key="r.id"
                class="ref-chip"
                :title="`取消引用《${r.title}》`"
              >
                《{{ r.title }}》
                <button class="ref-chip-x" type="button" aria-label="取消引用" @click="removeNoteRef(r.id)">
                  ×
                </button>
              </span>
            </div>
            <!-- 已挂的文档附件 chips(灰 = 临时参考文件,不入库;随提问消耗) -->
            <div v-if="attachments.length > 0" class="ref-chips">
              <span
                v-for="(a, idx) in attachments"
                :key="a.name"
                class="ref-chip ref-chip--attach"
                :title="`取消附件《${a.name}》`"
              >
                {{ a.name }}
                <span
                  v-if="a.analyzed"
                  class="chip-analyzed"
                  title="大文件已由 AI 分析提炼,细节可能省略"
                >
                  已分析
                </span>
                <button class="ref-chip-x" type="button" aria-label="取消附件" @click="removeAttachment(idx)">
                  ×
                </button>
              </span>
            </div>
            <!-- 已挂的图片附件 chips(走视觉通道,不入库;随提问消耗) -->
            <div v-if="imageAttachments.length > 0" class="ref-chips">
              <span
                v-for="(im, idx) in imageAttachments"
                :key="im.name"
                class="ref-chip ref-chip--attach ref-chip--image"
                :title="`取消图片《${im.name}》`"
              >
                <img class="ref-chip-thumb" :src="im.data_url" alt="" />
                {{ im.name }}
                <button class="ref-chip-x" type="button" aria-label="取消图片" @click="removeImageAttachment(idx)">
                  ×
                </button>
              </span>
            </div>
            <!-- 命令菜单入口:空输入时露出的「/」钮。点了等于手打一个 /,
                 菜单随即弹出 —— 命令是「看得见的东西」,不用一行提示教怎么打字 -->
            <button
              v-if="input === '' && !sending"
              class="slash-trigger"
              type="button"
              title="命令"
              aria-label="打开命令菜单"
              @click.stop="openSlashFromButton"
            >
              /
            </button>
            <input
              ref="qaInputEl"
              v-model="input"
              class="qa-input"
              type="text"
              :placeholder="notePicker ? '输入标题筛选,点击上方笔记引用(Esc 退出)' : '问点什么…'"
              aria-label="问题"
              :disabled="sending"
              @input="updateSlash(); onPickerInput()"
              @keydown="onInputKeydown"
            />
            <!-- 附件入口:同住输入壳内,和 / 钮一起构成「输入框自带的两个小工具」;
                 壳外只剩发送键,三个按钮不再散落三处 -->
            <button
              class="attach-btn"
              type="button"
              :disabled="sending"
              title="附加参考文件/图片给 AI 看,不入库"
              aria-label="附加参考文件或图片"
              @click.stop="attachFileInput?.click()"
            >
              📎
            </button>
            <!-- 项目入口:新会话(还没发过消息)选了先暂存,首问建会话时带上 -->
            <button
              class="attach-btn"
              type="button"
              :disabled="sending"
              title="选用项目(代码/文档)"
              aria-label="选用项目"
              @click.stop="openProjectPicker()"
            >
              📁
            </button>
          </div>
          <button class="btn btn--primary" type="submit" :disabled="sending">发送</button>
        </form>

        <p class="cache-status muted" aria-live="polite">
          <template v-if="displayModel !== null">
            <span class="model-tag" title="当前使用的模型">{{ displayModel }}</span>
            <span class="status-sep">·</span>
          </template>
          平均缓存命中率:
          <span v-if="avgCacheRate !== null" class="cache-value">
            {{ (avgCacheRate * 100).toFixed(1) }}%
          </span>
          <span v-else-if="hasAssistantMessage">—(当前模型未返回缓存数据)</span>
          <span v-else>—</span>
          <span
            v-if="cacheRateSplit !== null"
            class="cache-split"
            title="联网轮每轮现抓网页内容,天然未命中,偏低是结构性现象;库内轮首轮冷启动必 miss,每轮检索块与上轮答案重放也是新字节,短会话易被首轮拖低,真实水平看长会话逐轮爬升"
          >
            ({{ cacheRateSplit }})
          </span>
        </p>
      </div>

    </div>
    <!-- 图片灯箱:点图放大,点击任意处关闭(与 NoteView 共用全局样式) -->
    <div v-if="lightboxSrc !== null" class="img-lightbox" @click="closeLightbox">
      <img :src="lightboxSrc" alt="放大查看" />
    </div>
  </section>
</template>

<style scoped>
/* 出血形态根:撑满 stage--bleed 给的高度链 */
.qa-page {
  display: flex;
  flex: 1;
  min-height: 0;
  flex-direction: column;
}

.qa-layout {
  display: flex;
  flex: 1;
  min-height: 0;
  align-items: stretch;
  gap: 20px;
}

/* ---- 眉批手帐:整页一张摊满视口的宣纸,不再有边框/阴影的「盒」感 ---- */
.manuscript {
  display: flex;
  flex: 1;
  min-height: 0;
  padding: 20px 26px 16px;
  background: var(--panel);
}

/* 书签绳外壳:内容不参与行高(绝对铺满),行高只由右侧纸面定——
   两栏像素级同高;会话再多也只在侧栏内部滚,不再把整页拉长。
   宽度 176→248:实测 176 下 44 条会话有 38 条被截断(86%)。
   配合导出/删除改绝对定位(不再占宽),标题可用宽度 99→189px,
   常见长度的标题能完整显示;问答页已是 1440 宽档,这一栏不挤对话列。 */


/* 新对话:浅黛青(不用全局墨底主钮——纸面上大面积黑太刺眼) */



/* 会话列表 = 书签绳:左侧一道竖虚线作绳,每条会话是挂在其上的签,
   签结小圆点,当前会话系朱砂结;不再是卡片列表 */





/* 签结 */

/* 当前会话:朱砂结 + 提字 */



/* 标题:外筒裁切,内层滑动。
   超宽时悬停向左匀速滑到末尾再回位,方便看全名(与书架题签同一套指令做法);
   只有真溢出的行才会被加上 --overflow 类,短标题不会乱动。 */



@keyframes session-title-scroll {
  0%,
  10% {
    transform: translateX(0);
  }

  88%,
  100% {
    transform: translateX(var(--title-shift, -30%));
  }
}



/* ---------- 行内重命名 ---------- */


/* 超长:边框转朱砂 —— 就地反馈,不弹 toast 说「太长了」 */


/* ---------- 右键菜单:一枚贴在书签上的便签 ---------- */


@keyframes row-menu-in {
  from {
    opacity: 0;
    transform: translateY(-3px);
  }

  to {
    opacity: 1;
    transform: none;
  }
}



/* 图标固定 14px 宽,中英混排时三项文字左边对齐 */



/* 删除:平时朱砂字,hover 才铺底 —— 危险但在菜单里不必一直喊 */



/* ---- 新对话空态(高度随纸面自适应) ---- */
.qa-empty {
  display: flex;
  flex: 1;
  min-height: 0;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  text-align: center;
}

.qa-empty-title {
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 22px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.qa-empty-sub {
  color: var(--ink-2);
  font-size: 13.5px;
}

/* 对话列限宽居中:长答案行宽 ~760px 是阅读舒适区,列在侧栏之外的剩余空间里居中,
   两侧对称留白(ChatGPT 式);空态/输入框/缓存行都随列同宽 */
.chat-main {
  position: relative; /* 对话帧轨道钉在这里(不随消息滚动) */
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
}

/* 会话搜索框:压在「+ 新对话」和书签绳之间,占位小、不抢戏 */

/* 单列对话流:问答同列按时间垂直下行,通栏放宽、两侧只留 24px 呼吸边距;
   高度吃满纸面剩余并内部滚动,输入栏钉在视口底部 */
.msg-weave {
  display: flex;
  flex: 1;
  min-height: 0;
  flex-direction: column;
  gap: 26px;
  padding: 4px 24px;
  overflow-y: auto;
  /* 与书签绳同款细墨滚动条 */
  scrollbar-width: thin;
  scrollbar-color: var(--line-strong) transparent;
}

.msg-weave::-webkit-scrollbar {
  width: 6px;
}

.msg-weave::-webkit-scrollbar-track {
  background: transparent;
}

.msg-weave::-webkit-scrollbar-thumb {
  border-radius: 3px;
  background: var(--line-strong);
}

.leaf {
  min-width: 0;
}

/* ---- 用户提问:右对齐轻量块,衬线小字 + 右缘一道朱砂细线(眉批语言收进单列) ---- */
.leaf--note {
  align-self: flex-end;
  max-width: 82%;
  padding: 2px 12px 2px 0;
  border-right: 2px solid rgba(176, 58, 46, 0.45);
}

.note-seal {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  margin-right: 7px;
  border-radius: 50%;
  background: var(--seal);
  color: #fff;
  font-size: 11px;
  line-height: 1;
  vertical-align: 1px;
}

.note-text {
  margin: 0;
  color: var(--ink);
  font-family: var(--font-serif);
  font-size: 14.5px;
  line-height: 1.8;
  white-space: pre-wrap;
  word-break: break-word;
}

/* 提问里随行的引用/附件 chips:浅黛青小牌,随块右对齐 */
.note-extras {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 5px;
  margin-top: 8px;
}

.note-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 100%;
  padding: 2px 8px;
  overflow: hidden;
  border: 1px solid rgba(61, 90, 115, 0.3);
  border-radius: 7px;
  background: var(--accent-soft);
  color: var(--accent-ink);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.note-chip-thumb {
  width: 20px;
  height: 20px;
  flex-shrink: 0;
  object-fit: cover;
  border-radius: 4px;
}

/* ---- 正文:AI 回答,无框文章直接落纸,首行盖墨色「答」章与朱砂「问」章对仗 ---- */
.leaf-head {
  margin: 0 0 6px;
}

.answer-seal {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: var(--ink);
  color: var(--panel);
  font-size: 11px;
}

.leaf-waiting {
  font-size: 13.5px;
}

.search-hint {
  margin: 12px 0 0;
  font-size: 12.5px;
}

.cite-fold {
  margin-top: 10px;
  border-top: 1px dashed var(--line);
  padding-top: 8px;
}

.cite-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--ink-2);
  cursor: pointer;
  font-size: 13px;
}

.cite-list {
  display: flex;
  list-style: none;
  flex-direction: column;
  gap: 6px;
  margin-top: 8px;
}

.cite-item {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px;
  padding: 6px 8px;
  border-radius: 6px;
  background: var(--bg-soft);
  cursor: pointer;
  font-size: 13px;
}

.cite-item:hover {
  background: var(--line);
}

.cite-n {
  color: var(--accent-ink);
  font-weight: 700;
}

.cite-title {
  overflow: hidden;
  font-weight: 650;
  /* 标题单行,超出省略;完整标题悬停可见 */
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cite-path {
  display: -webkit-box;
  overflow: hidden;
  color: var(--ink-3);
  /* 最多两行,超出省略;完整地址在 title 里(悬停可见) */
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  overflow-wrap: anywhere;
  word-break: break-all;
}

/* 正文引用徽章可点:点击经 article 委托切出处坞(徽章外观沿用全局 .cite-ref) */
.answer-md :deep(.cite-ref) {
  cursor: pointer;
}

/* 浅纸墨槽:底部通栏输入,浅纸色凹槽(不再是大面积黑),聚焦时黛青描边;
   与对话列同宽(两侧同留 24px);chips 用 display:contents 直接成为壳的 flex 项,和输入文字一起换行 */
.chat-input {
  display: flex;
  gap: 10px;
  margin: 14px 24px 0;
}

.chat-input .btn {
  flex-shrink: 0;
  white-space: nowrap;
}

.input-shell {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  border: 1px solid var(--line-strong);
  border-radius: 14px;
  background: var(--bg-soft);
  cursor: text;
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease;
}

.input-shell:focus-within {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px rgba(61, 90, 115, 0.1);
}

/* 墨槽里的真输入框:无边框透明 */
.qa-input {
  flex: 1 1 140px;
  min-width: 140px;
  padding: 6px 4px;
  border: none;
  background: transparent;
  color: var(--ink);
  font-family: inherit;
  font-size: 14px;
  outline: none;
}

/* 命令入口:空输入时露出的「/」钮,放在输入文字前。形如一枚小墨印,
   悬停转黛青 —— 它替代了原先空态里那三行「教你怎么打字」的说明 */
.slash-trigger {
  display: flex;
  width: 22px;
  height: 22px;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid var(--line-strong);
  border-radius: 6px;
  background: var(--panel);
  color: var(--ink-2);
  cursor: pointer;
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 13px;
  font-weight: 600;
  line-height: 1;
  transition:
    border-color 0.15s ease,
    color 0.15s ease,
    background 0.15s ease;
}

.slash-trigger:hover {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent-ink);
}

.qa-input::placeholder {
  color: var(--ink-3);
}

.qa-input:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

/* 📎 附件按钮:低调图标键,与发送键区分 */
/* 附件入口:住在输入壳里(与 / 钮同列),所以不是 .btn 那种带边框的独立键,
   而是一个无框图标位 —— 壳的边框已经表达了「这里是一个输入框」 */
.attach-btn {
  display: flex;
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: none;
  border-radius: 6px;
  background: none;
  color: var(--ink-3);
  cursor: pointer;
  font-size: 15px;
  line-height: 1;
  transition:
    color 0.15s ease,
    background 0.15s ease;
}

.attach-btn:hover:not(:disabled) {
  background: var(--bg-soft);
  color: var(--accent-ink);
}

.attach-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.cache-status {
  margin: 8px 24px 0;
  font-size: 12.5px;
}

.cache-value {
  color: var(--accent-ink);
  font-weight: 650;
}

/* 思考状态行:钉在输入区上方(与缓存状态行同区),复用固定区空间,不占正文 */
.thinking-strip {
  margin: 10px 24px 0;
  font-size: 13px;
}

/* 思考中:秒数 + 久等提示 */
.thinking-sec {
  margin-left: 6px;
  color: var(--ink-3);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.thinking-hint {
  margin-left: 6px;
  color: var(--ink-3);
  font-size: 12px;
}

.thinking-model {
  margin-left: 4px;
  color: var(--ink-3);
  font-family: 'Cascadia Code', 'Consolas', monospace;
  font-size: 12px;
}

/* agent 工具轮进度(思考行内,随 status 事件更新) */
.thinking-status {
  margin-left: 6px;
  color: var(--ink-3);
  font-size: 12px;
}

/* 状态行里的模型名 */
.model-tag {
  padding: 1px 7px;
  border-radius: 5px;
  background: var(--neutral-soft);
  color: var(--ink-2);
  font-size: 12px;
  font-family: 'Cascadia Code', 'Consolas', monospace;
}

.status-sep {
  margin: 0 6px;
  color: var(--ink-3);
}

/* ---- 交互式存笔记选项卡 ---- */
.note-plan {
  margin: 14px 24px 0;
  padding: 14px 18px;
}

.np-title {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 600;
}

.np-hint {
  font-weight: 400;
  font-size: 12.5px;
  margin-left: 6px;
}

.np-options {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.np-option {
  padding: 8px 14px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel);
  color: var(--ink-2);
  font-size: 13.5px;
  cursor: pointer;
  transition: all 0.15s ease;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.np-option:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent-ink);
  background: var(--accent-soft);
}

.np-option:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.np-option--primary {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent-ink);
  font-weight: 600;
}

.np-option--custom {
  border-style: dashed;
  color: var(--ink-3);
}

.np-custom {
  margin-top: 12px;
}

.np-custom-input {
  width: 100%;
  resize: vertical;
  font-family: inherit;
}

.np-actions {
  display: flex;
  margin-top: 8px;
  justify-content: flex-end;
  gap: 8px;
}

/* ---- 斜杠命令菜单 / 笔记选择器:弹层与 .np-cancel 样式已归一到全局 styles.css
     (2026-11-27 挂账③收口,原先 SlashMenu/NotePicker/QaView 各带一份副本) ---- */
.chat-input--anchor {
  position: relative;
}

/* ---- 引用笔记 / 附件 chips(嵌在墨槽里:浅色小牌) ---- */
.ref-chips {
  display: contents;
}

.ref-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 240px;
  padding: 2px 8px;
  overflow: hidden;
  border: 1px solid rgba(61, 90, 115, 0.38);
  border-radius: 8px;
  background: var(--accent-soft);
  color: var(--accent-ink);
  font-size: 12.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 选用的项目 chip:同形,墨黑描边区分「会话级」而非临时附件 */
.ref-chip--project {
  border-color: rgba(31, 31, 31, 0.32);
  background: color-mix(in srgb, var(--ink) 7%, transparent);
  color: var(--ink);
}

/* 附件 chip:用中性色调与「引用笔记」区分(它是临时参考,不是库内笔记) */
.ref-chip--attach {
  border-color: var(--line-strong);
  background: var(--panel);
  color: var(--ink-2);
}

/* 「已分析」小标:大文件经后端 AI 分析提炼的标记 */
.chip-analyzed {
  font-size: 11px;
  color: var(--accent-ink);
  opacity: 0.85;
  white-space: nowrap;
}

/* 图片附件 chip:带缩略图 */
.ref-chip--image {
  gap: 5px;
  padding: 2px 8px 2px 3px;
}

.ref-chip-thumb {
  width: 22px;
  height: 22px;
  flex-shrink: 0;
  object-fit: cover;
  border-radius: 4px;
}

.ref-chip-x {
  padding: 0 2px;
  border: none;
  background: none;
  color: var(--accent-ink);
  cursor: pointer;
  font-size: 14px;
  line-height: 1;
}

.ref-chip-x:hover {
  color: var(--err);
}
</style>
