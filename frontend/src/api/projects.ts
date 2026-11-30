/**
 * 项目目录接口。GET/POST/DELETE /api/projects + PATCH 会话选用。
 * 只存「名称 + 绝对路径」:后端跑在本机,agent 按路径直接读磁盘,不复制文件。
 */
import { http } from './http'

/** 一条项目记录。root 是本机绝对路径,目录不存在时后端拒收(422) */
export interface ProjectItem {
  id: number
  name: string
  root: string
}

export function listProjects(): Promise<ProjectItem[]> {
  return http.get<ProjectItem[]>('/projects')
}

export function createProject(name: string, root: string): Promise<ProjectItem> {
  return http.post<ProjectItem>('/projects', { name, root })
}

export function deleteProject(id: number): Promise<null> {
  return http.del<null>(`/projects/${id}`)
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