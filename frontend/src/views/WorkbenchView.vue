<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <section v-if="meta.key === 'warning'" class="panel" data-testid="warning-publications">
      <header class="panel-head">
        <h3>发布凭据</h3>
        <button class="btn" type="button" data-testid="simulate-receipt-loss" @click="loseReceipt">
          模拟回执丢失
        </button>
      </header>
      <p class="panel-hint">
        同一预警只保留一份有效凭据；重复提交只累加接收次数。确认接收后场所按发布范围逐条准备。
      </p>
      <table class="data-table">
        <thead>
          <tr>
            <th>凭据编号</th><th>预警编号</th><th>凭据状态</th><th>发布范围</th>
            <th>接收次数</th><th>已准备场所</th><th>未完成场所</th><th>仍未启用的等待提示</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in publications" :key="item.id" :data-testid="`publication-${item.id}`">
            <td>{{ item.凭据编号 }}</td>
            <td>{{ item.预警编号 }}</td>
            <td>{{ item.状态 }}</td>
            <td>{{ item.发布范围 }}</td>
            <td>{{ item.接收次数 }}</td>
            <td>{{ item.已准备场所.map((s) => s.场所名称).join('、') || '—' }}</td>
            <td>{{ item.未完成场所.map((s) => `${s.场所名称}（${s.原因}）`).join('；') || '—' }}</td>
            <td>
              <span v-if="item.状态 === '已解除'">已解除，等待授权收回</span>
              <span v-else-if="item.暂未准备场所.length">
                {{ item.暂未准备场所.map((s) => `${s.场所名称}等${s.等待预警编号 || item.预警编号}`).join('；') }}
              </span>
              <span v-else>—</span>
            </td>
          </tr>
          <tr v-if="!publications.length">
            <td colspan="8" class="empty-state">暂无发布凭据，先对待确认预警执行确认接收</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section v-if="meta.key === 'shelter'" class="panel" data-testid="shelter-readiness">
      <header class="panel-head">
        <h3>场所准备结果</h3>
      </header>
      <p class="panel-hint">
        只有本场所对应的预警发布生效后才能办理启用；准备未完成的场所会显示在等待哪一条预警。
      </p>
      <table class="data-table">
        <thead>
          <tr>
            <th>场所名称</th><th>所在区域</th><th>当前状态</th><th>等待预警</th>
            <th>发布凭据</th><th>启用记录</th><th>准备结果</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in readiness" :key="item.id" :data-testid="`readiness-${item.id}`">
            <td>{{ item.场所名称 }}</td>
            <td>{{ item.所在区域 }}</td>
            <td>{{ item.当前状态 }}</td>
            <td>{{ item.等待预警编号 || '—' }}<span v-if="item.等待预警状态">（{{ item.等待预警状态 }}）</span></td>
            <td>{{ item.发布凭据编号 || '—' }}<span v-if="item.凭据状态">（{{ item.凭据状态 }}）</span></td>
            <td>{{ item.启用记录编号 || '—' }}</td>
            <td>{{ item.准备结果 || item.说明 }}</td>
          </tr>
          <tr v-if="!readiness.length">
            <td colspan="7" class="empty-state">暂无场所准备结果</td>
          </tr>
        </tbody>
      </table>
    </section>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload()">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="interruptedMessage" class="notice interrupted" data-testid="action-interrupted">
      <strong>动作已受理，但回执中断</strong>
      <p>{{ interruptedMessage }}</p>
      <button class="btn" type="button" data-testid="retry-last" @click="retryLastAction">
        按原记录重试{{ lastAction ? `「${lastAction}」` : '' }}
      </button>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="noticeMessage" class="notice-text" data-testid="action-notice">{{ noticeMessage }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  ActionInterruptedError,
  createEntry,
  downloadEntries,
  listEntries,
  listPublications,
  listShelterReadiness,
  moduleMeta,
  runAction as applyAction,
  simulateReceiptLoss,
} from '@/api/backend-service'
import type { PublicationSummary, ShelterReadiness } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const noticeMessage = ref('')
const interruptedMessage = ref('')
const lastAction = ref<{ action: string; row: EntryRow } | null>(null)
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const publications = ref<Array<PublicationSummary & {
  暂未准备场所: ShelterReadiness[]
}>>([])
const readiness = ref<ShelterReadiness[]>([])
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  noticeMessage.value = ''
  interruptedMessage.value = ''
  lastAction.value = { action, row }
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    await reload({ keepNotice: true })
  } catch (error) {
    // 回执中断时状态其实已经变更：刷新列表，把真实状态和中断提示一起给值班员。
    interruptedMessage.value = error instanceof Error ? error.message : '操作回执中断'
    lastAction.value = { action, row }
    await reload({ keepNotice: true })
  }
}

async function retryLastAction() {
  if (!lastAction.value) return
  const { action, row } = lastAction.value
  interruptedMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = result.message
    lastAction.value = null
    await reload({ keepNotice: true })
  } catch (error) {
    if (error instanceof ActionInterruptedError) {
      interruptedMessage.value = error.message
    } else {
      errorMessage.value = error instanceof Error ? error.message : '重试失败'
    }
    await reload({ keepNotice: true })
  }
}

async function loadPanels() {
  if (meta.key === 'warning') {
    try {
      const payload = await listPublications()
      const readinessPayload = await listShelterReadiness()
      publications.value = payload.items.map((item) => ({
        ...item,
        暂未准备场所: readinessPayload.items.filter(
          (shelter) => shelter.当前状态 !== '已启用'
            && shelter.当前状态 !== '已关闭'
            && (shelter.等待预警编号 === item.预警编号 || shelter.发布凭据编号 === item.凭据编号),
        ),
      }))
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '发布凭据读取失败'
    }
  }
  if (meta.key === 'shelter') {
    try {
      const payload = await listShelterReadiness()
      readiness.value = payload.items
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : '场所准备结果读取失败'
    }
  }
}

async function loseReceipt() {
  errorMessage.value = ''
  try {
    // 模拟回执丢失只在后端生效，页面提示清楚是演练动作。
    const result = await simulateReceiptLoss(1)
    noticeMessage.value = `${result.message}；随后对预警执行确认接收即可复现`
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '模拟回执丢失失败'
  }
}

async function reload(options: { keepNotice?: boolean } = {}) {
  // 重试与动作回执都要先刷新真实状态，避免页面停留在旧状态。
  if (!options.keepNotice) {
    errorMessage.value = ''
    noticeMessage.value = ''
  }
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
    await loadPanels()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(() => {
  void reload()
})
</script>
