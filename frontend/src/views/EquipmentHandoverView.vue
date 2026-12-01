<template>
  <section class="page handover-console" data-testid="handover-console">
    <header class="page-head">
      <div>
        <h2>装备配备交接</h2>
        <p class="page-desc">
          成套装备按实物逐件签领，签领流水只追加不删除；出库回执是巡护出发唯一的齐装凭证。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="refresh-handovers" type="button" @click="reload">刷新柜台</button>
      </div>
    </header>

    <p v-if="flash" class="handover-flash" :class="{ error: flash.error }" data-testid="handover-flash">
      {{ flash.message }}
    </p>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">套件总数</span>
        <strong class="stat-value">{{ kits.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">有效出库回执</span>
        <strong class="stat-value">{{ activeReceipts }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">可确认出发</span>
        <strong class="stat-value">{{ departableKits }}</strong>
      </article>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else-if="errorMessage" class="error-text">{{ errorMessage }}</div>

    <template v-else>
      <div class="kit-grid">
        <article
          v-for="kit in kits"
          :key="kit.kit_code"
          class="kit-card"
          :class="{ selected: selectedKit && selectedKit.kit_code === kit.kit_code }"
          :data-testid="`kit-${kit.kit_code}`"
          @click="selectKit(kit)"
        >
          <header class="kit-head">
            <div>
              <strong>{{ kit.kit_name }}</strong>
              <span class="kit-code">{{ kit.kit_code }}</span>
            </div>
            <span class="kit-status">{{ kit.status }}</span>
          </header>
          <p class="kit-line">
            当前保管人：<b data-testid="kit-custodian">{{ kit.custody.custodian }}</b>
            <span v-if="kit.custody.handover_code">（交接单 {{ kit.custody.handover_code }}）</span>
          </p>
          <p class="kit-line">
            出库回执：
            <b :data-testid="`kit-receipt-${kit.kit_code}`">
              {{ kit.receipt ? kit.receipt.receipt_code : '尚未出库' }}
            </b>
            <span v-if="kit.receipt" :class="kit.receipt.complete ? 'tag-ok' : 'tag-warn'">
              {{ kit.receipt.complete ? '已齐装' : `缺${kit.receipt.missing_parts.join('、')}` }}
            </span>
          </p>
          <p class="kit-line">已签领：{{ kit.custody.signed_label }}</p>
        </article>
      </div>

      <section v-if="selectedKit" class="handover-panel">
        <header class="panel-head">
          <h3>{{ selectedKit.kit_name }} · {{ selectedKit.kit_code }}</h3>
          <span class="page-desc">
            路线 {{ selectedKit.route_name }}，每件实物去向如下；换件后旧签领仍保留。
          </span>
        </header>

        <table class="data-table" data-testid="custody-table">
          <thead>
            <tr>
              <th>部件</th>
              <th>实物编号</th>
              <th>型号</th>
              <th>状态</th>
              <th>当前保管人</th>
              <th>原套件编号</th>
              <th>当前交接单</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in selectedKit.items" :key="item.item_code">
              <td>{{ item.part_name }}</td>
              <td>{{ item.item_code }}</td>
              <td>{{ item.model }}</td>
              <td>{{ item.status }}</td>
              <td>{{ item.custodian || '仓库' }}</td>
              <td>{{ item.original_kit_code || '—' }}</td>
              <td>{{ item.current_handover_code || '—' }}</td>
            </tr>
          </tbody>
        </table>

        <h4 class="panel-subtitle">交接单</h4>
        <table class="data-table" data-testid="handover-table">
          <thead>
            <tr>
              <th>交接单</th>
              <th>领用人</th>
              <th>班次</th>
              <th>状态</th>
              <th>出库回执</th>
              <th>未签领部件</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="handover in selectedKit.handovers"
              :key="handover.handover_code"
              :data-testid="`handover-${handover.handover_code}`"
              :data-status="handover.status"
            >
              <td>{{ handover.handover_code }}</td>
              <td>{{ handover.recipient }}</td>
              <td>{{ handover['班次'] }}</td>
              <td>
                {{ handover.status }}
                <span v-if="handover.blocked_reason" class="blocked-note">{{ handover.blocked_reason }}</span>
              </td>
              <td>{{ handover.receipt ? handover.receipt.receipt_code : '—' }}</td>
              <td>{{ handover.missing_parts.join('、') || '无' }}</td>
              <td class="row-actions">
                <button
                  class="link"
                  type="button"
                  :data-testid="`sign-${handover.handover_code}`"
                  :disabled="!nextUnsignedItem(handover)"
                  @click="signNext(handover)"
                >
                  签领下一件
                </button>
                <button
                  class="link"
                  type="button"
                  :data-testid="`return-${handover.handover_code}`"
                  @click="returnNext(handover)"
                >
                  归还一件
                </button>
                <button
                  class="link"
                  type="button"
                  :data-testid="`sync-${handover.handover_code}`"
                  @click="syncHandover(handover)"
                >
                  接班同步
                </button>
              </td>
            </tr>
          </tbody>
        </table>

        <h4 class="panel-subtitle">签领流水（只追加，不删除）</h4>
        <table class="data-table" data-testid="signoff-table">
          <thead>
            <tr>
              <th>#</th>
              <th>交接单</th>
              <th>部件</th>
              <th>实物</th>
              <th>动作</th>
              <th>签给谁</th>
              <th>班次</th>
              <th>时间</th>
              <th>原套件</th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in selectedKit.custody_trail" :key="row.id">
              <td>{{ row.id }}</td>
              <td>{{ row.handover_code }}</td>
              <td>{{ row.part_name }}</td>
              <td>{{ row.item_code }}</td>
              <td>{{ row.status }}</td>
              <td>{{ row.recipient || '—' }}</td>
              <td>{{ row['班次'] }}</td>
              <td>{{ row.signed_at }}</td>
              <td>{{ row.original_kit_code }}</td>
              <td>{{ row.note || '—' }}</td>
            </tr>
            <tr v-if="!selectedKit.custody_trail.length">
              <td colspan="10" class="empty-state">还没有签领流水</td>
            </tr>
          </tbody>
        </table>

        <h4 class="panel-subtitle">巡护出发核对</h4>
        <div class="departure-box" data-testid="route-readiness">
          <p v-if="readiness">
            {{ readiness.message }}
            <span :class="readiness.can_depart ? 'tag-ok' : 'tag-warn'">
              {{ readiness.can_depart ? '可出发' : '不可出发' }}
            </span>
          </p>
          <ul v-if="readiness">
            <li v-for="row in readiness.kits" :key="row.kit_code">
              {{ row.kit_code }}：{{ row.receipt_code || '无回执' }}
              <span v-if="!row.complete">（缺 {{ row.missing_parts.join('、') || '整套' }}）</span>
            </li>
          </ul>
          <button
            class="btn primary"
            type="button"
            data-testid="confirm-departure"
            :disabled="!departureHandover"
            @click="confirmDeparture"
          >
            凭出库回执确认出发
          </button>
          <p v-if="!departureHandover" class="page-desc">
            该套件回执未齐装，不能确认巡护出发；请先签领、补件或归还。
          </p>
        </div>
      </section>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  loadKitOverview,
  loadRouteReadiness,
  runHandoverAction,
} from '@/api/backend-service'

type AnyRow = Record<string, any>

const kits = ref<AnyRow[]>([])
const selectedCode = ref<string>('')
const readiness = ref<AnyRow | null>(null)
const loading = ref(true)
const errorMessage = ref('')
const flash = ref<{ message: string; error?: boolean } | null>(null)

const selectedKit = computed(() =>
  kits.value.find((kit) => kit.kit_code === selectedCode.value) ?? null,
)
const activeReceipts = computed(
  () => kits.value.filter((kit) => kit.receipt && kit.receipt.status !== '已归还').length,
)
const departableKits = computed(
  () => kits.value.filter((kit) => kit.receipt && kit.receipt.complete).length,
)
const departureHandover = computed(() => {
  if (!selectedKit.value) return null
  return selectedKit.value.handovers.find(
    (row: AnyRow) => row.receipt && row.receipt.complete,
  ) ?? null
})

function selectKit(kit: AnyRow) {
  selectedCode.value = kit.kit_code
  void reloadReadiness()
}

function nextUnsignedItem(handover: AnyRow): AnyRow | null {
  return handover.lines.find((line: AnyRow) => line.line_status === '待签领') ?? null
}

async function reloadReadiness() {
  const kit = selectedKit.value
  if (!kit) return
  try {
    readiness.value = await loadRouteReadiness(kit.route_code || kit.kit_code)
  } catch {
    readiness.value = null
  }
}

async function reload() {
  loading.value = true
  errorMessage.value = ''
  try {
    const payload = await loadKitOverview()
    kits.value = payload.kits
    if (!selectedCode.value && kits.value.length) {
      selectedCode.value = kits.value[0].kit_code
    }
    await reloadReadiness()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '套件清单读取失败'
  } finally {
    loading.value = false
  }
}

async function runAction(payload: Record<string, unknown>, successMessage?: string) {
  flash.value = null
  try {
    const result = await runHandoverAction(payload)
    flash.value = { message: result.message || successMessage || '操作完成', error: !result.ok }
    if (result.ok) await reload()
    return result
  } catch (error) {
    flash.value = { message: error instanceof Error ? error.message : '操作失败', error: true }
    return null
  }
}

async function signNext(handover: AnyRow) {
  const line = nextUnsignedItem(handover)
  if (!line) return
  await runAction({
    action: '签领实物',
    handover_code: handover.handover_code,
    item_code: line.item_code,
    idempotency_key: `ui-sign-${handover.handover_code}-${line.item_code}`,
  })
}

async function returnNext(handover: AnyRow) {
  const signed = handover.lines.find((line: AnyRow) => line.line_status === '已签领')
  if (!signed) {
    flash.value = { message: '没有已签领的实物可归还', error: true }
    return
  }
  await runAction({
    action: '归还实物',
    handover_code: handover.handover_code,
    item_code: signed.item_code,
  })
}

async function syncHandover(handover: AnyRow) {
  await runAction({
    action: '接班同步',
    handover_code: handover.handover_code,
    operator: '接班仓管',
  })
}

async function confirmDeparture() {
  const handover = departureHandover.value
  if (!handover || !selectedKit.value) return
  await runAction({
    action: '确认出发',
    route_code: selectedKit.value.route_code || '',
    receipt_code: handover.receipt.receipt_code,
    idempotency_key: `ui-depart-${handover.receipt.receipt_code}`,
  })
}

onMounted(reload)
</script>

<style scoped>
.kit-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
.kit-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  cursor: pointer;
  transition: border-color 0.15s, box-shadow 0.15s;
}
.kit-card.selected {
  border-color: var(--brand);
  box-shadow: 0 0 0 2px rgb(31 111 235 / 15%);
}
.kit-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 8px;
}
.kit-code {
  margin-left: 6px;
  color: var(--muted);
  font-size: 12px;
}
.kit-status {
  font-size: 12px;
  color: var(--brand);
}
.kit-line {
  margin: 4px 0;
  font-size: 13px;
}
.handover-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
}
.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 12px;
  margin-bottom: 10px;
}
.panel-head h3 {
  margin: 0;
}
.panel-subtitle {
  margin: 18px 0 8px;
  font-size: 14px;
}
.tag-ok {
  color: #15803d;
  font-size: 12px;
  margin-left: 6px;
}
.tag-warn {
  color: #b45309;
  font-size: 12px;
  margin-left: 6px;
}
.blocked-note {
  display: block;
  color: #b42318;
  font-size: 12px;
}
.handover-flash {
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  border-radius: 6px;
  padding: 8px 12px;
  font-size: 13px;
}
.handover-flash.error {
  background: #fef2f2;
  border-color: #fecaca;
  color: #b42318;
}
.departure-box {
  border: 1px dashed var(--border);
  border-radius: 8px;
  padding: 12px;
}
.departure-box ul {
  margin: 8px 0;
  padding-left: 18px;
  font-size: 13px;
}
</style>
