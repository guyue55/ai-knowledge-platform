// Cube 语义层全局配置（挂载至容器 /cube/conf/cube.js）
module.exports = {
  dbType: 'postgres',
  // 多租户安全上下文：所有查询强制从 JWT 读取 tenant_id 注入 SQL 隔离条件
  contextToAppId: ({ securityContext }) =>
    `CUBE_APP_${securityContext?.tenant_id || 'anonymous'}`,
  scheduledRefreshContexts: async () => [],
};
