const AUTHORITY_TIER_LABELS: Record<string, string> = {
  official: '官方权威',
  curated: '精选审校',
  reference: '参考资料',
};

const INGEST_MODE_LABELS: Record<string, string> = {
  raw: '原文',
  distill: '提炼',
  auto: '自动',
};

const SOURCE_SYSTEM_LABELS: Record<string, string> = {
  web_workspace: '工作台导入',
  file_upload: '文件上传',
  nexusflow_tickets: 'NexusFlow 工单',
};

const JOB_STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  processing: '处理中',
  indexed: '已完成',
  failed: '失败',
  discarded: '已忽略',
  deleted: '已删除',
};

export function formatAuthorityTier(tier: string): string {
  return AUTHORITY_TIER_LABELS[tier] ?? tier;
}

export function formatIngestMode(mode: string): string {
  return INGEST_MODE_LABELS[mode] ?? mode;
}

export function formatSourceSystem(source: string): string {
  return SOURCE_SYSTEM_LABELS[source] ?? source;
}

export function formatJobStatus(status: string): string {
  return JOB_STATUS_LABELS[status] ?? status;
}

export function formatAnalyticsLabel(metric: string, label: string): string {
  if (metric === 'by_authority') return formatAuthorityTier(label);
  if (metric === 'by_status') return formatJobStatus(label);
  return label;
}
