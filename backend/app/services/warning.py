"""预警发布领域服务：字段、状态和动作来自业务配置，含跨模块联动。

数据流：预警确认接收 → 生成发布凭据 → 影响发布范围内的避难场所启用状态。

确认接收是一次「先受理、后回执」的动作：业务状态和发布凭据在受理时落库，
对外回执可能中断。中断后按原预警重试会找回同一份凭据，不再登记新预警。
"""
from __future__ import annotations

from typing import Any

from app.services import publication
from app.services.base import BaseModuleService
from app.services.errors import ActionInterrupted
from app.store import store


class WarningService(BaseModuleService):
    MODULE = "warning"
    ENTITY = "预警"
    OPERATION_TERM = "确认接收"
    LIST_FIELDS = ["预警编号", "预警类型", "发布范围", "发布时间", "接收确认", "解除条件", "预警状态", "备注说明"]
    REQUIRED_FIELDS = ["预警编号", "预警类型", "发布范围"]
    STATUS_ORDER = ["草稿", "待确认", "已发布", "已解除"]
    ACTION_RULES = {"确认接收": "已发布", "扩大范围": "待确认", "解除预警": "已解除"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.lock:
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action == "确认接收":
                return self._confirm_receipt(entry)
            if action == "解除预警":
                return self._release(entry)
            entry, message = super().run_action(entry_id, action)
        return entry, message

    def _confirm_receipt(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") == "已解除":
            return None, (
                f"预警{entry.get('预警编号')}已解除，不能按原发布继续确认接收；"
                "如需重新发布请先扩大范围或重新登记"
            )

        already_published = entry.get("status") == "已发布"
        credential, created = publication.ensure_publication(entry)

        entry["status"] = "已发布"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["预警状态"] = "已发布"
        entry["接收确认"] = f"已确认接收（凭据{credential.get('凭据编号')}）"
        entry["发布凭据编号"] = credential.get("凭据编号")
        entry["接收次数"] = credential.get("接收次数", 1)

        # 场所准备放在受理之后，每次都重放一遍，保证同灾害多场所逐个到位。
        result = publication.prepare_warning_shelters(entry, credential)
        prepared = len(result["prepared"])
        pending = len(result["pending"])

        if created:
            message = f"{self.ENTITY}已确认接收，发布凭据{credential.get('凭据编号')}已生效"
        elif already_published:
            message = (
                f"预警{entry.get('预警编号')}此前已确认接收，凭据{credential.get('凭据编号')}继续有效"
                f"（第{credential.get('接收次数', 1)}次接收）"
            )
        else:
            message = f"预警{entry.get('预警编号')}的发布凭据{credential.get('凭据编号')}已找回，继续生效"

        if prepared:
            message += f"；{prepared}个避难场所已进入待准备"
        if pending:
            names = "、".join(str(item.get("场所名称")) for item in result["pending"])
            message += f"；{names}暂未准备完成，待其条件满足后可继续办理"

        # 回执发送点：受理已经完成，网络/回执中断只影响提示，不影响已落库的结果。
        try:
            publication.deliver_receipt()
        except publication.ReceiptLost as exc:
            raise ActionInterrupted(
                "预警接收已在后台受理成功，"
                f"但{exc}；请勿重新登记预警，直接对原预警重试确认接收即可找回凭据"
                f"{credential.get('凭据编号')}"
            ) from exc
        return entry, message

    def _release(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        target = self.ACTION_RULES["解除预警"]
        revoked = publication.revoke_warning_publication(entry)
        entry["status"] = target
        entry["pending"] = False
        entry["abnormal"] = False
        entry["预警状态"] = "已解除"
        entry["解除时间"] = store_now()

        message = f"{self.ENTITY}已解除预警"
        revoked_count = len(revoked["revoked_shelters"])
        kept_count = len(revoked["kept_shelters"])
        if revoked_count:
            names = "、".join(str(item.get("场所名称")) for item in revoked["revoked_shelters"])
            message += f"；已收回{names}的本次准备授权"
        if kept_count:
            names = "、".join(str(item.get("场所名称")) for item in revoked["kept_shelters"])
            message += f"；{names}已启用并接纳人员，保留原启用记录办离场与收尾"
        if not revoked_count and not kept_count:
            message += "；没有场所绑定本次发布凭据"
        return entry, message


def store_now() -> str:
    return publication.now_stamp()
