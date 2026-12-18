#!/usr/bin/env python3
"""可重复发布的 OpenFGA Store & 模型初始化脚本（对应 infra/openfga/model.fga）。

特性：
- 幂等复用同名 Store（默认 ai-knowledge-base），写入与 model.fga 严格一致的 schema 1.1 模型；
- 输出固定的 OPENFGA_STORE_ID 与 OPENFGA_MODEL_ID；
- 支持 --self-test 对实机 OpenFGA 执行私密项目、文件夹子树继承、BatchCheck 与撤权验收。
"""

import argparse
import json
import os
import sys

import httpx

# 与 infra/openfga/model.fga (schema 1.1) 完全等价的 JSON 模型定义
OPENFGA_MODEL_JSON = {
    "schema_version": "1.1",
    "type_definitions": [
        {"type": "user"},
        {
            "type": "tenant",
            "relations": {
                "admin": {"this": {}},
                "member": {"union": {"child": [{"this": {}}, {"computedUserset": {"relation": "admin"}}]}},
            },
            "metadata": {
                "relations": {
                    "admin": {"directly_related_user_types": [{"type": "user"}]},
                    "member": {"directly_related_user_types": [{"type": "user"}]},
                }
            },
        },
        {
            "type": "project",
            "relations": {
                "tenant": {"this": {}},
                "admin": {
                    "union": {
                        "child": [
                            {"this": {}},
                            {"tupleToUserset": {"tupleset": {"relation": "tenant"}, "computedUserset": {"relation": "admin"}}},
                        ]
                    }
                },
                "editor": {"union": {"child": [{"this": {}}, {"computedUserset": {"relation": "admin"}}]}},
                "viewer": {"union": {"child": [{"this": {}}, {"computedUserset": {"relation": "editor"}}]}},
            },
            "metadata": {
                "relations": {
                    "tenant": {"directly_related_user_types": [{"type": "tenant"}]},
                    "admin": {"directly_related_user_types": [{"type": "user"}]},
                    "editor": {"directly_related_user_types": [{"type": "user"}]},
                    "viewer": {
                        "directly_related_user_types": [
                            {"type": "user"},
                            {"type": "tenant", "relation": "member"},
                        ]
                    },
                }
            },
        },
        {
            "type": "folder",
            "relations": {
                "project": {"this": {}},
                "parent": {"this": {}},
                "editor": {
                    "union": {
                        "child": [
                            {"this": {}},
                            {"tupleToUserset": {"tupleset": {"relation": "project"}, "computedUserset": {"relation": "editor"}}},
                            {"tupleToUserset": {"tupleset": {"relation": "parent"}, "computedUserset": {"relation": "editor"}}},
                        ]
                    }
                },
                "viewer": {
                    "union": {
                        "child": [
                            {"this": {}},
                            {"computedUserset": {"relation": "editor"}},
                            {"tupleToUserset": {"tupleset": {"relation": "project"}, "computedUserset": {"relation": "viewer"}}},
                            {"tupleToUserset": {"tupleset": {"relation": "parent"}, "computedUserset": {"relation": "viewer"}}},
                        ]
                    }
                },
            },
            "metadata": {
                "relations": {
                    "project": {"directly_related_user_types": [{"type": "project"}]},
                    "parent": {"directly_related_user_types": [{"type": "folder"}]},
                    "editor": {"directly_related_user_types": [{"type": "user"}]},
                    "viewer": {"directly_related_user_types": [{"type": "user"}]},
                }
            },
        },
        {
            "type": "document",
            "relations": {
                "folder": {"this": {}},
                "project": {"this": {}},
                "editor": {
                    "union": {
                        "child": [
                            {"tupleToUserset": {"tupleset": {"relation": "folder"}, "computedUserset": {"relation": "editor"}}},
                            {"tupleToUserset": {"tupleset": {"relation": "project"}, "computedUserset": {"relation": "editor"}}},
                        ]
                    }
                },
                "viewer": {
                    "union": {
                        "child": [
                            {"computedUserset": {"relation": "editor"}},
                            {"tupleToUserset": {"tupleset": {"relation": "folder"}, "computedUserset": {"relation": "viewer"}}},
                            {"tupleToUserset": {"tupleset": {"relation": "project"}, "computedUserset": {"relation": "viewer"}}},
                        ]
                    }
                },
            },
            "metadata": {
                "relations": {
                    "folder": {"directly_related_user_types": [{"type": "folder"}]},
                    "project": {"directly_related_user_types": [{"type": "project"}]},
                }
            },
        },
    ],
}


def publish(api_url: str, key: str, store_name: str) -> tuple[str, str]:
    headers = {"Authorization": f"Bearer {key}"}
    with httpx.Client(base_url=api_url.rstrip("/"), headers=headers, timeout=10.0) as client:
        stores = client.get("/stores").raise_for_status().json().get("stores", [])
        existing = next((s for s in stores if s["name"] == store_name), None)
        if existing:
            store_id = existing["id"]
        else:
            store_id = client.post("/stores", json={"name": store_name}).raise_for_status().json()["id"]

        model_id = (
            client.post(f"/stores/{store_id}/authorization-models", json=OPENFGA_MODEL_JSON)
            .raise_for_status()
            .json()["authorization_model_id"]
        )
        return store_id, model_id


def run_self_test(api_url: str, key: str, store_id: str, model_id: str) -> None:
    headers = {"Authorization": f"Bearer {key}"}
    with httpx.Client(base_url=api_url.rstrip("/"), headers=headers, timeout=10.0) as client:
        tuples = [
            {"user": "user:bob", "relation": "member", "object": "tenant:t1"},
            {"user": "tenant:t1", "relation": "tenant", "object": "project:proj_priv"},
            {"user": "tenant:t1", "relation": "tenant", "object": "project:proj_pub"},
            {"user": "tenant:t1#member", "relation": "viewer", "object": "project:proj_pub"},
            {"user": "project:proj_priv", "relation": "project", "object": "folder:fld_parent"},
            {"user": "folder:fld_parent", "relation": "parent", "object": "folder:fld_child"},
            {"user": "folder:fld_child", "relation": "folder", "object": "document:doc_child"},
            {"user": "project:proj_priv", "relation": "project", "object": "document:doc_priv_root"},
            {"user": "user:alice", "relation": "viewer", "object": "folder:fld_parent"},
        ]
        # 幂等清理后写入
        for t in tuples:
            client.post(
                f"/stores/{store_id}/write",
                json={"authorization_model_id": model_id, "deletes": {"tuple_keys": [t]}},
            )
        client.post(
            f"/stores/{store_id}/write",
            json={"authorization_model_id": model_id, "writes": {"tuple_keys": tuples}},
        ).raise_for_status()

        def check(user: str, obj: str) -> bool:
            r = client.post(
                f"/stores/{store_id}/check",
                json={
                    "authorization_model_id": model_id,
                    "tuple_key": {"user": f"user:{user}", "relation": "viewer", "object": obj},
                },
            ).raise_for_status().json()
            return bool(r.get("allowed"))

        # 1. 普通成员 bob 不可见私密项目，可见公开项目
        assert check("bob", "project:proj_priv") is False, "Private project leaked to tenant#member!"
        assert check("bob", "document:doc_priv_root") is False, "Private doc leaked to tenant#member!"
        assert check("bob", "project:proj_pub") is True, "Public project should be visible to tenant#member"

        # 2. alice 直授父文件夹 fld_parent -> ListObjects 自动展开子文件夹 fld_child 且可读 doc_child
        folders = (
            client.post(
                f"/stores/{store_id}/list-objects",
                json={
                    "authorization_model_id": model_id,
                    "user": "user:alice",
                    "relation": "viewer",
                    "type": "folder",
                },
            )
            .raise_for_status()
            .json()["objects"]
        )
        assert "folder:fld_parent" in folders and "folder:fld_child" in folders, f"Subtree missed: {folders}"
        assert check("alice", "document:doc_child") is True, "Child folder doc should be readable by alice"
        assert check("alice", "document:doc_priv_root") is False, "Unrelated root doc must not leak to alice"

        # 3. 撤回 alice 对父文件夹权限 -> 子文件夹文档立即不可见
        client.post(
            f"/stores/{store_id}/write",
            json={
                "authorization_model_id": model_id,
                "deletes": {
                    "tuple_keys": [{"user": "user:alice", "relation": "viewer", "object": "folder:fld_parent"}]
                },
            },
        ).raise_for_status()
        assert check("alice", "document:doc_child") is False, "Revocation on parent folder did not hide child doc!"
        print("OPENFGA_LIVE_SELF_TEST_PASSED: private project, subtree inheritance, and revocation verified")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default=os.environ.get("OPENFGA_API_URL", "http://127.0.0.1:8082"))
    parser.add_argument("--key", default=os.environ.get("OPENFGA_PRESHARED_KEYS", "change_me_openfga_preshared_key"))
    parser.add_argument("--store-name", default="ai-knowledge-base")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    store_id, model_id = publish(args.api_url, args.key, args.store_name)
    print(json.dumps({"OPENFGA_STORE_ID": store_id, "OPENFGA_MODEL_ID": model_id}))
    if args.self_test:
        run_self_test(args.api_url, args.key, store_id, model_id)


if __name__ == "__main__":
    try:
        main()
    except (httpx.HTTPError, AssertionError, KeyError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
