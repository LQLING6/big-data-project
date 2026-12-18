<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { request } from '../api'

type ReviewFilter = 'pending' | 'approved' | 'rejected' | 'superseded' | 'all'
type ReviewStatus = Exclude<ReviewFilter, 'all'>

interface Evidence {
  quote?: string
  source_url?: string
  origin?: string
  captured_at?: string
  parser_version?: string
}
interface DeadlineValue {
  kind?: string
  precision?: string
  at?: string | null
  on_date?: string | null
  deadline_precision?: string
  deadline_at?: string | null
  deadline_date?: string | null
  unknown_reason?: string | null
  evidence?: Evidence
}
interface ProposedSummary {
  title: string
  organizer: string
  category: string
  edition: string
  track: string
  school_scope: string | null
  allowed_levels: string[]
  allowed_majors: string[]
  grade_min: number | null
  grade_max: number | null
  entry_url: string | null
  event_date: string | null
  deadlines: DeadlineValue[]
  field_evidence: Record<string, Evidence>
  field_states: Record<string, { status: string; evidence?: Evidence | null }>
  body: string
  notice_version: number
  parser_version: string
}
interface PublishedSnapshot {
  competition_id: number
  version: number
  title: string
  organizer: string
  category: string
  summary: string
  edition: string
  track: string | null
  allowed_school: string | null
  allowed_levels: string[]
  allowed_majors: string[]
  deadline_precision: string
  deadline_at: string | null
  deadline_date: string | null
  event_date: string | null
  entry_url: string | null
  calendar_entries: DeadlineValue[]
  evidence: Record<string, unknown>
}
interface Decision {
  status: ReviewStatus
  actor_id: number
  reviewed_at: string
  reason: string
  competition_version: number | null
  notice_version_id: number | null
}
interface ReviewSummary {
  review_id: number
  status: ReviewStatus
  review_kind: 'new' | 'update'
  source_id: number
  competition_id: number
  notice_id: number
  notice_version_id: number
  external_key: string
  title: string
  edition: string
  track: string
  school_scope: string | null
  submitted_at: string
  submitted_by: number | null
  reason: string
  supersedes_review_id: number | null
  decision: Decision | null
}
interface ReviewDetail {
  review: ReviewSummary & { superseded_by: number | null; corrections: Record<string, unknown>[] }
  notice: Record<string, unknown>
  published: PublishedSnapshot | null
  proposed: ProposedSummary
  field_comparison: ComparisonItem[]
}
interface ComparisonItem {
  field: string
  published: unknown
  proposed: unknown
  changed: boolean
  published_evidence?: Evidence | null
  evidence?: Evidence | null
}

const emit = defineEmits<{ changed: [] }>()
const filter = ref<ReviewFilter>('pending')
const items = ref<ReviewSummary[]>([])
const selectedId = ref<number | null>(null)
const detail = ref<ReviewDetail | null>(null)
const loading = ref(false)
const working = ref(false)
const error = ref('')
const feedback = ref('')
const reason = ref('')
const correcting = ref(false)
const correctionText = ref('')

const filters: ReviewFilter[] = ['pending', 'approved', 'rejected', 'superseded', 'all']
const statusLabels: Record<ReviewFilter, string> = {
  pending: '待审',
  approved: '已发布',
  rejected: '已驳回',
  superseded: '已替代',
  all: '全部',
}
const primaryDeadline = computed(() =>
  detail.value?.proposed.deadlines.find(item => item.kind === 'organizer_registration')
  ?? detail.value?.proposed.deadlines[0]
  ?? null,
)
const changedCount = computed(() => detail.value?.field_comparison.filter(item => item.changed).length ?? 0)
const canDecide = computed(() => detail.value?.review.status === 'pending')
const canCorrect = computed(() => detail.value?.review.status === 'pending' || detail.value?.review.status === 'rejected')
const orderedComparison = computed(() => [...(detail.value?.field_comparison ?? [])].sort((a, b) => Number(b.changed) - Number(a.changed)))
const selectedSummary = computed(() => items.value.find(item => item.review_id === selectedId.value) ?? null)

function formatTime(value: string | null | undefined) {
  if (!value) return '未记录'
  const parsed = Date.parse(value)
  if (Number.isNaN(parsed)) return value
  return new Date(parsed).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' })
}

function formatDeadline(value: DeadlineValue | null | undefined) {
  if (!value) return '未列出'
  const precision = value.precision ?? value.deadline_precision ?? 'unknown'
  if (precision === 'datetime') return formatTime(value.at ?? value.deadline_at)
  if (precision === 'date') return value.on_date ?? value.deadline_date ?? '日期待确认'
  return value.unknown_reason === 'extraction_failed' ? '提取失败' : '原文未公布'
}

function displayValue(value: unknown) {
  if (value === null || value === undefined || value === '') return '未公布'
  if (Array.isArray(value)) return value.length ? value.join('、') : '未列出'
  if (typeof value === 'object') {
    const record = value as Record<string, unknown>
    if ('precision' in record || 'deadline_precision' in record) return formatDeadline(record as DeadlineValue)
    return JSON.stringify(value)
  }
  return String(value)
}

function fieldLabel(field: string) {
  const labels: Record<string, string> = {
    title: '赛事名称',
    organizer: '主办方',
    category: '分类',
    summary: '摘要',
    edition: '届次',
    track: '赛道',
    school_scope: '学校范围',
    allowed_levels: '培养层次',
    allowed_majors: '专业范围',
    grade_min: '最低年级',
    grade_max: '最高年级',
    entry_url: '报名入口',
    event_date: '比赛日期',
    'deadline.school_selection': '校内选拔截止',
    'deadline.organizer_registration': '主办方报名截止',
    'deadline.competition_schedule': '比赛日程',
  }
  return labels[field] ?? field
}

async function loadList(selectId: number | null = null) {
  loading.value = true
  error.value = ''
  try {
    items.value = await request<ReviewSummary[]>(`/admin/reviews?status=${filter.value}`)
    const target = selectId ?? selectedId.value
    if (target !== null && items.value.some(item => item.review_id === target)) {
      await loadDetail(target)
    } else {
      selectedId.value = null
      detail.value = null
      correcting.value = false
    }
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : '待审列表加载失败'
  } finally {
    loading.value = false
  }
}

async function loadDetail(reviewId: number) {
  selectedId.value = reviewId
  error.value = ''
  feedback.value = ''
  reason.value = ''
  correcting.value = false
  try {
    detail.value = await request<ReviewDetail>(`/admin/reviews/${reviewId}`)
    correctionText.value = JSON.stringify(detail.value.notice, null, 2)
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : '审核详情加载失败'
  }
}

async function selectReview(item: ReviewSummary) {
  if (working.value) return
  await loadDetail(item.review_id)
}

function openLinkedReview(reviewId: number | null) {
  if (reviewId !== null) void loadDetail(reviewId)
}

function setFilter(value: ReviewFilter) {
  if (working.value || filter.value === value) return
  filter.value = value
  selectedId.value = null
  detail.value = null
  void loadList()
}

function validateReason() {
  if (reason.value.trim().length < 3) {
    error.value = '请填写至少 3 个字符的审核原因。'
    return false
  }
  return true
}

async function decide(action: 'approve' | 'reject') {
  if (!detail.value || !validateReason() || working.value) return
  working.value = true
  error.value = ''
  feedback.value = ''
  try {
    await request(`/admin/reviews/${detail.value.review.review_id}/${action}`, {
      method: 'POST',
      body: JSON.stringify({ reason: reason.value.trim() }),
    })
    feedback.value = action === 'approve' ? '已批准并发布，公开赛事与提醒计划已更新。' : '已驳回，公开赛事保持原版本。'
    if (action === 'approve') emit('changed')
    detail.value = null
    selectedId.value = null
    await loadList(null)
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : '审核操作失败'
  } finally {
    working.value = false
  }
}

async function submitCorrection() {
  if (!detail.value || !validateReason() || working.value) return
  let corrected: Record<string, unknown>
  try {
    const parsed: unknown = JSON.parse(correctionText.value)
    if (parsed === null || Array.isArray(parsed) || typeof parsed !== 'object') throw new Error('通知内容必须是 JSON 对象。')
    corrected = parsed as Record<string, unknown>
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : '修正 JSON 解析失败'
    return
  }
  working.value = true
  error.value = ''
  feedback.value = ''
  try {
    const result = await request<{ review_id: number; status: string; old_review_id: number }>(
      `/admin/reviews/${detail.value.review.review_id}/correct`,
      { method: 'POST', body: JSON.stringify({ reason: reason.value.trim(), notice: corrected }) },
    )
    feedback.value = `已生成新的待审记录 #${result.review_id}，原记录 #${result.old_review_id} 已替代，仍需再次批准。`
    filter.value = 'pending'
    correcting.value = false
    await loadList(result.review_id)
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : '修正提交失败'
  } finally {
    working.value = false
  }
}

onMounted(() => { void loadList() })
</script>

<template>
  <section class="review-workspace">
    <div class="section-heading">
      <div>
        <span class="eyebrow">NOTICE VERIFICATION</span>
        <h1>通知审核</h1>
        <p>真实通知先进入待审区；批准后才进入公开赛事，延期更新不会提前替换已发布截止时间。</p>
      </div>
      <button class="button button-outline" :disabled="loading || working" @click="loadList()">刷新列表</button>
    </div>

    <div class="review-filters" role="tablist" aria-label="审核状态筛选">
      <button
        v-for="item in filters"
        :key="item"
        type="button"
        :class="{ active: filter === item }"
        :aria-pressed="filter === item"
        :disabled="working"
        @click="setFilter(item)"
      >
        {{ statusLabels[item] }}
      </button>
    </div>

    <div v-if="error" class="error-banner review-banner" role="alert">
      {{ error }}
      <button type="button" aria-label="关闭错误提示" @click="error = ''">×</button>
    </div>
    <div v-if="feedback" class="review-feedback" role="status">{{ feedback }}</div>

    <div class="review-layout">
      <aside class="panel review-list" aria-label="审核记录列表">
        <div class="review-list-head">
          <h3>{{ statusLabels[filter] }}记录</h3>
          <span>{{ items.length }} 条</span>
        </div>
        <div v-if="loading" class="review-empty">正在加载审核记录…</div>
        <div v-else-if="!items.length" class="review-empty">当前筛选下没有审核记录。</div>
        <template v-else>
          <button
            v-for="item in items"
            :key="item.review_id"
            type="button"
            :class="['review-item', { active: selectedId === item.review_id }]"
            @click="selectReview(item)"
          >
            <span :class="['review-status', `status-${item.status}`]">{{ statusLabels[item.status] }}</span>
            <strong>{{ item.title || '未命名通知' }}</strong>
            <small>#{{ item.review_id }} · {{ item.review_kind === 'update' ? '已发布赛事更新' : '新赛事' }}</small>
            <small>{{ item.edition }} · {{ item.track }}</small>
            <small>提交：{{ formatTime(item.submitted_at) }}</small>
          </button>
        </template>
      </aside>

      <section class="panel review-detail" aria-live="polite">
        <div v-if="!detail" class="review-empty review-empty-large">
          <span>⌕</span>
          <strong>选择一条审核记录</strong>
          <p>查看待审字段、已发布版本、原文证据和操作记录。</p>
        </div>

        <template v-else>
          <header class="review-detail-head">
            <div>
              <span :class="['review-status', `status-${detail.review.status}`]">{{ statusLabels[detail.review.status] }}</span>
              <h2>{{ detail.proposed.title }}</h2>
              <p>
                审核记录 #{{ detail.review.review_id }} · 赛事 #{{ detail.review.competition_id }} ·
                通知版本 #{{ detail.review.notice_version_id }} ·
                {{ detail.review.review_kind === 'update' ? '更新已发布赛事' : '新赛事首次发布' }}
              </p>
            </div>
            <div v-if="detail.published" class="published-chip">
              当前公开版本 <strong>v{{ detail.published.version }}</strong>
            </div>
            <div v-else class="published-chip published-chip-new">尚未公开</div>
          </header>

          <div v-if="detail.review.decision" class="review-decision">
            <strong>{{ detail.review.decision.status === 'approved' ? '已批准发布' : '已驳回' }}</strong>
            <span>{{ formatTime(detail.review.decision.reviewed_at) }} · 操作者 #{{ detail.review.decision.actor_id }}</span>
            <p>{{ detail.review.decision.reason }}</p>
            <small v-if="detail.review.decision.competition_version">发布版本 v{{ detail.review.decision.competition_version }}</small>
          </div>

          <div class="review-overview">
            <article>
              <span>待审摘要</span>
              <dl>
                <dt>主办方</dt><dd>{{ detail.proposed.organizer }}</dd>
                <dt>届次 / 赛道</dt><dd>{{ detail.proposed.edition }} · {{ detail.proposed.track }}</dd>
                <dt>学校范围</dt><dd>{{ detail.proposed.school_scope || '未限定/未公布' }}</dd>
                <dt>主办方截止</dt><dd>{{ formatDeadline(primaryDeadline) }}</dd>
                <dt>报名入口</dt><dd>{{ detail.proposed.entry_url || '未公布' }}</dd>
              </dl>
            </article>
            <article v-if="detail.published">
              <span>当前公开版本</span>
              <dl>
                <dt>赛事名称</dt><dd>{{ detail.published.title }}</dd>
                <dt>届次 / 赛道</dt><dd>{{ detail.published.edition }} · {{ detail.published.track || '未登记' }}</dd>
                <dt>学校范围</dt><dd>{{ detail.published.allowed_school || '未限定/未公布' }}</dd>
                <dt>主办方截止</dt><dd>{{ formatDeadline({ precision: detail.published.deadline_precision, at: detail.published.deadline_at, on_date: detail.published.deadline_date }) }}</dd>
                <dt>报名入口</dt><dd>{{ detail.published.entry_url || '未公布' }}</dd>
              </dl>
            </article>
            <article v-else>
              <span>发布说明</span>
              <dl>
                <dt>当前状态</dt><dd>尚未进入公开列表</dd>
                <dt>审核类型</dt><dd>新赛事首次核验</dd>
                <dt>解析版本</dt><dd>{{ detail.proposed.parser_version }}</dd>
                <dt>输入版本</dt><dd>第 {{ detail.proposed.notice_version }} 版</dd>
              </dl>
            </article>
          </div>

          <div class="comparison-title">
            <h3>字段与证据对照</h3>
            <span>{{ changedCount }} 项变化</span>
          </div>
          <div class="comparison-table-wrap">
            <table class="comparison-table">
              <thead><tr><th>字段</th><th>当前公开值</th><th>待审值</th><th>原文证据</th></tr></thead>
              <tbody>
                <tr v-for="item in orderedComparison" :key="item.field" :class="{ changed: item.changed }">
                  <th scope="row">{{ fieldLabel(item.field) }}<small v-if="item.changed">待确认变化</small></th>
                  <td>{{ displayValue(item.published) }}</td>
                  <td><strong>{{ displayValue(item.proposed) }}</strong></td>
                  <td>
                    <blockquote v-if="item.evidence?.quote">{{ item.evidence.quote }}</blockquote>
                    <span v-else class="muted">未提供原文证据</span>
                    <a v-if="item.evidence?.source_url" :href="item.evidence.source_url" target="_blank" rel="noopener noreferrer">查看原文 ↗</a>
                    <small v-if="item.evidence?.parser_version">{{ item.evidence.parser_version }}</small>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <div v-if="canDecide" class="review-actions">
            <h3>审核操作</h3>
            <label>
              <span>审核原因</span>
              <textarea v-model="reason" rows="2" maxlength="500" :disabled="working" placeholder="填写核验依据、驳回原因或修正说明（至少 3 个字符）"></textarea>
            </label>
            <div class="review-action-buttons">
              <button class="button button-primary" type="button" :disabled="working || !reason.trim()" @click="decide('approve')">{{ working ? '处理中…' : '批准并发布' }}</button>
              <button class="button button-outline review-reject" type="button" :disabled="working || !reason.trim()" @click="decide('reject')">驳回</button>
              <button v-if="canCorrect" class="button button-outline" type="button" :disabled="working" @click="correcting = !correcting">{{ correcting ? '收起修正' : '修正后复核' }}</button>
            </div>
          </div>
          <div v-else-if="canCorrect" class="review-actions">
            <h3>复核与修正</h3>
            <label>
              <span>复核原因</span>
              <textarea v-model="reason" rows="2" maxlength="500" :disabled="working" placeholder="填写修正依据（至少 3 个字符）"></textarea>
            </label>
            <div class="review-action-buttons">
              <button class="button button-outline" type="button" :disabled="working" @click="correcting = !correcting">{{ correcting ? '收起修正' : '修正后复核' }}</button>
            </div>
          </div>

          <div v-if="correcting && canCorrect" class="correction-editor">
            <div class="comparison-title">
              <h3>修正通知内容</h3>
              <span>提交后会生成新的待审记录，原记录标记为已替代</span>
            </div>
            <p>保留原有证据字段，仅修改需要纠正的内容。提交后仍需重新批准才会公开。</p>
            <textarea v-model="correctionText" spellcheck="false" rows="18" :disabled="working" aria-label="修正后的通知 JSON"></textarea>
            <div class="review-action-buttons">
              <button class="button button-primary" type="button" :disabled="working || !reason.trim()" @click="submitCorrection">提交修正并重新待审</button>
              <button class="button button-outline" type="button" :disabled="working" @click="correcting = false">取消</button>
            </div>
          </div>

          <div v-if="detail.review.superseded_by" class="info-banner">
            此记录已被审核记录 #{{ detail.review.superseded_by }} 替代，请查看新记录。
            <button class="text-button" type="button" @click="openLinkedReview(detail.review.superseded_by)">打开新记录 ↗</button>
          </div>
          <div v-if="selectedSummary" class="review-footer-note">
            当前选择：#{{ selectedSummary.review_id }} · {{ selectedSummary.external_key }}
          </div>
        </template>
      </section>
    </div>
  </section>
</template>

<style scoped>
.review-workspace{display:grid;gap:20px}
.review-filters{display:flex;flex-wrap:wrap;gap:8px}
.review-filters button{border:1px solid #dfe7dc;border-radius:999px;background:#fffdf9;color:#748071;padding:8px 15px;font-size:12px}
.review-filters button.active{background:#2f643f;border-color:#2f643f;color:#fff;font-weight:650}
.review-banner{margin:0}
.review-feedback{padding:11px 14px;border-radius:8px;background:#edf5e9;border:1px solid #d6e7d0;color:#55734f;font-size:12px}
.review-layout{display:grid;grid-template-columns:minmax(260px,330px) minmax(0,1fr);gap:20px;align-items:start}
.review-list{padding:16px;display:grid;gap:10px;max-height:76vh;overflow:auto}
.review-list-head{display:flex;align-items:center;justify-content:space-between;padding:2px 4px 8px}
.review-list-head h3{font-size:15px}
.review-list-head span{font-size:11px;color:#909b90}
.review-item{display:grid;gap:5px;text-align:left;border:1px solid #e8ede4;border-radius:10px;background:#fffefb;padding:13px;transition:border-color .15s,background .15s}
.review-item:hover{background:#f8faf4;border-color:#ccd9c4}
.review-item.active{border-color:#8eaa82;background:#f1f7ed;box-shadow:0 0 0 2px #e3eedd}
.review-item strong{font-size:13px;line-height:1.5;color:#334d39}
.review-item small{line-height:1.5}
.review-status{display:inline-flex;width:fit-content;border-radius:999px;padding:2px 8px;font-size:10px;font-weight:650;background:#eef2eb;color:#6d7c6d}
.status-pending{background:#f8f0db;color:#917134}
.status-approved{background:#e6f2e5;color:#4f7a50}
.status-rejected{background:#f8e7df;color:#9a5e45}
.status-superseded{background:#edf0f3;color:#6f7884}
.review-detail{padding:24px;min-height:420px;display:grid;gap:18px}
.review-empty{display:grid;place-items:center;gap:5px;text-align:center;color:#8d998e;font-size:12px;padding:20px 8px}
.review-empty-large{min-height:360px}
.review-empty-large span{font-size:31px;color:#a6b5a2}
.review-empty-large strong{color:#596e5c;font-size:15px}
.review-detail-head{display:flex;align-items:flex-start;justify-content:space-between;gap:18px;border-bottom:1px solid #edf0e9;padding-bottom:17px}
.review-detail-head h2{margin:9px 0 5px;font-size:23px;line-height:1.45;color:#294b36}
.review-detail-head p{font-size:11px;margin:0}
.published-chip{white-space:nowrap;border:1px solid #d9e5d4;background:#f2f8ef;border-radius:9px;padding:8px 11px;font-size:11px;color:#577155}
.published-chip-new{background:#faf4e5;border-color:#eee1c3;color:#927334}
.review-decision{background:#f7f4ea;border-left:3px solid #c4ae71;padding:12px 15px;display:grid;gap:4px;font-size:12px;color:#796b4c}
.review-decision p{margin:2px 0 0;color:#6f674f}
.review-decision small{color:#95896a}
.review-overview{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.review-overview article{border:1px solid #e7ede3;border-radius:10px;background:#fcfdf9;padding:14px 16px}
.review-overview article>span{font-size:10px;letter-spacing:.8px;color:#8a9a88;font-weight:650}
.review-overview dl{display:grid;grid-template-columns:86px 1fr;gap:6px 9px;font-size:12px;margin:10px 0 0;line-height:1.65}
.review-overview dt{color:#929e90}
.review-overview dd{margin:0;color:#4e6653;overflow-wrap:anywhere}
.comparison-title{display:flex;align-items:baseline;justify-content:space-between;gap:12px}
.comparison-title h3{font-size:15px}
.comparison-title span{font-size:11px;color:#8b9789}
.comparison-table-wrap{overflow-x:auto;border:1px solid #e5ebe1;border-radius:10px}
.comparison-table{border-collapse:collapse;width:100%;min-width:720px;font-size:11px}
.comparison-table th,.comparison-table td{padding:11px 12px;text-align:left;vertical-align:top;border-bottom:1px solid #eef1ec;line-height:1.65}
.comparison-table thead th{background:#f5f8f2;color:#758374;font-size:10px;letter-spacing:.5px;position:sticky;top:0}
.comparison-table tbody th{font-weight:600;color:#526756;width:120px}
.comparison-table tbody th small{display:block;margin-top:4px;color:#a2734d;font-weight:500}
.comparison-table tr.changed{background:#fffcf3}
.comparison-table td{color:#6b786b}
.comparison-table td strong{color:#35533d;font-weight:600}
.comparison-table blockquote{margin:0 0 5px;padding-left:9px;border-left:2px solid #b7c9aa;color:#708268}
.comparison-table a{display:inline-block;margin-top:3px;font-size:10px}
.comparison-table small{display:block;margin-top:3px}
.muted{color:#a1aaa0}
.review-actions{display:grid;gap:10px;border-top:1px solid #edf0e9;padding-top:16px}
.review-actions h3{font-size:15px}
.review-actions label{display:grid;gap:6px;font-size:11px;color:#758175}
.review-actions textarea,.correction-editor textarea{width:100%;border:1px solid #dce4d7;border-radius:8px;background:#fffefb;padding:10px 12px;color:#445946;resize:vertical;font:12px/1.7 ui-monospace,SFMono-Regular,Consolas,monospace}
.review-action-buttons{display:flex;flex-wrap:wrap;gap:9px}
.review-reject{color:#9a5e45;border-color:#e9d5ca}
.correction-editor{display:grid;gap:10px;border:1px solid #e5e1d1;border-radius:11px;background:#fbf9f1;padding:16px}
.correction-editor p{font-size:11px;color:#7e765d}
.correction-editor textarea{min-height:300px;background:#fffef9}
.review-footer-note{font-size:10px;color:#9ba59a;border-top:1px solid #eff2ed;padding-top:10px}
@media(max-width:1050px){.review-layout{grid-template-columns:1fr}.review-list{max-height:330px}.review-overview{grid-template-columns:1fr}}
@media(max-width:700px){.review-detail{padding:18px 14px}.review-detail-head{flex-direction:column}.comparison-table{min-width:620px}.review-action-buttons .button{flex:1 1 auto}}
</style>
