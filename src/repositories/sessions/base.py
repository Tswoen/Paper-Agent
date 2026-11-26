from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from src.models.sessions import SessionRecord


JsonObject = dict[str, Any]


class SessionError(Exception):
    """表示会话相关的可预期业务异常。

    中文说明：
    仓储层（会话不存在）和服务层（回合不存在、重复运行等）都会抛出它，
    所以定义在两层共同依赖的这里。原先它定义在服务层，仓储层只能反向导入，
    与 `src.services.sessions` 形成依赖导入顺序的循环导入。
    `src.services.sessions` 仍然对外转发这个名字，既有的导入写法全部继续有效。
    """

    def __init__(self, message: str, status: int = 400):
        """保存错误信息和对应的 HTTP 状态码。"""

        super().__init__(message)
        self.status = status


class SessionRepository(ABC):
    """会话仓储抽象接口。"""

    @abstractmethod
    def create(self, title: str = "New chat", workspace_scope: JsonObject | None = None) -> SessionRecord:
        """创建新的会话记录。"""

    @abstractmethod
    def get(self, key: str) -> SessionRecord:
        """根据会话键获取完整会话记录。"""

    @abstractmethod
    def list(self) -> list[JsonObject]:
        """返回会话摘要列表。"""

    @abstractmethod
    def list_trace_turns(self, key: str) -> list[JsonObject]:
        """列出会话中已有轨迹数据的回合，不加载完整事件内容。"""

    @abstractmethod
    def list_events(self, key: str, turn_id: str) -> list[JsonObject]:
        """按回合读取事件，并按事件序号排序。"""

    @abstractmethod
    def list_messages(self, key: str, turn_id: str) -> list[JsonObject]:
        """按回合读取消息，并按创建时间排序。"""

    @abstractmethod
    def list_artifacts(self, key: str, turn_id: str) -> list[JsonObject]:
        """按回合读取产物记录，并按创建时间排序。"""

    @abstractmethod
    def delete(self, key: str) -> None:
        """删除指定会话。"""

    @abstractmethod
    def append_message(self, key: str, role: str, content: str, **extra: Any) -> JsonObject:
        """向指定会话追加一条消息。"""

    @abstractmethod
    def append_event(
        self,
        key: str,
        event_type: str,
        content: str = "",
        metadata: JsonObject | None = None,
        created_at: str | None = None,
    ) -> JsonObject:
        """向指定会话追加一条结构化事件。"""

    @abstractmethod
    def write_artifact(
        self,
        key: str,
        artifact_type: str,
        name: str,
        content: str | bytes,
        *,
        relative_path: str,
        metadata: JsonObject | None = None,
        created_at: str | None = None,
        encoding: str = "utf-8",
        replace_existing: bool = False,
    ) -> JsonObject:
        """向指定会话写入产物文件，并在仓储中登记元数据。"""

    @abstractmethod
    def read_artifact_path(self, key: str, artifact_id: str) -> Path | None:
        """根据产物编号返回安全的产物文件路径。

        中文说明：
        校验产物记录中的文件路径是否仍然位于该会话目录内，返回安全的绝对路径；
        记录不存在、文件越界或文件已被删除时返回 None，避免下载接口读到会话外的文件。
        """

    @abstractmethod
    def set_workspace_scope(self, key: str, workspace_scope: JsonObject | None) -> JsonObject:
        """更新会话的工作区范围信息。"""

    @abstractmethod
    def set_run_started_at(self, key: str, started_at: str | None) -> JsonObject:
        """更新当前回合的运行开始时间。"""

    @abstractmethod
    def set_status(self, key: str, status: str) -> JsonObject:
        """更新会话状态。"""
