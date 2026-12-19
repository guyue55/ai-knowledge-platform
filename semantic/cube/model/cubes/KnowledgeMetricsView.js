cube('KnowledgeMetricsView', {
  sql: `SELECT * FROM analytics.knowledge_metrics`,

  measures: {
    count: {
      type: 'count',
      title: '知识记录总数',
    },
  },

  dimensions: {
    stateId: {
      sql: `state_id`,
      type: 'string',
      primaryKey: true,
    },
    tenantId: {
      sql: `tenant_id`,
      type: 'string',
    },
    sourceSystem: {
      sql: `source_system`,
      type: 'string',
    },
    ingestMode: {
      sql: `ingest_mode`,
      type: 'string',
    },
    status: {
      sql: `status`,
      type: 'string',
    },
    authorityTier: {
      sql: `authority_tier`,
      type: 'string',
    },
    productModule: {
      sql: `product_module`,
      type: 'string',
    },
    updatedAt: {
      sql: `updated_at`,
      type: 'time',
    },
  },
});
