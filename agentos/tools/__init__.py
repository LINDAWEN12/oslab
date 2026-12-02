"""内置工具集合（契约 §3：Tool 协议 + Pydantic 参数模型）。"""

from __future__ import annotations

from agentos.tools.search import SearchMockArgs, SearchMockTool, SearchArxivArgs, SearchArxivTool
from agentos.tools.read_file import ReadFileArgs, read_file_tool
from agentos.tools.write_file import WriteFileArgs, write_file_tool
from agentos.tools.send_email import SendEmailArgs, send_email_tool
from agentos.tools.delete_data import DeleteDataArgs, delete_data_tool
from agentos.tools.papers import (
    FetchPapersArgs,
    fetch_papers_tool,
    GetPoolArgs,
    get_pool_tool,
    SaveDraftArgs,
    save_draft_tool,
    WriteBriefArgs,
    write_brief_tool,
)

__all__ = [
    "SearchMockArgs",
    "SearchMockTool",
    "SearchArxivArgs",
    "SearchArxivTool",
    "ReadFileArgs",
    "read_file_tool",
    "WriteFileArgs",
    "write_file_tool",
    "SendEmailArgs",
    "send_email_tool",
    "DeleteDataArgs",
    "delete_data_tool",
    "FetchPapersArgs",
    "fetch_papers_tool",
    "GetPoolArgs",
    "get_pool_tool",
    "SaveDraftArgs",
    "save_draft_tool",
    "WriteBriefArgs",
    "write_brief_tool",
]
