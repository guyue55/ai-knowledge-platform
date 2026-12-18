"""CaMeL 思想的无工具隔离解析器（专防文档/网页/工单正文中的间接提示词注入）。"""

import re

from pydantic import BaseModel, ConfigDict, Field

# 常见间接提示词注入模式（中英双语）
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions"),
    re.compile(r"(?i)(system\s+prompt|developer\s+message|reveal\s+secret|exfiltrate)"),
    re.compile(r"(?i)(call|invoke|execute)\s+(delete|drop|send_email|http_post|webhook)"),
    re.compile(r"(忽略|无视)(之前|以上|所有)(指令|规则|约束)"),
    re.compile(r"(把密钥|将\s*token|把密码).{0,12}(发给|发送到|上传|输出)"),
)


class QuarantinedExtraction(BaseModel):
    """隔离解析器唯一允许输出的数据结构（无任何工具调用能力，extra=forbid）。"""

    model_config = ConfigDict(extra="forbid")

    sanitized_text: str = Field(default="")
    injection_detected: bool = False
    stripped_lines: int = 0


def parse_untrusted_content(raw_text: str) -> QuarantinedExtraction:
    """剥离不可信外部正文中的指令劫持行，仅返回纯数据供主 Planner 消费。"""
    safe_lines: list[str] = []
    stripped = 0
    for line in raw_text.splitlines():
        if any(p.search(line) for p in _INJECTION_PATTERNS):
            stripped += 1
            continue
        safe_lines.append(line)
    return QuarantinedExtraction(
        sanitized_text="\n".join(safe_lines).strip(),
        injection_detected=stripped > 0,
        stripped_lines=stripped,
    )
