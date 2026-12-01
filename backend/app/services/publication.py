"""预警发布凭据领域逻辑：一次预警确认只生成一份有效凭据，场所按本场所范围消费。

几个不变量：
- 一份预警最多一份有效发布凭据；重复提交只累加接收次数，不新建凭据。
- 预警的发布范围决定哪些避难场所获得本次准备授权；同灾害下无关区域的场所不动。
- 场所启用必须消费本场所对应的有效凭据；已启用的场所不会因重复提交生成第二份启用记录。
- 解除预警只收回尚未启用的准备授权；已启用的场所和原启用记录保留，按正常流程离场收尾。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from app.store import store

# 发布范围里的泛化后缀，去掉后再按行政区名核对覆盖关系。
_SCOPE_NOISE = (
    "及周边县域", "及周边区域", "及下游区域", "及下游", "及周边",
    "全域", "全境", "辖区", "区域", "地区", "一带", "沿线", "周边",
)
_SPLIT_RE = re.compile(r"[、,，;；/|/\s]+")
_AREA_RE = re.compile(r"[一-龥]{1,12}?(?:省|自治区|市|自治州|州|盟|旗|区|县)")
_GLOBAL_SCOPES = {"全国", "全省", "全市", "全部区域", "所有区域"}


class ReceiptLost(Exception):
    """对外回执在业务受理后丢失，用于模拟复核和恢复路径。"""


# 测试/演练可以调用 simulate_receipt_loss() 模拟“受理后丢失回包”。
_lost_receipts = 0


def simulate_receipt_loss(times: int = 1) -> None:
    global _lost_receipts
    _lost_receipts = times


def deliver_receipt() -> None:
    """确认接收的对外回执发送点；模拟丢失时抛出 ReceiptLost。"""
    global _lost_receipts
    if _lost_receipts > 0:
        _lost_receipts -= 1
        raise ReceiptLost("回执未能送达")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def now_stamp() -> str:
    """业务时间戳，统一成可读的本地时间字符串。"""
    return _now()


def _scope_parts(scope: str) -> list[str]:
    parts: list[str] = []
    for raw in _SPLIT_RE.split(str(scope or "")):
        part = raw.strip()
        for noise in _SCOPE_NOISE:
            part = part.replace(noise, "")
        part = part.strip()
        if part:
            parts.append(part)
    return parts


def warning_scope(warning: dict[str, Any]) -> list[str]:
    """返回预警发布范围中的规范化区域列表。"""
    return _scope_parts(str(warning.get("发布范围", "")))


def _area_tokens(area: str) -> list[str]:
    return _AREA_RE.findall(str(area or ""))


def area_covered(area: str, scope_parts: list[str]) -> bool:
    """判断场所所在区域是否落在预警发布范围内。

    发布范围写到区县时按区县核对；只写到市州时覆盖该市州下所有区县。
    """
    area_text = str(area or "").strip()
    if not area_text:
        return False
    area_tokens = _area_tokens(area_text)
    for part in scope_parts:
        if part in _GLOBAL_SCOPES:
            return True
        if not _area_tokens(part):
            if part in area_text or area_text in part:
                return True
            continue
        tokens = _area_tokens(part)
        last = tokens[-1]
        if last.endswith(("省", "自治区")):
            if area_text.startswith(last) or area_text.startswith(part) or any(
                token == last for token in area_tokens
            ):
                return True
            continue
        if last.endswith(("市", "州", "盟")):
            if last in area_tokens or area_text.startswith(last):
                return True
            # 发布范围可能省略地级市前缀，直接与区县核对。
            if any(token in area_tokens for token in tokens[:-1]):
                return True
            continue
        # 区、县、旗：必须精确落在场所所在区域里。
        if last in area_tokens or area_text == last:
            return True
    return False


def find_credential(warning_id: int) -> dict[str, Any] | None:
    """按预警查找发布凭据；有多条时优先返回仍然有效的那条。"""
    matches = [
        credential for credential in store.credentials()
        if credential.get("warning_id") == warning_id
    ]
    for credential in reversed(matches):
        if credential.get("status") == "有效":
            return credential
    return matches[-1] if matches else None


def active_credential(warning_id: int) -> dict[str, Any] | None:
    credential = find_credential(warning_id)
    if credential is not None and credential.get("status") == "有效":
        return credential
    return None


def credential_for_shelter(shelter: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """找出场所当前可用（或正在等待）的发布凭据。

    返回 (凭据, 说明)。找不到时说明里会带上该灾害下已发布预警的编号，
    让准备失败的场所知道自己在等哪一条预警。
    """
    credential_id = shelter.get("credential_id")
    if credential_id:
        for credential in store.credentials():
            if credential.get("id") == credential_id:
                return credential, ""
        return None, "原发布凭据已不存在"

    warning_id = shelter.get("warning_id")
    if warning_id:
        credential = find_credential(int(warning_id))
        if credential is not None:
            return credential, ""
        warning = store.find("warning", int(warning_id))
        if warning is not None:
            return None, f"预警{warning.get('预警编号')}尚未确认接收"
        return None, f"关联预警{warning_id}已不存在"

    # 兜底：同灾害下已生效、且覆盖本场所所在区域的发布凭据。
    disaster_id = shelter.get("disaster_event_id")
    area = str(shelter.get("所在区域", ""))
    candidates: list[dict[str, Any]] = []
    for credential in store.credentials():
        if credential.get("status") != "有效":
            continue
        if disaster_id is not None and credential.get("disaster_event_id") != disaster_id:
            continue
        if area_covered(area, credential.get("覆盖区域", [])):
            candidates.append(credential)
    if candidates:
        return candidates[-1], ""

    published = [
        warning for warning in store.rows("warning")
        if warning.get("disaster_event_id") == disaster_id and warning.get("status") == "已发布"
    ]
    if published:
        numbers = "、".join(str(item.get("预警编号")) for item in published)
        return None, f"本灾害已发布预警（{numbers}）的发布范围均未覆盖{area or '本场所'}"
    return None, "本灾害暂无已确认接收的预警"


def _prepare_shelter(
    shelter: dict[str, Any], warning: dict[str, Any], credential: dict[str, Any]
) -> str | None:
    """为单个场所落准备授权。返回 None 表示准备完成，否则返回未完成原因。"""
    if shelter.get("status") in ("已启用", "已关闭"):
        return "场所已启用或已关闭，保持原安排"

    area = str(shelter.get("所在区域", ""))
    if not area_covered(area, credential.get("覆盖区域", [])):
        return f"场所所在区域（{area or '未填写'}）不在本次预警发布范围内"

    # 先记下等待的预警和凭据，即使准备动作还没完成，场所也能查到等的是哪一条。
    shelter["warning_id"] = warning.get("id")
    shelter["credential_id"] = credential.get("id")
    shelter["关联预警编号"] = warning.get("预警编号")
    shelter["发布凭据编号"] = credential.get("凭据编号")

    missing = [
        label for label, key in (("管理单位", "管理单位"), ("所在区域", "所在区域"))
        if not str(shelter.get(key) or "").strip()
    ]
    if missing:
        reason = f"缺少{'、'.join(missing)}，无法核对准备范围"
        shelter["准备状态"] = "准备未完成"
        shelter["准备结果"] = f"等待预警{warning.get('预警编号')}：{reason}"
        shelter["pending"] = True
        shelter["abnormal"] = True
        return reason

    shelter["status"] = "待准备"
    shelter["pending"] = True
    shelter["abnormal"] = False
    shelter["准备状态"] = "待准备"
    shelter["准备结果"] = (
        f"已收到预警{warning.get('预警编号')}的准备通知，"
        f"凭据{credential.get('凭据编号')}有效，等待场所确认准备"
    )
    return None


def prepare_warning_shelters(warning: dict[str, Any], credential: dict[str, Any]) -> dict[str, Any]:
    """把预警范围内、同灾害下的避难场所推进为待准备；可重复执行。"""
    prepared: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    for shelter in store.rows("shelter"):
        if shelter.get("disaster_event_id") != warning.get("disaster_event_id"):
            continue
        if shelter.get("status") in ("已启用", "已关闭"):
            continue
        area = str(shelter.get("所在区域", ""))
        if not area_covered(area, credential.get("覆盖区域", [])):
            # 同灾害但无关区域：保持原有安排。
            continue
        reason = _prepare_shelter(shelter, warning, credential)
        record = {
            "shelter_id": shelter.get("id"),
            "场所名称": shelter.get("场所名称"),
            "所在区域": area,
        }
        if reason is None:
            prepared.append(record)
        else:
            record["原因"] = reason
            pending.append(record)

    credential["已准备场所"] = prepared
    credential["未完成场所"] = pending
    return {"prepared": prepared, "pending": pending}


def ensure_publication(warning: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """取回或生成该预警的发布凭据；并发重复提交只会生成一份。"""
    with store.lock:
        existing = find_credential(int(warning["id"]))
        if existing is not None and existing.get("status") == "有效":
            existing["接收次数"] = int(existing.get("接收次数", 1)) + 1
            existing["最近接收时间"] = _now()
            # 扩大范围后重新确认时，按最新发布范围更新覆盖区域，再补做场所准备。
            existing["发布范围"] = warning.get("发布范围")
            existing["覆盖区域"] = warning_scope(warning)
            existing["预警类型"] = warning.get("预警类型")
            return existing, False
        if existing is not None and existing.get("status") == "已解除":
            # 已解除预警重新确认时重新签发，但保留旧凭据的追溯编号。
            existing["复核记录"] = existing.get("复核记录", [])
            existing["复核记录"].append({"时间": _now(), "动作": "重新确认接收"})
        credential_id = store.next_credential_id()
        credential = {
            "id": credential_id,
            "凭据编号": f"PUB-WARN-{warning['id']}-{credential_id:02d}",
            "warning_id": warning.get("id"),
            "disaster_event_id": warning.get("disaster_event_id"),
            "预警编号": warning.get("预警编号"),
            "预警类型": warning.get("预警类型"),
            "发布范围": warning.get("发布范围"),
            "覆盖区域": warning_scope(warning),
            "status": "有效",
            "生成时间": _now(),
            "最近接收时间": _now(),
            "接收次数": 1,
            "已准备场所": [],
            "未完成场所": [],
            "已启用场所": [],
            "消费记录": [],
        }
        store.credentials().append(credential)
        return credential, True


def revoke_warning_publication(warning: dict[str, Any]) -> dict[str, Any]:
    """解除预警：作废凭据、收回尚未启用场所的准备授权，已启用记录原样保留。"""
    revoked_shelters: list[dict[str, Any]] = []
    kept_shelters: list[dict[str, Any]] = []
    credential = find_credential(int(warning["id"]))
    if credential is not None and credential.get("status") == "有效":
        credential["status"] = "已解除"
        credential["解除时间"] = _now()

    for shelter in store.rows("shelter"):
        bound = credential is not None and shelter.get("credential_id") == credential.get("id")
        if not bound:
            continue
        if shelter.get("status") == "已启用":
            shelter["准备状态"] = "已启用"
            shelter["准备结果"] = (
                f"预警{warning.get('预警编号')}已解除，场所已启用并接纳人员，按原启用记录办离场与收尾"
            )
            kept_shelters.append({
                "shelter_id": shelter.get("id"),
                "场所名称": shelter.get("场所名称"),
                "启用记录编号": shelter.get("启用记录编号"),
            })
            continue
        if shelter.get("status") == "待准备" or shelter.get("status") == "草稿":
            shelter["status"] = "草稿"
            shelter["pending"] = True
            shelter["abnormal"] = False
            shelter["准备状态"] = "准备授权已收回"
            shelter["准备结果"] = f"预警{warning.get('预警编号')}已解除，本次准备授权收回，未启用"
            # 保留凭据引用以便场所页说明等的是哪条预警；凭据本身已失效，不能再办理启用。
            shelter["待确认预警编号"] = warning.get("预警编号")
            revoked_shelters.append({
                "shelter_id": shelter.get("id"),
                "场所名称": shelter.get("场所名称"),
            })

    if credential is not None:
        credential["收回场所"] = revoked_shelters
        credential["保留启用场所"] = kept_shelters
    return {"revoked_shelters": revoked_shelters, "kept_shelters": kept_shelters}


def activation_for(credential_id: int, shelter_id: int) -> dict[str, Any] | None:
    for record in store.activations():
        if record.get("credential_id") == credential_id and record.get("shelter_id") == shelter_id:
            return record
    return None


def activate_shelter(shelter: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    """按本场所的发布凭据办理启用，返回 (启用记录, 凭据, 错误说明)。"""
    with store.lock:
        credential, note = credential_for_shelter(shelter)
        if credential is None:
            waiting = shelter.get("关联预警编号") or shelter.get("warning_id") or ""
            prefix = f"预警{waiting}，" if waiting else ""
            return None, None, f"该场所暂不能办理启用：{prefix}{note}；请先确认接收对应预警"

        # 本场所已经消费过这份凭据：先把已完成的启用记录找回，
        # 即便预警随后解除也不追加第二份记录。
        existing = activation_for(int(credential["id"]), int(shelter["id"]))
        if existing is not None:
            shelter["credential_id"] = credential.get("id")
            shelter["warning_id"] = credential.get("warning_id")
            shelter["关联预警编号"] = credential.get("预警编号")
            shelter["发布凭据编号"] = credential.get("凭据编号")
            shelter["启用记录编号"] = existing.get("启用记录编号")
            shelter["准备状态"] = "已启用"
            if not shelter.get("准备结果"):
                shelter["准备结果"] = (
                    f"已按预警{credential.get('预警编号')}完成准备并启用"
                    f"（记录{existing.get('启用记录编号')}）"
                )
            return existing, credential, ""

        if credential.get("status") != "有效":
            return None, None, (
                f"发布凭据{credential.get('凭据编号')}已随预警"
                f"{credential.get('预警编号')}解除而失效，不能继续办理启用"
            )
        warning = store.find("warning", int(credential.get("warning_id", 0)))
        if warning is None or warning.get("status") != "已发布":
            state = warning.get("status") if warning else "不存在"
            return None, None, (
                f"预警{credential.get('预警编号')}当前状态为{state}，"
                "发布尚未生效，场所不能按该预警办理启用"
            )
        area = str(shelter.get("所在区域", ""))
        if not area_covered(area, credential.get("覆盖区域", [])):
            return None, None, (
                f"预警{credential.get('预警编号')}的发布范围"
                f"（{credential.get('发布范围')}）不包含场所所在区域{area or '未填写'}"
            )

        record = {
            "id": store.next_activation_id(),
            "启用记录编号": f"ACT-WARN-{credential['id']}-{shelter['id']}",
            "credential_id": credential.get("id"),
            "warning_id": credential.get("warning_id"),
            "shelter_id": shelter.get("id"),
            "场所名称": shelter.get("场所名称"),
            "所在区域": area,
            "预警编号": credential.get("预警编号"),
            "凭据编号": credential.get("凭据编号"),
            "status": "已启用",
            "启用时间": _now(),
            "办理结果": "已消费本场所发布凭据，场所可开始接待",
        }
        store.activations().append(record)
        credential.setdefault("已启用场所", []).append({
            "shelter_id": shelter.get("id"),
            "场所名称": shelter.get("场所名称"),
            "启用记录编号": record["启用记录编号"],
        })
        credential.setdefault("消费记录", []).append({
            "shelter_id": shelter.get("id"),
            "场所名称": shelter.get("场所名称"),
            "启用记录编号": record["启用记录编号"],
            "消费时间": record["启用时间"],
        })
        shelter["credential_id"] = credential.get("id")
        shelter["warning_id"] = credential.get("warning_id")
        shelter["关联预警编号"] = credential.get("预警编号")
        shelter["发布凭据编号"] = credential.get("凭据编号")
        shelter["启用记录编号"] = record["启用记录编号"]
        shelter["准备状态"] = "已启用"
        shelter["准备结果"] = (
            f"已按预警{credential.get('预警编号')}完成准备并启用，"
            f"消费发布凭据{credential.get('凭据编号')}"
        )
        return record, credential, ""


def shelter_readiness() -> list[dict[str, Any]]:
    """返回每个场所的真实准备结果，供场所和指挥部查询。"""
    results: list[dict[str, Any]] = []
    for shelter in store.rows("shelter"):
        credential, note = credential_for_shelter(shelter)
        can_activate = False
        reason = note
        if credential is not None:
            warning = store.find("warning", int(credential.get("warning_id", 0)))
            if credential.get("status") != "有效":
                reason = f"发布凭据已失效（预警{credential.get('预警编号')}已解除）"
            elif warning is not None and warning.get("status") == "已解除":
                reason = f"预警{credential.get('预警编号')}已解除，本次准备授权已收回"
            elif warning is None or warning.get("status") != "已发布":
                reason = f"等待预警{credential.get('预警编号')}确认接收（当前{credential.get('预警状态', '未发布')}）"
            elif not area_covered(str(shelter.get("所在区域", "")), credential.get("覆盖区域", [])):
                reason = f"预警{credential.get('预警编号')}发布范围不包含本场所所在区域"
            elif shelter.get("status") == "已启用":
                can_activate = True
                reason = "已启用，原启用记录继续有效"
            elif shelter.get("status") == "待准备":
                can_activate = True
                reason = "已收到本场所预警准备通知，可办理启用"
            else:
                reason = (
                    str(shelter.get("准备结果") or "")
                    or f"场所当前状态为{shelter.get('status')}，需先收到准备通知"
                )
        waiting = (
            (credential or {}).get("预警编号")
            or shelter.get("关联预警编号")
            or ""
        )
        results.append({
            "id": shelter.get("id"),
            "场所名称": shelter.get("场所名称"),
            "所在区域": shelter.get("所在区域"),
            "当前状态": shelter.get("status"),
            "准备状态": shelter.get("准备状态", ""),
            "准备结果": shelter.get("准备结果", reason),
            "等待预警编号": waiting,
            "等待预警状态": (
                (store.find("warning", int(credential.get("warning_id", 0))) or {}).get("status")
                if credential else ""
            ),
            "发布凭据编号": (credential or {}).get("凭据编号", ""),
            "凭据状态": (credential or {}).get("status", ""),
            "启用记录编号": shelter.get("启用记录编号", ""),
            "可否办理启用": can_activate,
            "说明": reason,
        })
    return results


def publication_overview() -> list[dict[str, Any]]:
    """发布凭据总览，给预警页和场所页核对是否只有一份有效凭据。"""
    results: list[dict[str, Any]] = []
    for credential in store.credentials():
        warnings = store.find("warning", int(credential.get("warning_id", 0))) or {}
        results.append({
            "id": credential.get("id"),
            "凭据编号": credential.get("凭据编号"),
            "warning_id": credential.get("warning_id"),
            "预警编号": credential.get("预警编号"),
            "预警状态": warnings.get("status", ""),
            "状态": credential.get("status"),
            "发布范围": credential.get("发布范围"),
            "覆盖区域": credential.get("覆盖区域", []),
            "接收次数": credential.get("接收次数", 1),
            "已准备场所": credential.get("已准备场所", []),
            "未完成场所": credential.get("未完成场所", []),
            "已启用场所": credential.get("已启用场所", []),
            "消费记录": credential.get("消费记录", []),
            "收回场所": credential.get("收回场所", []),
            "保留启用场所": credential.get("保留启用场所", []),
            "生成时间": credential.get("生成时间"),
            "最近接收时间": credential.get("最近接收时间"),
        })
    return results
