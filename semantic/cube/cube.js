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

// 强制白名单（Fail-Closed）：必须通过 CUBEJS_ALLOWED_CUBES 显式声明允许查询的受控 View/Cube
const getAllowedCubes = () => {
  const raw = process.env.CUBEJS_ALLOWED_CUBES;
  const items = (raw || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  if (items.length === 0) {
    throw new Error('Forbidden: CUBEJS_ALLOWED_CUBES must be explicitly configured');
  }
  return new Set(items);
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
    for (const cubeName of cubes) {
      if (!allowedCubes.has(cubeName)) {
        throw new Error(`Forbidden: Cube "${cubeName}" is not in CUBEJS_ALLOWED_CUBES allowlist`);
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

  // 4. 适配 Cube v1.8.35 PostgresDriver (generic-pool: acquire/release)，在单连接只读事务中绑定 PG RLS 上下文
  driverFactory: async ({ securityContext }) => {
    const tenantId = requireTenantId(securityContext);
    const { PostgresDriver } = require('@cubejs-backend/postgres-driver');
    const driver = new PostgresDriver({ readOnly: true });
    driver.query = async (sql, values) => {
      const conn = await driver.pool.acquire();
      try {
        await conn.query('BEGIN READ ONLY');
        await conn.query("SELECT set_config('app.tenant_id', $1, true)", [tenantId]);
        const res = await conn.query(sql, values || []);
        await conn.query('COMMIT');
        return res.rows;
      } catch (err) {
        await conn.query('ROLLBACK').catch(() => {});
        throw err;
      } finally {
        await driver.pool.release(conn);
      }
    };
    // Fail-Closed：首期未开放流式查询路径，防止绕过上述单事务 RLS 绑定
    driver.stream = async () => {
      throw new Error('Forbidden: Cube stream() is disabled until transaction-scoped RLS streaming is verified');
    };
    return driver;
  },

  scheduledRefreshContexts: async () => [],
};
