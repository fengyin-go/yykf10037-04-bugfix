"""领域动作中断：业务状态已经落地，但对外回执未能送达时使用。

路由层会把它转换成非 2xx 响应，消息里明确提示用原记录重试，
避免页面把「状态已变更」和「操作失败」混成一句话。
"""
from __future__ import annotations


class ActionInterrupted(Exception):
    """动作已执行但回执中断；调用方应按原记录重试或找回凭据。"""

    def __init__(self, message: str, status_code: int = 504) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
