from typing import Any

from ..config import get_settings
from ..database import connect
from ..utils import AppError, row_dict


def site_timeline(site_id: str, actor: dict[str, Any], limit: int) -> dict[str, Any]:
    environment = get_settings().environment_kind
    role = actor["role"]
    dispatch_scope = role in {"DISP", "ACC"}
    conn = connect()
    try:
        if conn.execute("SELECT 1 FROM sites WHERE id=? AND environment_kind=?", (site_id, environment)).fetchone() is None:
            raise AppError(404, "SITE_NOT_FOUND", "站点不存在")
        rows = conn.execute(
            """WITH scoped_orders AS (
                SELECT * FROM workorders WHERE environment_kind=:environment
                    AND (source_site_id=:site OR target_site_id=:site
                         OR suggestion_id IN (SELECT id FROM suggestions WHERE site_id=:site AND environment_kind=:environment))
                    AND (:dispatch_scope OR (:ops AND assigned_to=:actor_id))
            ), events AS (
                SELECT 'risk' AS kind, id, occurred_at AS event_at, source_label, status,
                    risk_type AS event_type, NULL AS quantity, NULL AS before_quantity, NULL AS after_quantity,
                    CASE WHEN :dispatch_scope THEN suggestion_id END AS suggestion_id,
                    NULL AS workorder_id, NULL AS acceptance_id
                FROM risk_events WHERE site_id=:site AND environment_kind=:environment
                UNION ALL
                SELECT 'observation', id, observed_at, source_label, quality_status, processing_method,
                    count, NULL, NULL, NULL, NULL, NULL
                FROM observations WHERE site_id=:site AND environment_kind=:environment AND :observation_scope
                UNION ALL
                SELECT 'suggestion', s.id, s.created_at, s.source_label, s.status, s.risk_type,
                    s.quantity, NULL, NULL, s.id, w.id, NULL
                FROM suggestions s LEFT JOIN scoped_orders w ON w.suggestion_id=s.id
                WHERE :dispatch_scope AND s.environment_kind=:environment
                    AND (s.site_id=:site OR s.source_site_id=:site OR s.target_site_id=:site)
                UNION ALL
                SELECT 'workorder', h.id, h.created_at, h.source_label, h.to_status, h.action,
                    NULL, NULL, NULL, CASE WHEN :dispatch_scope THEN w.suggestion_id END, w.id, NULL
                FROM workorder_history h JOIN scoped_orders w ON w.id=h.workorder_id
                WHERE h.environment_kind=:environment AND h.action NOT IN ('ACCEPTANCE_APPROVE', 'ACCEPTANCE_RETURN')
                UNION ALL
                SELECT 'acceptance', a.id, a.created_at, a.source_label, a.decision, NULL,
                    a.actual_quantity, NULL, NULL, NULL, w.id, a.id
                FROM acceptances a JOIN scoped_orders w ON w.id=a.workorder_id
                WHERE a.environment_kind=:environment
                UNION ALL
                SELECT 'ledger', l.id, l.occurred_at, l.source_label, NULL, l.entry_type,
                    l.delta, l.before_quantity, l.after_quantity, NULL, w.id,
                    CASE WHEN w.id IS NOT NULL THEN a.id END
                FROM inventory_ledger l
                    LEFT JOIN acceptances a ON l.entry_type='TRANSFER_ACCEPTANCE'
                        AND a.id=l.reference_id AND a.environment_kind=l.environment_kind
                    LEFT JOIN scoped_orders w ON w.id=a.workorder_id
                WHERE l.site_id=:site AND l.environment_kind=:environment
                    AND (NOT :ops OR w.id IS NOT NULL)
            ) SELECT * FROM events ORDER BY event_at DESC, kind, id DESC LIMIT :limit""",
            {
                "site": site_id,
                "environment": environment,
                "actor_id": actor["id"],
                "dispatch_scope": dispatch_scope,
                "observation_scope": role in {"AI", "DISP", "ACC"},
                "ops": role == "OPS",
                "limit": limit + 1,
            },
        ).fetchall()
        return {"items": [row_dict(row) for row in rows[:limit]], "has_more": len(rows) > limit}
    finally:
        conn.close()
