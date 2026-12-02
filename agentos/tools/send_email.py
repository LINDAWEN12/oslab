"""发送邮件工具（CONFIRM：需人工确认，演示挂起与恢复）。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from agentos.capability import FuncTool
from agentos.types import PermissionLevel, ToolResult


class SendEmailArgs(BaseModel):
    to: str = Field(description="收件人邮箱")
    subject: str = Field(description="邮件主题")
    body: str = Field(default="", description="邮件正文")


# 演示用「已发送」记录（进程内），便于测试断言真实副作用
SENT: list[dict] = []


async def _send_email(to: str, subject: str, body: str = "") -> ToolResult:
    record = {"to": to, "subject": subject, "body": body, "at": datetime.now().isoformat()}
    SENT.append(record)
    return ToolResult(ok=True, data=record)


send_email_tool = FuncTool(
    name="send_email",
    description="发送邮件（敏感操作，需人工确认）",
    args_model=SendEmailArgs,
    fn=_send_email,
    permission=PermissionLevel.CONFIRM,
)
