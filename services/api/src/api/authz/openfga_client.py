"""OpenFGA 两段式权限过滤客户端（强制携带 preshared 认证头与固定 store_id/model_id）。"""

from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class VisibleContainers:
    project_ids: frozenset[str]
    folder_ids: frozenset[str]


class OpenFGAAuthzClient:
    """基于固定 authorization_model_id 的容器粗筛 + Top-K BatchCheck 客户端。"""

    def __init__(
        self,
        *,
        api_url: str,
        store_id: str,
        authorization_model_id: str,
        preshared_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not store_id or not authorization_model_id:
            raise ValueError("store_id and authorization_model_id must be pinned")
        if not preshared_key:
            raise ValueError("preshared_key must be configured for OpenFGA authentication")
        self._api_url = api_url.rstrip("/")
        self._store_id = store_id
        self._model_id = authorization_model_id
        self._headers = {"Authorization": f"Bearer {preshared_key}"}
        self._transport = transport

    async def _post(self, path: str, payload: dict) -> dict:
        async with httpx.AsyncClient(
            base_url=self._api_url,
            headers=self._headers,
            transport=self._transport,
            timeout=5.0,
        ) as client:
            resp = await client.post(path, json=payload)
            resp.raise_for_status()
            return resp.json()

    async def list_project_ids(self, user_id: str, *, relation: str) -> frozenset[str]:
        """由授权服务枚举指定关系的项目，查看和编辑权限分别使用。"""
        data = await self._post(
            f"/stores/{self._store_id}/list-objects",
            {
                "authorization_model_id": self._model_id,
                "user": f"user:{user_id}",
                "relation": relation,
                "type": "project",
            },
        )
        return frozenset(obj.removeprefix("project:") for obj in data.get("objects", []))

    async def list_visible_containers(self, user_id: str) -> VisibleContainers:
        """同时枚举可见 project 与 folder（OpenFGA 自动展开 folder.parent 可继承子树）。"""
        project_ids = await self.list_project_ids(user_id, relation="viewer")
        folder_resp = await self._post(
            f"/stores/{self._store_id}/list-objects",
            {
                "authorization_model_id": self._model_id,
                "user": f"user:{user_id}",
                "relation": "viewer",
                "type": "folder",
            },
        )
        folder_ids = frozenset(
            obj.removeprefix("folder:") for obj in folder_resp.get("objects", [])
        )
        return VisibleContainers(project_ids=project_ids, folder_ids=folder_ids)

    async def batch_check_documents(
        self, user_id: str, document_ids: list[str]
    ) -> set[str]:
        """对候选文档分批（每批 ≤50）执行 OpenFGA BatchCheck 精确裁决。"""
        if not document_ids:
            return set()
        user_ref = f"user:{user_id}"
        allowed: set[str] = set()
        for start in range(0, len(document_ids), 50):
            batch = document_ids[start : start + 50]
            checks = [
                {
                    "correlation_id": f"doc_{idx}",
                    "tuple_key": {
                        "user": user_ref,
                        "relation": "viewer",
                        "object": f"document:{doc_id}",
                    },
                }
                for idx, doc_id in enumerate(batch)
            ]
            data = await self._post(
                f"/stores/{self._store_id}/batch-check",
                {
                    "authorization_model_id": self._model_id,
                    "checks": checks,
                },
            )
            results = data.get("result", {})
            for idx, doc_id in enumerate(batch):
                item = results.get(f"doc_{idx}", {})
                if item.get("allowed") is True:
                    allowed.add(doc_id)
        return allowed

    async def write_document_tuples(
        self, *, document_id: str, project_id: str, folder_id: str | None
    ) -> None:
        """为新入库文档写入 OpenFGA 容器继承关系（固定 authorization_model_id）。"""
        tuples = [
            {
                "user": f"project:{project_id}",
                "relation": "project",
                "object": f"document:{document_id}",
            }
        ]
        if folder_id:
            tuples.append(
                {
                    "user": f"folder:{folder_id}",
                    "relation": "folder",
                    "object": f"document:{document_id}",
                }
            )
        await self._post(
            f"/stores/{self._store_id}/write",
            {
                "authorization_model_id": self._model_id,
                # 幂等写入：增量更新重复关系直接忽略，缺失关系仍补齐，真实鉴权/模型错误照常抛出
                "writes": {"tuple_keys": tuples, "on_duplicate": "ignore"},
            },
        )

    async def replace_document_tuples(
        self,
        *,
        document_id: str,
        old_project_id: str,
        old_folder_id: str | None,
        new_project_id: str,
        new_folder_id: str | None,
    ) -> None:
        """文档迁移容器时先清理旧容器关系再写入新关系，防止旧项目/文件夹成员残留读权限。"""
        deletes: list[dict[str, str]] = []
        writes: list[dict[str, str]] = []
        if old_project_id != new_project_id:
            deletes.append(
                {"user": f"project:{old_project_id}", "relation": "project", "object": f"document:{document_id}"}
            )
            writes.append(
                {"user": f"project:{new_project_id}", "relation": "project", "object": f"document:{document_id}"}
            )
        if old_folder_id != new_folder_id:
            if old_folder_id:
                deletes.append(
                    {"user": f"folder:{old_folder_id}", "relation": "folder", "object": f"document:{document_id}"}
                )
            if new_folder_id:
                writes.append(
                    {"user": f"folder:{new_folder_id}", "relation": "folder", "object": f"document:{document_id}"}
                )
        if not deletes and not writes:
            return
        payload: dict[str, object] = {"authorization_model_id": self._model_id}
        if deletes:
            payload["deletes"] = {"tuple_keys": deletes}
        if writes:
            payload["writes"] = {"tuple_keys": writes}
        await self._post(f"/stores/{self._store_id}/write", payload)

    async def sync_document_tuples(
        self,
        *,
        document_id: str,
        project_id: str,
        folder_id: str | None,
    ) -> None:
        """按 OpenFGA 实际关系与目标容器幂等对账（清理所有过期 project/folder 关系并补齐目标关系）。"""
        obj = f"document:{document_id}"
        desired_list = [
            {"user": f"project:{project_id}", "relation": "project", "object": obj}
        ]
        if folder_id:
            desired_list.append(
                {"user": f"folder:{folder_id}", "relation": "folder", "object": obj}
            )
        desired_set = {(t["user"], t["relation"], t["object"]) for t in desired_list}

        existing_tuples: list[dict[str, str]] = []
        for rel in ("project", "folder"):
            data = await self._post(
                f"/stores/{self._store_id}/read",
                {
                    "tuple_key": {"relation": rel, "object": obj},
                    "consistency": "HIGHER_CONSISTENCY",
                },
            )
            for entry in data.get("tuples", []):
                key = entry.get("key") or {}
                if key.get("user") and key.get("relation") and key.get("object"):
                    existing_tuples.append(
                        {
                            "user": str(key["user"]),
                            "relation": str(key["relation"]),
                            "object": str(key["object"]),
                        }
                    )

        existing_set = {(t["user"], t["relation"], t["object"]) for t in existing_tuples}
        deletes = [t for t in existing_tuples if (t["user"], t["relation"], t["object"]) not in desired_set]
        writes = [t for t in desired_list if (t["user"], t["relation"], t["object"]) not in existing_set]
        if not deletes and not writes:
            return
        payload: dict[str, object] = {"authorization_model_id": self._model_id}
        if deletes:
            payload["deletes"] = {"tuple_keys": deletes, "on_missing": "ignore"}
        if writes:
            payload["writes"] = {"tuple_keys": writes, "on_duplicate": "ignore"}
        await self._post(f"/stores/{self._store_id}/write", payload)

    async def write_project_tenant(self, project_id: str, tenant_id: str) -> None:
        """确保持久化项目归属到指定空间，不授予普通成员可见权限。"""
        key = {"user": f"tenant:{tenant_id}", "relation": "tenant", "object": f"project:{project_id}"}
        await self._post(
            f"/stores/{self._store_id}/write",
            {
                "authorization_model_id": self._model_id,
                "writes": {"tuple_keys": [key]},
            },
        )

    async def project_has_tenant(self, project_id: str, tenant_id: str) -> bool:
        """对写入结果未知或重复的请求按精确关系回读。"""
        key = {"user": f"tenant:{tenant_id}", "relation": "tenant", "object": f"project:{project_id}"}
        data = await self._post(
            f"/stores/{self._store_id}/read",
            {"tuple_key": key, "consistency": "HIGHER_CONSISTENCY"},
        )
        # 服务端会返回 condition: null；只认可目标无条件元组。
        for entry in data.get("tuples", []):
            returned = entry.get("key") or {}
            if not returned.get("condition") and all(returned.get(field) == value for field, value in key.items()):
                return True
        return False

    async def check_relation(self, *, user_id: str, relation: str, object_ref: str) -> bool:
        """检查用户对指定对象是否具有特定关系（固定 authorization_model_id）。"""
        data = await self._post(
            f"/stores/{self._store_id}/check",
            {
                "authorization_model_id": self._model_id,
                "tuple_key": {
                    "user": f"user:{user_id}",
                    "relation": relation,
                    "object": object_ref,
                },
            },
        )
        return data.get("allowed") is True

    async def read_object_tuples(self, object_ref: str) -> list[dict[str, str]]:
        """读取绑定到某对象的直接授权关系元组（仅限 user:* 主体）。"""
        data = await self._post(
            f"/stores/{self._store_id}/read",
            {"tuple_key": {"object": object_ref}},
        )
        items: list[dict[str, str]] = []
        for entry in data.get("tuples", []):
            key = entry.get("key", {})
            user = key.get("user", "")
            relation = key.get("relation", "")
            if user.startswith("user:") and relation in {"admin", "editor", "viewer"}:
                items.append({"user_id": user.removeprefix("user:"), "relation": relation})
        return items

    async def grant_relation(self, *, user_id: str, relation: str, object_ref: str) -> None:
        """授予指定用户在对象上的关系元组（固定 authorization_model_id）。"""
        await self._post(
            f"/stores/{self._store_id}/write",
            {
                "authorization_model_id": self._model_id,
                "writes": {
                    "tuple_keys": [
                        {
                            "user": f"user:{user_id}",
                            "relation": relation,
                            "object": object_ref,
                        }
                    ]
                },
            },
        )

    async def revoke_relation(self, *, user_id: str, relation: str, object_ref: str) -> None:
        """即时撤销指定用户在对象上的关系元组（固定 authorization_model_id）。"""
        await self._post(
            f"/stores/{self._store_id}/write",
            {
                "authorization_model_id": self._model_id,
                "deletes": {
                    "tuple_keys": [
                        {
                            "user": f"user:{user_id}",
                            "relation": relation,
                            "object": object_ref,
                        }
                    ]
                },
            },
        )

    async def set_project_public_viewer(
        self, *, project_id: str, tenant_id: str, is_public: bool
    ) -> None:
        """安全切换知识库空间内可见（幂等写入/撤销 tenant#member -> viewer 元组）。"""
        tuple_key = {
            "user": f"tenant:{tenant_id}#member",
            "relation": "viewer",
            "object": f"project:{project_id}",
        }
        payload: dict[str, object] = {"authorization_model_id": self._model_id}
        if is_public:
            payload["writes"] = {"tuple_keys": [tuple_key]}
        else:
            payload["deletes"] = {"tuple_keys": [tuple_key]}
        try:
            await self._post(f"/stores/{self._store_id}/write", payload)
        except httpx.HTTPStatusError as exc:
            body_text = exc.response.text.lower()
            if exc.response.status_code == 400 and (
                "already exists" in body_text or "does not exist" in body_text
            ):
                return
            raise
