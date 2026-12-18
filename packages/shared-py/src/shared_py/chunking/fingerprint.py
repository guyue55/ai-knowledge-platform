"""确定性文档哈希与切片指纹工具（按文档版本隔离，覆盖全部索引输入版本）。"""

import hashlib
import uuid

# 固定项目命名空间 UUID，确保跨进程/跨机器生成的 UUIDv5 完全一致
_CHUNK_NAMESPACE = uuid.UUID("7c8b6f30-4f1a-4c3b-9b5e-2e5a9d0e1a42")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(content: str) -> str:
    return sha256_bytes(content.encode("utf-8"))


def chunk_fingerprint(
    *,
    tenant_id: str,
    document_id: str,
    document_version: int,
    heading_path: str,
    chunk_text: str,
    chunker_version: str,
    context_version: str,
    embedding_version: str,
) -> uuid.UUID:
    """生成文档版本内唯一且确定性的切片 UUIDv5。

    同一正文在不同文档或不同版本下绝不共享同一主键，杜绝跨文件夹/跨文档物理 Chunk 复用导致的越权与误删；
    任一索引输入（正文、标题路径、切块/上下文/向量版本）变更时指纹必然改变，触发增量重算。
    """
    content_hash = sha256_text(chunk_text)
    payload = "|".join(
        [
            tenant_id.strip(),
            document_id.strip(),
            str(document_version),
            heading_path.strip(),
            content_hash,
            chunker_version.strip(),
            context_version.strip(),
            embedding_version.strip(),
        ]
    )
    return uuid.uuid5(_CHUNK_NAMESPACE, payload)
