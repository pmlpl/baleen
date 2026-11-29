/**
 * 对话附件(参考文件/图片挂给 AI 看,不入库)——2026-11-29 从 QaView 拆出(石头③)。
 *
 * 两条通道:
 * - 图片:前端 canvas 缩到长边 ≤1024px 转 JPEG data URL,随 ChatRequest.images 走视觉通道
 * - 文档:一律交后端 ``/api/parse`` 统一解析(G0,不入库)。格式白名单/编码探测/
 *   HTML 剥 base64/大文件分析分层都在后端,前端不再读文本。
 *
 * 两条通道都是「随下一次提问消耗」:chips 在输入壳里,发送后由 useChatSend 清空。
 */

import { type Ref } from 'vue'

import { describeApiError } from '../api/http'
import { parseAttachment } from '../api/parse'
import type { ChatAttachment, ChatImageAttachment } from '../api/qa'

/** 图片扩展名:走视觉通道(读成 data URL,后端 attach_images);与文档附件分开存 */
const IMAGE_FILE_RE = /\.(jpe?g|png|gif|webp|bmp)$/i
/** 单张图片上限:base64 进 prompt 太大烧 token,5MB 够大多数截图 */
const ATTACH_IMAGE_MAX_BYTES = 5 * 1024 * 1024
/** 单次提问最多挂的图片数(与后端 ChatRequest.images max_length 对齐) */
const ATTACH_IMAGE_MAX_COUNT = 4
/** 单次提问最多挂的文档附件数(与后端 ChatRequest.attachments max_length=5 对齐) */
const ATTACH_TEXT_MAX_COUNT = 5

/** data URL → Blob(后端 /api/parse 回传的图片都是 data URL 形态,缩图函数吃 Blob)。 */
async function dataUrlToBlob(dataUrl: string): Promise<Blob> {
  const resp = await fetch(dataUrl)
  return await resp.blob()
}

/** 把图片(Blob/File 均可)用 canvas 缩到长边 ≤1024px、导出 JPEG data URL。
 * 网关对大 payload 返 413,视觉模型也不需要原分辨率;统一 JPEG 体积小、模型友好。 */
function resizeImageToDataUrl(
  file: Blob,
  maxDim = 1024,
  quality = 0.8,
): Promise<{ dataUrl: string; mime: string }> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    const url = URL.createObjectURL(file)
    img.onload = () => {
      URL.revokeObjectURL(url)
      let { width, height } = img
      if (width > maxDim || height > maxDim) {
        if (width >= height) {
          height = Math.round((height * maxDim) / width)
          width = maxDim
        } else {
          width = Math.round((width * maxDim) / height)
          height = maxDim
        }
      }
      const canvas = document.createElement('canvas')
      canvas.width = width
      canvas.height = height
      const ctx = canvas.getContext('2d')
      if (ctx === null) {
        reject(new Error('canvas 2D 上下文不可用'))
        return
      }
      ctx.drawImage(img, 0, 0, width, height)
      resolve({ dataUrl: canvas.toDataURL('image/jpeg', quality), mime: 'image/jpeg' })
    }
    img.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('图片解码失败'))
    }
    img.src = url
  })
}

export interface ChatAttachDeps {
  attachments: Ref<ChatAttachment[]>
  imageAttachments: Ref<ChatImageAttachment[]>
  /** 提示/错误行:附件解析进度与 warnings 都写这里(页面顶部状态行同款) */
  errorText: Ref<string>
}

export function useChatAttach(deps: ChatAttachDeps) {
  const { attachments, imageAttachments, errorText } = deps

  /** 把选中的文件分流:图片 → 前端视觉通道;文档类一律交后端 /api/parse 统一解析(G0,不入库)。 */
  async function addAttachmentFiles(files: FileList | File[]): Promise<void> {
    const list = Array.from(files)
    for (const file of list) {
      const isImage = IMAGE_FILE_RE.test(file.name) || file.type.startsWith('image/')
      if (isImage) {
        if (file.size > ATTACH_IMAGE_MAX_BYTES) {
          errorText.value = `《${file.name}》超过 5MB,不适合当对话图片附件;请去笔记库页「导入笔记」。`
          continue
        }
        if (imageAttachments.value.length >= ATTACH_IMAGE_MAX_COUNT) {
          errorText.value = `一次最多挂 ${ATTACH_IMAGE_MAX_COUNT} 张图片。`
          continue
        }
        try {
          const { dataUrl, mime: im } = await resizeImageToDataUrl(file)
          if (imageAttachments.value.some((a) => a.name === file.name)) continue
          imageAttachments.value.push({ name: file.name, mime: im, data_url: dataUrl })
          errorText.value = ''
        } catch {
          errorText.value = `《${file.name}》读取失败`
        }
        continue
      }
      if (attachments.value.length >= ATTACH_TEXT_MAX_COUNT) {
        errorText.value = `一次最多挂 ${ATTACH_TEXT_MAX_COUNT} 个文档附件(与后端上限对齐)。`
        continue
      }
      // 解析可能要几十秒(扫描件逐页视觉识别 / 大文件 map-reduce 分析),给明确的进行中提示
      errorText.value = `正在解析《${file.name}》…`
      try {
        const resp = await parseAttachment(file)
        if (resp.status !== 'ok') {
          errorText.value = `《${file.name}》:${resp.message ?? '解析失败'}`
          continue
        }
        // 正文进文档附件(全文或分析报告,分层在后端做完);同名去重
        if (resp.text !== '' && !attachments.value.some((a) => a.name === file.name)) {
          attachments.value.push({
            name: file.name,
            text: resp.text,
            analyzed: resp.mode === 'analyzed',
          })
        }
        // 文内图片(md/html 的 data URI / 本地图)转前端视觉通道,与直接挂图片同一条路(canvas 缩图)
        for (const img of resp.images) {
          if (imageAttachments.value.length >= ATTACH_IMAGE_MAX_COUNT) {
            errorText.value = `一次最多挂 ${ATTACH_IMAGE_MAX_COUNT} 张图片,多余的已丢弃。`
            break
          }
          if (imageAttachments.value.some((a) => a.name === img.name)) continue
          const blob = await dataUrlToBlob(img.data_url)
          const { dataUrl, mime } = await resizeImageToDataUrl(blob)
          imageAttachments.value.push({ name: img.name, mime, data_url: dataUrl })
        }
        // 后端 warnings(编码容错/图片超限/大文件已分析等)透传给用户
        errorText.value = resp.warnings.length > 0 ? `《${file.name}》:${resp.warnings.join(';')}` : ''
      } catch (error) {
        errorText.value = `《${file.name}》解析失败:${describeApiError(error)}`
      }
    }
  }

  function removeAttachment(idx: number): void {
    attachments.value.splice(idx, 1)
  }

  function removeImageAttachment(idx: number): void {
    imageAttachments.value.splice(idx, 1)
  }

  function onAttachPicked(event: Event): void {
    const inputEl = event.target as HTMLInputElement
    if (inputEl.files !== null && inputEl.files.length > 0) {
      void addAttachmentFiles(inputEl.files)
    }
    inputEl.value = '' // 允许下次选同一个文件
  }

  /** 拖入文件 → 当附件(替代旧的「拖入即导入笔记库」)。 */
  function onChatDrop(event: DragEvent): void {
    const files = event.dataTransfer?.files
    if (files !== undefined && files.length > 0) {
      event.preventDefault()
      void addAttachmentFiles(files)
    }
  }

  return {
    addAttachmentFiles,
    removeAttachment,
    removeImageAttachment,
    onAttachPicked,
    onChatDrop,
  }
}
