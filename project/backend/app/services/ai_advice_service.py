import threading
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..config import get_settings
from ..database import fetch_all, fetch_one
from ..utils import AppError, utc_now


ENGINE_VERSION = "campusflow-decision-v1.0"
SLOTS = threading.BoundedSemaphore(6)
AI_ROLES = ("ADM", "DISP", "AI", "ACC", "OPS")
SCOPED_ROLES = {
    "region": {"DISP", "AI"},
    "dispatch": {"DISP", "ACC"},
    "plan": {"DISP"},
    "workorder": {"DISP", "ACC", "OPS"},
    "observation": {"DISP", "AI", "ACC"},
    "simulation": {"ADM", "DISP", "AI"},
}


class AdviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["dashboard", "site", "region", "dispatch", "plan", "workorder", "forecast", "observation", "reports", "operations", "simulation"]
    item_id: str | None = Field(default=None, min_length=1, max_length=160)
    target_id: str | None = Field(default=None, min_length=1, max_length=160)
    quantity: int | None = Field(default=None, ge=1, le=1000)
    question: str | None = Field(default=None, min_length=1, max_length=300)
    source: Literal["REAL", "SIMULATED", "REPLAY"] | None = None

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("问题不能为空白")
        return value.strip() if value is not None else None


def status() -> dict[str, Any]:
    return {"configured": True, "model": ENGINE_VERSION}


def _validate_scope(request: AdviceRequest, actor: dict[str, Any]) -> None:
    if request.scope in SCOPED_ROLES and actor["role"] not in SCOPED_ROLES[request.scope]:
        raise AppError(403, "AI_SCOPE_FORBIDDEN", "当前角色无权分析此类记录")
    if request.scope not in {"dashboard", "reports", "operations", "simulation"} and not request.item_id:
        raise AppError(422, "AI_CONTEXT_REQUIRED", "请先选定要分析的记录")


def _site_risk_summary(site: dict[str, Any]) -> tuple[str, int]:
    qty = int(site["current_quantity"])
    cap = max(1, int(site["capacity"]))
    safety = int(site["safety_stock"])
    low_warn = int(site["low_threshold"])
    high_warn = int(site["high_threshold"])
    target = int(site["target_quantity"])
    if qty <= safety:
        return "严重缺车", target - qty
    if qty <= low_warn:
        return "低库存预警", target - qty
    if qty >= cap or qty >= high_warn:
        return "高库存积压", qty - target
    return "库存平稳", qty - target


def _analyze_dashboard(question: str | None) -> str:
    sites = fetch_all("SELECT * FROM sites ORDER BY id")
    routes = fetch_all("SELECT * FROM routes WHERE is_open=1 ORDER BY travel_minutes ASC")
    low_sites = [s for s in sites if int(s["current_quantity"]) <= int(s["low_threshold"])]
    high_sites = [s for s in sites if int(s["current_quantity"]) >= int(s["high_threshold"])]
    total_qty = sum(int(s["current_quantity"]) for s in sites)
    total_cap = max(1, sum(int(s["capacity"]) for s in sites))
    usage_pct = round(total_qty / total_cap * 100, 1)

    focus_prefix = f"针对“{question[:28]}”的规则研判：" if question else ""
    if low_sites and high_sites:
        low_top = sorted(low_sites, key=lambda s: int(s["current_quantity"]) - int(s["safety_stock"]))[0]
        high_top = sorted(high_sites, key=lambda s: int(s["current_quantity"]) - int(s["high_threshold"]), reverse=True)[0]
        gap = max(3, min(20, int(low_top["target_quantity"]) - int(low_top["current_quantity"])))
        judgment = f"判断：{focus_prefix}全校在册运力 {total_qty}/{total_cap} 辆（使用率 {usage_pct}%），存在 {len(low_sites)} 个缺车预警站与 {len(high_sites)} 个积压预警站，其中 {low_top['name']}（{low_top['current_quantity']} 辆）与 {high_top['name']}（{high_top['current_quantity']} 辆）供需不均衡最显著。"
        advice = f"建议：优先依托当前 {len(routes)} 条开放路线，从高库存站 {high_top['name']} 向缺车站 {low_top['name']} 发起约 {gap} 辆的分批人工调拨，并同步关注未来 15 分钟潮汐预测变化。"
    elif low_sites:
        low_top = low_sites[0]
        gap = max(3, int(low_top["target_quantity"]) - int(low_top["current_quantity"]))
        judgment = f"判断：{focus_prefix}全校总体容量使用率 {usage_pct}%，{low_top['name']} 当前库存 {low_top['current_quantity']} 辆已低于预警下限（{low_top['low_threshold']} 辆），存在潮汐早高峰短缺风险。"
        advice = f"建议：筛选距离最近的平稳站点向 {low_top['name']} 补给约 {gap} 辆单车，由调度员复核后下发执行工单。"
    elif high_sites:
        high_top = high_sites[0]
        surplus = max(3, int(high_top["current_quantity"]) - int(high_top["target_quantity"]))
        judgment = f"判断：{focus_prefix}全校总体容量使用率 {usage_pct}%，{high_top['name']} 当前库存 {high_top['current_quantity']} 辆已超预警上限（{high_top['high_threshold']} 辆），存在通道淤积风险。"
        advice = f"建议：将 {high_top['name']} 超出目标库存的约 {surplus} 辆单车分流疏导至邻近缓冲站点，避免出入口拥堵。"
    else:
        judgment = f"判断：{focus_prefix}全校 {len(sites)} 个站点总库存 {total_qty} 辆（容量占比 {usage_pct}%），各站点均处于安全阈值与预警上限之间的平稳区间。"
        advice = "建议：维持常态巡检节奏，结合下一时段课程表与 5/15/30 分钟潮汐预测提前做好重点教学楼备车预案。"
    verify = "需核对：各站点实时运营台账、调拨路线通行状态、运维人员在岗运力上限及待验收工单在途数量。"
    return f"{judgment}\n{advice}\n{verify}"


def _analyze_site(site_id: str, question: str | None) -> str:
    site = fetch_one("SELECT * FROM sites WHERE id=?", (site_id,))
    if site is None:
        return (
            f"判断：未查询到编号为 {site_id} 的站点实时台账记录。\n"
            "建议：刷新站点列表确认站点编码后重新执行单站规则评估。\n"
            "需核对：站点基础参数配置、数据库运行环境标识及最新盘点记录。"
        )
    status_label, delta = _site_risk_summary(site)
    inbound = fetch_all(
        "SELECT r.*, s.name AS peer_name, s.current_quantity AS peer_qty, s.safety_stock AS peer_safety "
        "FROM routes r JOIN sites s ON s.id = r.source_site_id "
        "WHERE r.target_site_id=? AND r.is_open=1 ORDER BY r.travel_minutes ASC",
        (site_id,),
    )
    outbound = fetch_all(
        "SELECT r.*, s.name AS peer_name, s.current_quantity AS peer_qty, s.capacity AS peer_cap "
        "FROM routes r JOIN sites s ON s.id = r.target_site_id "
        "WHERE r.source_site_id=? AND r.is_open=1 ORDER BY r.travel_minutes ASC",
        (site_id,),
    )
    focus_prefix = f"围绕“{question[:24]}”分析：" if question else ""
    judgment = (
        f"判断：{focus_prefix}{site['name']}（{site['id']}）当前台账库存 {site['current_quantity']} 辆"
        f"（安全下限 {site['safety_stock']} 辆 / 目标 {site['target_quantity']} 辆 / 容量 {site['capacity']} 辆），"
        f"处于【{status_label}】状态。"
    )
    if status_label in {"严重缺车", "低库存预警"}:
        need = max(3, delta)
        if inbound:
            best = inbound[0]
            avail = max(0, int(best["peer_qty"]) - int(best["peer_safety"]))
            rec_qty = min(need, max(3, avail), int(best["vehicle_capacity"]))
            advice = f"建议：优先经开放路线由 {best['peer_name']}（余量 {best['peer_qty']} 辆，行程 {best['travel_minutes']} 分钟）调入约 {rec_qty} 辆，恢复至安全库存以上。"
        else:
            advice = f"建议：当前无直达开放调入路线，建议人工开启临时跨区补车工单补充约 {need} 辆。"
    elif status_label == "高库存积压":
        excess = max(3, delta)
        if outbound:
            best = outbound[0]
            room = max(0, int(best["peer_cap"]) - int(best["peer_qty"]))
            rec_qty = min(excess, max(3, room), int(best["vehicle_capacity"]))
            advice = f"建议：经开放路线向 {best['peer_name']}（剩余容量 {room} 辆，行程 {best['travel_minutes']} 分钟）疏导调出约 {rec_qty} 辆，缓解停放压力。"
        else:
            advice = f"建议：安排现场运维人员进行原地规整停放，并评估开启相邻分流路线疏导约 {excess} 辆。"
    else:
        advice = f"建议：{site['name']} 当前供需平衡，无需立即派发调拨工单，建议结合 15 分钟潮汐预测持续跟踪。"
    verify = "需核对：站点现场实际可用车辆数、在途未完结工单扣减量、开放路线单次载具上限与当班运维人力。"
    return f"{judgment}\n{advice}\n{verify}"


def _analyze_scoped(request: AdviceRequest) -> str:
    env = get_settings().environment_kind
    if request.scope == "dashboard":
        return _analyze_dashboard(request.question)
    if request.scope == "site" and request.item_id:
        return _analyze_site(request.item_id, request.question)
    if request.scope == "plan":
        src = fetch_one("SELECT * FROM sites WHERE id=?", (request.item_id,)) if request.item_id else None
        dst = fetch_one("SELECT * FROM sites WHERE id=?", (request.target_id,)) if request.target_id else None
        qty = request.quantity or 0
        if src and dst and qty > 0:
            after_src = int(src["current_quantity"]) - qty
            after_dst = int(dst["current_quantity"]) + qty
            safe_ok = after_src >= int(src["safety_stock"])
            cap_ok = after_dst <= int(dst["capacity"])
            state_note = "满足安全库存与容量边界约束" if (safe_ok and cap_ok) else "触及调出站安全库存或调入站容量上限预警"
            return (
                f"判断：拟从 {src['name']} 调出 {qty} 辆至 {dst['name']}，推演后库存分别为 {after_src} 辆与 {after_dst} 辆，{state_note}。\n"
                f"建议：{'确认开放路线及承运人负荷后可正式提交人工调拨工单' if (safe_ok and cap_ok) else '建议下调单次调拨数量或改选容量更充裕的邻近站点后再提交工单'}。\n"
                "需核对：调出站安全库存红线、调入站剩余物理桩位、路线开启状态及单次运力上限。"
            )
        return (
            "判断：当前人工调拨草案仅用于预演测算，尚未产生实际台账变更。\n"
            "建议：完整选定调出站、调入站与调拨数量，校验两站调后库存均在安全范围内再生成工单。\n"
            "需核对：调出站安全库存、调入站最大容量、开放路线耗时及现场运维人员负荷。"
        )
    if request.scope == "workorder" and request.item_id:
        wo = fetch_one("SELECT * FROM workorders WHERE id=? AND environment_kind=?", (request.item_id, env))
        if wo:
            return (
                f"判断：工单 {wo['id']} 当前处于【{wo['status']}】状态，计划调拨量为 {wo['suggested_quantity']} 辆。\n"
                "建议：严格按照八状态闭环流程推进执行或独立验收，验收通过前不得提前冲减运营台账。\n"
                "需核对：被指派运维员接单状态、实际执行数量、现场照片凭证完整性及验收幂等键。"
            )
    if request.scope == "dispatch" and request.item_id:
        sug = fetch_one("SELECT * FROM suggestions WHERE id=? AND environment_kind=?", (request.item_id, env))
        if sug:
            return (
                f"判断：调度建议 {sug['id']}（{sug['source_site_id']} → {sug['target_site_id']}，建议量 {sug['quantity']} 辆）当前状态为 {sug['status']}。\n"
                "建议：核实调出站实时富余量与路线通行条件后，由调度员审批转化为正式工单并指派执行人。\n"
                "需核对：建议有效期截止时间、同源冷却窗口、调出站安全库存与调入站剩余容量。"
            )
    if request.scope == "forecast" and request.item_id:
        rows = fetch_all(
            "SELECT horizon_minutes, projected_quantity FROM forecasts WHERE site_id=? AND environment_kind=? ORDER BY generated_at DESC LIMIT 3",
            (request.item_id, env),
        )
        if rows:
            summary = "、".join(f"{r['horizon_minutes']}分钟预计{r['projected_quantity']}辆" for r in sorted(rows, key=lambda x: int(x["horizon_minutes"])))
            return (
                f"判断：站点 {request.item_id} 最新多窗口潮汐推算结果为：{summary}（推算值不直接等同实时台账）。\n"
                "建议：对比站点预警上下限，对未来 15～30 分钟即将越限的窗口提前筹备预调拨方案。\n"
                "需核对：近期库存样本窗口完整性、预测基线版本、历史真值评估误差（MAE）与实时台账差异。"
            )
    if request.scope == "observation" and request.item_id:
        obs = fetch_one("SELECT * FROM observations WHERE id=? AND environment_kind=?", (request.item_id, env))
        if obs:
            conf_text = f"{round(float(obs['confidence']) * 100, 1)}%" if obs["confidence"] is not None else "未测量"
            return (
                f"判断：观测记录 {obs['id']}（方式：{obs['processing_method']}，原始计数：{obs['count']} 辆，置信度：{conf_text}）仅作为视觉侧辅助参考。\n"
                "建议：若存在遮挡或边界误差，先执行计数校准留存审计轨迹，再结合运营台账决定是否盘点校准。\n"
                "需核对：图像采集时间戳、画面遮挡状态、校准原因说明以及与当前运营台账的偏差幅度。"
            )
    if request.scope == "region":
        return (
            "判断：区域画面检测结果仅反映局部可视范围内的车辆分布密度，不能直接覆盖站点正式运营台账。\n"
            "建议：将区域视觉计数与绑定站点的实时台账、安全库存比对，确认持续越限后再发起人工调拨。\n"
            "需核对：区域与站点映射关系、低置信度检测框比例、现场死角遮挡情况及开放调拨路线。"
        )
    if request.scope == "reports":
        return (
            "判断：统计报表按授权真实（REAL）、仿真（SIMULATED）与回放（REPLAY）严格分源归集，禁止跨源混算。\n"
            "建议：优先核查真实口径下的高风险告警频次与工单完结率，针对数据缺口及时补充盘点与真值登记。\n"
            "需核对：数据来源标签口径、统计时间窗口、未完结工单积压量及预测评估样本覆盖率。"
        )
    if request.scope == "operations":
        return (
            "判断：运行监控面板实时反映活跃连接、数据库健康度与审计事件统计，不直接作为车辆调拨指令依据。\n"
            "建议：优先排查权限失败审计记录与超时异常指标，确保会话鉴权、实时推送通道及存储状态稳定。\n"
            "需核对：WebSocket 实时连接数、安全审计失败日志、附件清理任务周期及环境配置参数。"
        )
    return (
        "判断：仿真推演与历史场景回放运行在受控隔离标记下，其输出结论不代表真实校园运营成效。\n"
        "建议：在完成课前潮汐或暴雨疏散等回放验证后，及时执行回放数据清理以恢复基准环境净度。\n"
        "需核对：场景事件序列参数、调度连续触发阈值 K、回放断言通过状态及清理校验摘要。"
    )


def generate_advice(request: AdviceRequest, actor: dict[str, Any]) -> dict[str, str]:
    _validate_scope(request, actor)
    if not SLOTS.acquire(blocking=False):
        raise AppError(503, "AI_BUSY", "智能决策引擎繁忙，请稍后再试")
    try:
        snapshot_at = utc_now()
        text = _analyze_scoped(request)
        return {"text": text, "model": ENGINE_VERSION, "snapshot_at": snapshot_at}
    finally:
        SLOTS.release()
