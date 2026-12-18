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

    async def list_visible_containers(self, user_id: str) -> VisibleContainers:
        """同时枚举可见 project 与 folder（OpenFGA 自动展开 folder.parent 可继承子树）。"""
        user_ref = f"user:{user_id}"
        proj_resp = await self._post(
            f"/stores/{self._store_id}/list-objects",
            {
                "authorization_model_id": self._model_id,
                "user": user_ref,
                "relation": "viewer",
                "type": "project",
            },
        )
        folder_resp = await self._post(
            f"/stores/{self._store_id}/list-objects",
            {
                "authorization_model_id": self._model_id,
                "user": user_ref,
                "relation": "viewer",
                "type": "folder",
            },
        )
        project_ids = frozenset(
            obj.removeprefix("project:") for obj in proj_resp.get("objects", [])
        )
        folder_ids = frozenset(
            obj.removeprefix("folder:") for obj in folder_resp.get("objects", [])
        )
        return VisibleContainers(project_ids=project_ids, folder_ids=folder_ids)

    async def batch_check_documents(
        self, user_id: str, document_ids: list[str]
    ) -> set[str]:
        """对粗筛召回的 Top-K 候选文档逐项执行 BatchCheck 精确裁决。"""
        if not document_ids:
            return set()
        user_ref = f"user:{user_id}"
        checks = [
            {
                "correlation_id": f"doc_{idx}",
                "tuple_key": {
                    "user": user_ref,
                    "relation": "viewer",
                    "object": f"document:{doc_id}",
                },
            }
            for idx, doc_id in enumerate(document_ids)
        ]
        data = await self._post(
            f"/stores/{self._store_id}/batch-check",
            {
                "authorization_model_id": self._model_id,
                "checks": checks,
            },
        )
        results = data.get("result", {})
        allowed: set[str] = set()
        for idx, doc_id in enumerate(document_ids):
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
                "writes": {"tuple_keys": tuples},
            },
        )
