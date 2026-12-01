import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

/** 动作回执可能中断：业务已受理但回包丢失时，前端要区分「失败」和「已受理待找回」。 */
export class ActionInterruptedError extends Error {
  readonly interrupted = true
  constructor(message: string) {
    super(message)
    this.name = 'ActionInterruptedError'
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  let payload: ActionResult & { interrupted?: boolean }
  try {
    payload = await response.json()
  } catch {
    throw new Error(`接口返回 ${response.status}，未收到动作回执`)
  }
  if (!response.ok || payload.interrupted) {
    throw new ActionInterruptedError(payload.message || '动作已受理但回执中断，请按原记录重试')
  }
  return payload
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// 跨模块协同接口

export interface EventImpactResult {
  灾害事件: string
  事件状态: string
  发生地点: string
  影响范围: string
  关联模块: Array<{
    module: string
    count: number
    entries: Array<{
      id: number
      模块: string
      标识: string
      状态: string
      待处理: boolean
      异常: boolean
    }>
  }>
  总关联记录数: number
}

export async function getEventImpact(eventId: number): Promise<EventImpactResult> {
  const response = await request(`/api/cross-module/event-impact/${eventId}`)
  if (!response.ok) throw new Error('灾害影响链查询失败')
  return await response.json()
}

export interface StockCheckResult {
  请求数量: number
  可用储量: number
  是否充足: boolean
  匹配站点: Array<{
    站点名称: string
    现存数量: number
  }>
  短缺数量: number
}

export async function checkStock(material: string, quantity: number): Promise<StockCheckResult> {
  const response = await request(`/api/cross-module/stock-check?material_name=${encodeURIComponent(material)}&quantity=${quantity}`)
  if (!response.ok) throw new Error('储量查询失败')
  return await response.json()
}
// 预警发布凭据与场所准备结果

export type PublicationSummary = {
  id: number
  warning_id: number
  凭据编号: string
  预警编号: string
  预警状态: string
  状态: string
  发布范围: string
  覆盖区域: string[]
  接收次数: number
  已准备场所: Array<{ shelter_id: number; 场所名称: string; 所在区域: string }>
  未完成场所: Array<{ shelter_id: number; 场所名称: string; 所在区域: string; 原因: string }>
  已启用场所: Array<{ shelter_id: number; 场所名称: string; 启用记录编号: string }>
  消费记录: Array<{ shelter_id: number; 场所名称: string; 启用记录编号: string; 消费时间: string }>
  收回场所: Array<{ shelter_id: number; 场所名称: string }>
  保留启用场所: Array<{ shelter_id: number; 场所名称: string; 启用记录编号: string }>
  生成时间: string
  最近接收时间: string
}

export async function listPublications(): Promise<{ items: PublicationSummary[]; total: number }> {
  const response = await request('/api/cross-module/publications')
  if (!response.ok) throw new Error('发布凭据读取失败')
  return await response.json()
}

export type ShelterReadiness = {
  id: number
  场所名称: string
  所在区域: string
  当前状态: string
  准备状态: string
  准备结果: string
  等待预警编号: string
  等待预警状态: string
  发布凭据编号: string
  凭据状态: string
  启用记录编号: string
  可否办理启用: boolean
  说明: string
}

export async function listShelterReadiness(): Promise<{
  items: ShelterReadiness[]
  total: number
  pending: number
  activated: number
}> {
  const response = await request('/api/cross-module/shelter-readiness')
  if (!response.ok) throw new Error('场所准备结果读取失败')
  return await response.json()
}

export async function simulateReceiptLoss(times = 1): Promise<ActionResult> {
  const response = await request(`/api/cross-module/simulate-receipt-loss?times=${times}`, {
    method: 'POST',
  })
  return await response.json()
}
