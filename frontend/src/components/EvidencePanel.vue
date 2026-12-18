<script setup lang="ts">
import { computed } from 'vue'
import type { CompetitionEvidence, SourceEvidence } from '../types'

interface EvidenceRow {
  group: string
  key: string
  label: string
  quote: string
  source: string
  meta: string
}

const props = defineProps<{
  evidence: CompetitionEvidence
  sourceUrl?: string
}>()

const fieldLabels: Record<string, string> = {
  title: '赛事名称',
  organizer: '主办方',
  eligibility: '资格条件',
  allowed_levels: '培养层次',
  allowed_majors: '专业范围',
  grade_range: '年级范围',
  school_scope: '学校范围',
  entry_url: '报名入口',
  event_date: '比赛日期',
  deadlines: '时间节点',
}
const deadlineLabels: Record<string, string> = {
  organizer_registration: '主办方报名截止',
  school_selection: '校内选拔截止',
  competition_schedule: '比赛日程',
  deadline: '主办方报名截止',
}
const stateLabels: Record<string, string> = {
  explicit_unlimited: '原文明确不限',
  not_published: '原文未公布',
  extraction_failed: '提取失败',
}
const dateTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  dateStyle: 'medium',
  timeStyle: 'short',
})

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function asEvidence(value: unknown): SourceEvidence | null {
  if (!isRecord(value) || typeof value.quote !== 'string' || !value.quote.trim()) return null
  return value as unknown as SourceEvidence
}

function httpSource(value: string): string {
  return /^https?:\/\//i.test(value) ? value : ''
}

function formatDate(value: unknown): string {
  if (typeof value !== 'string' || !value) return '时间待确认'
  const parsed = Date.parse(value)
  return Number.isNaN(parsed) ? value : dateTime.format(new Date(parsed))
}

function deadlineMeta(evidence: SourceEvidence): string {
  const precision = String(evidence.precision ?? evidence.deadline_precision ?? 'unknown')
  if (precision === 'datetime') return `精确时间：${formatDate(evidence.at ?? evidence.deadline_at)}`
  if (precision === 'date') return `日期精度：${String(evidence.on_date ?? evidence.deadline_date ?? '待确认')}`
  return String(evidence.unknown_reason) === 'extraction_failed' ? '时间提取失败' : '原文未公布时间'
}

const rows = computed<EvidenceRow[]>(() => {
  const evidence = props.evidence
  const result: EvidenceRow[] = []
  const fallbackSource = props.sourceUrl ?? ''
  const fields = isRecord(evidence.fields) ? evidence.fields : {}
  for (const [key, value] of Object.entries(fields)) {
    const item = asEvidence(value)
    if (!item) continue
    result.push({
      group: '字段证据',
      key: `field-${key}`,
      label: fieldLabels[key] ?? key,
      quote: item.quote,
      source: item.source_url ?? fallbackSource,
      meta: item.parser_version ? `解析版本：${item.parser_version}` : '',
    })
  }

  const deadlineMap = isRecord(evidence.deadlines) ? evidence.deadlines : {}
  for (const [kind, value] of Object.entries(deadlineMap)) {
    const item = asEvidence(value)
    if (!item) continue
    result.push({
      group: '时间证据',
      key: `deadline-${kind}`,
      label: deadlineLabels[kind] ?? kind,
      quote: item.quote,
      source: item.source_url ?? fallbackSource,
      meta: deadlineMeta(item),
    })
  }
  if (!Object.keys(deadlineMap).length) {
    const organizer = asEvidence(evidence.deadline)
    if (organizer) {
      result.push({
        group: '时间证据',
        key: 'deadline-organizer',
        label: deadlineLabels.organizer_registration,
        quote: organizer.quote,
        source: organizer.source_url ?? fallbackSource,
        meta: deadlineMeta(organizer),
      })
    }
  }

  const missing = isRecord(evidence.missing_fields) ? evidence.missing_fields : {}
  for (const [field, value] of Object.entries(missing)) {
    if (!isRecord(value)) continue
    const state = String(value.status ?? '')
    const item = asEvidence(value.evidence)
    result.push({
      group: '缺失状态',
      key: `missing-${field}`,
      label: fieldLabels[field] ?? field,
      quote: item?.quote ?? '',
      source: item?.source_url ?? fallbackSource,
      meta: `状态：${stateLabels[state] ?? (state || '未记录')}`,
    })
  }

  const skipped = new Set([
    'fields', 'deadlines', 'deadline', 'missing_fields', 'scope', 'entry_url',
    'schema_version', 'parser_version', 'input_notice_version', 'content_hash',
  ])
  for (const [key, value] of Object.entries(evidence)) {
    if (skipped.has(key)) continue
    const item = asEvidence(value)
    if (!item) continue
    result.push({
      group: '其他证据',
      key: `legacy-${key}`,
      label: fieldLabels[key] ?? key,
      quote: item.quote,
      source: item.source_url ?? fallbackSource,
      meta: item.origin ? `来源类型：${item.origin}` : '',
    })
  }
  return result
})
</script>

<template>
  <section class="evidence-panel" aria-label="来源证据">
    <article v-for="item in rows" :key="item.key" class="evidence-card">
      <div class="evidence-card-head">
        <span class="evidence-group">{{ item.group }}</span>
        <strong>{{ item.label }}</strong>
      </div>
      <blockquote v-if="item.quote">{{ item.quote }}</blockquote>
      <p v-if="item.meta" class="evidence-meta">{{ item.meta }}</p>
      <a v-if="httpSource(item.source)" :href="item.source" target="_blank" rel="noopener noreferrer">查看原文 ↗</a>
    </article>
    <p v-if="!rows.length" class="evidence-empty">该记录暂未提供结构化原文证据，请查看来源地址。</p>
  </section>
</template>

<style scoped>
.evidence-panel{display:grid;gap:10px;margin:12px 0 14px}
.evidence-card{border:1px solid #e6ece1;border-left:2px solid #a7bc90;border-radius:8px;background:#f6f8f2;padding:11px 13px}
.evidence-card-head{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.evidence-group{font-size:9px;letter-spacing:.5px;color:#879980;border:1px solid #dce6d6;border-radius:999px;padding:1px 7px}
.evidence-card strong{font-size:12px;color:#405b45}
.evidence-card blockquote{margin:8px 0 0;padding-left:10px;border-left:2px solid #b7c9aa;color:#5f765e;font-size:11px;line-height:1.8}
.evidence-meta{margin:7px 0 0;font-size:10px;color:#929d8e}
.evidence-card a{display:inline-block;margin-top:6px;font-size:10px}
.evidence-empty{margin:0;color:#909b90;font-size:11px;line-height:1.7}
</style>
