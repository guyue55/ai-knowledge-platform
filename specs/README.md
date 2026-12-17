# Spec-Driven Development (SDD) 规格目录

所有新功能开发前，必须先在此目录下创建独立子目录 `specs/<feature-name>/`，包含以下 3 份文件并确认通过后再进入编码：

1. `requirements.md`：明确目标、`MUST` / `MUST NOT` 边界、权限与多租户要求；
2. `plan.md`：模块拆分、数据表/OpenFGA/Cube 影响面与回滚方案；
3. `validation.md`：可自动化的单元测试、集成测试（含 RLS 隔离）与 Evals 验收清单。
