// Cube 语义层全局配置（挂载至容器 /cube/conf/cube.js）
// 严格遵循多租户 Fail-Closed 原则：任何缺失 tenant_id 或未命中受控 Cube 的查询一律拒绝
const requireTenantId = (securityContext) => {
  const tenantId = securityContext?.tenant_id;
  if (!tenantId || typeof tenantId !== 'string') {
    throw new Error('Forbidden: missing tenant_id in Cube securityContext');
  }
  return tenantId;
};

const collectFilterMembers = (filters, out) => {
  if (!Array.isArray(filters)) return;
  for (const f of filters) {
    if (!f || typeof f !== 'object') continue;
    if (f.member) out.push(f.member);
    if (f.dimension) out.push(f.dimension);
    if (Array.isArray(f.and)) collectFilterMembers(f.and, out);
    if (Array.isArray(f.or)) collectFilterMembers(f.or, out);
  }
};

const CUBE_IDENT_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;

// 可选白名单：生产与 Phase 3 验收时通过环境变量列出允许查询的受控 View/Cube（逗号分隔）
const getAllowedCubes = () => {
  const raw = process.env.CUBEJS_ALLOWED_CUBES;
  if (!raw || !raw.trim()) return null;
  return new Set(
    raw
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
  );
};

module.exports = {
  dbType: 'postgres',

  // 1. 隔离预聚合缓存与数据模型编译空间
  contextToAppId: ({ securityContext }) =>
    `CUBE_APP_${requireTenantId(securityContext)}`,

  // 2. 隔离各租户的查询队列与连接编排器
  contextToOrchestratorId: ({ securityContext }) =>
    `CUBE_ORCH_${requireTenantId(securityContext)}`,

  // 3. 强制行级安全拦截：覆盖 measures / dimensions / timeDimensions / segments / filters
  queryRewrite: (query, { securityContext }) => {
    const tenantId = requireTenantId(securityContext);
    const members = [
      ...(query.measures || []),
      ...(query.dimensions || []),
      ...(query.segments || []),
      ...(query.timeDimensions || []).map((d) => d?.dimension),
    ];
    collectFilterMembers(query.filters, members);

    const cubes = new Set();
    for (const m of members) {
      if (typeof m !== 'string' || !m.includes('.')) continue;
      const cubeName = m.split('.')[0];
      if (!CUBE_IDENT_RE.test(cubeName)) {
        throw new Error(`Forbidden: invalid Cube identifier "${cubeName}"`);
      }
      cubes.add(cubeName);
    }
    if (cubes.size === 0) {
      throw new Error('Forbidden: Cube query must reference at least one governed cube/view');
    }

    const allowedCubes = getAllowedCubes();
    if (allowedCubes) {
      for (const cubeName of cubes) {
        if (!allowedCubes.has(cubeName)) {
          throw new Error(`Forbidden: Cube "${cubeName}" is not in CUBEJS_ALLOWED_CUBES allowlist`);
        }
      }
    }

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

  // 4. 在单连接只读事务中绑定 PostgreSQL RLS 上下文，兼容 PgBouncer transaction pooling
  driverFactory: async ({ securityContext }) => {
    const tenantId = requireTenantId(securityContext);
    const { PostgresDriver } = require('@cubejs-backend/postgres-driver');
    const driver = new PostgresDriver({ readOnly: true });
    driver.query = async (sql, values) => {
      const client = await driver.pool.connect();
      try {
        await client.query('BEGIN READ ONLY');
        await client.query("SELECT set_config('app.tenant_id', $1, true)", [tenantId]);
        const res = await client.query(sql, values || []);
        await client.query('COMMIT');
        return res.rows;
      } catch (err) {
        await client.query('ROLLBACK').catch(() => {});
        throw err;
      } finally {
        client.release();
      }
    };
    return driver;
  },

  scheduledRefreshContexts: async () => [],
};
