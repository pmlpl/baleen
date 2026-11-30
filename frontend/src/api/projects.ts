/**
 * 项目目录接口。GET/POST/DELETE /api/projects + browse 目录浏览 + PATCH 会话选用。
 * 只存「名称 + 绝对路径」:后端跑在本机,agent 按路径直接读磁盘,不复制文件。
 * 浏览器拿不到文件夹选择对话框的真实路径(webkitdirectory 只给相对路径),
 * 所以「选文件夹」由后端列目录(就在本机),前端做成地址栏+目录列表。
 */
import { http } from './http'

/** 一条项目记录。root 是本机绝对路径,目录不存在时后端拒收(422) */
export interface ProjectItem {
  id: number
  name: string
  root: string
}

/** browse 一层目录(只列子目录名,不含文件);path 为空 = 盘符根 */
export interface BrowseResult {
  is_root: boolean
  path: string
  parent: string | null
  entries: string[]
  drives: string[]
}

export function listProjects(): Promise<ProjectItem[]> {
  return http.get<ProjectItem[]>('/projects')
}

/** 添加项目。name 缺省 = 路径末段文件夹名(项目名就是文件夹名,不另填) */
export function createProject(root: string, name?: string): Promise<ProjectItem> {
  return http.post<ProjectItem>('/projects', name === undefined ? { root } : { name, root })
}

export function deleteProject(id: number): Promise<null> {
  return http.del<null>(`/projects/${id}`)
}

export function browsePath(path: string): Promise<BrowseResult> {
  return http.get<BrowseResult>(`/projects/browse?path=${encodeURIComponent(path)}`)
}

/**
 * 给会话选用/取消项目。project_id = null 表示取消(回到纯问答)。
 * 返回 null = 已取消;ProjectItem = 当前选用的那个。
 */
export function setSessionProject(
  sessionId: number,
  projectId: number | null,
): Promise<ProjectItem | null> {
  return http.patch<ProjectItem | null>(`/qa/sessions/${sessionId}/project`, {
    project_id: projectId,
  })
}