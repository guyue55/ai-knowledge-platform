// Cube 语义层全局配置（挂载至容器 /cube/conf/cube.js）
// 严格遵循多租户 Fail-Closed 原则：任何缺失 tenant_id 的请求一律拒绝
const requireTenantId = (securityContext) => {
  const tenantId = securityContext?.tenant_id;
  if (!tenantId || typeof tenantId !== 'string') {
    throw new Error('Forbidden: missing tenant_id in Cube securityContext');
  }
  return tenantId;
};

module.exports = {
  dbType: 'postgres',

  // 1. 隔离预聚合缓存与数据模型编译空间
  contextToAppId: ({ securityContext }) =>
    `CUBE_APP_${requireTenantId(securityContext)}`,

  // 2. 隔离各租户的查询队列与连接编排器
  contextToOrchestratorId: ({ securityContext }) =>
    `CUBE_ORCH_${requireTenantId(securityContext)}`,

  // 3. 强制行级安全拦截：所有查询必须携带合法 tenant_id，并自动注入对应视图/Cube 租户过滤
  queryRewrite: (query, { securityContext }) => {
    const tenantId = requireTenantId(securityContext);
    const cubes = new Set(
      [...(query.measures || []), ...(query.dimensions || []), ...(query.timeDimensions || []).map((d) => d.dimension)]
        .map((member) => String(member).split('.')[0])
        .filter(Boolean)
    );
    query.filters = query.filters || [];
    for (const cubeName of cubes) {
      query.filters.push({
        member: `${cubeName}.tenantId`,
        operator: 'equals',
        values: [tenantId],
      });
    }
    return query;
  },

  scheduledRefreshContexts: async () => [],
};
