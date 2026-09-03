"""
FR-16 Outbound Regression Notifications
Dispatches alerts to Slack webhooks, generic webhooks, and email targets
when a regression event is detected.
"""
import json
import logging
from typing import Any, Dict, List
from uuid import UUID, uuid4

import httpx

from api.core.database import db_manager
from api.core.metrics import alerts_dispatched

logger = logging.getLogger("traject.services.notifications")


class NotificationService:
    """Sends outbound regression alerts to configured webhook/email targets."""

    async def get_active_webhooks(self, project_id: UUID) -> List[Dict[str, Any]]:
        """Returns all active alert_webhooks for a project."""
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    rows = await conn.fetch(
                        """
                        SELECT * FROM regression.alert_webhooks
                        WHERE project_id = $1 AND is_active = true;
                        """,
                        project_id,
                    )
                    return [dict(r) for r in rows]
            except Exception as e:
                logger.error(f"Error fetching webhooks for project {project_id}: {e}")
        return []

    async def register_webhook(
        self,
        project_id: UUID,
        kind: str,
        target_url: str,
        min_severity: str = "MEDIUM",
    ) -> Dict[str, Any]:
        """Registers a new outbound alert webhook for a project."""
        webhook_id = uuid4()
        record = {
            "id": str(webhook_id),
            "project_id": str(project_id),
            "kind": kind,
            "target_url": target_url,
            "min_severity": min_severity,
            "is_active": True,
        }
        if db_manager.pg_pool:
            try:
                async with db_manager.pg_pool.acquire() as conn:
                    await conn.execute(
                        """
                        INSERT INTO regression.alert_webhooks
                            (id, project_id, kind, target_url, min_severity, is_active)
                        VALUES ($1, $2, $3::regression.webhook_kind, $4, $5::regression.severity, true);
                        """,
                        webhook_id,
                        project_id,
                        kind.upper(),
                        target_url,
                        min_severity.upper(),
                    )
            except Exception as e:
                logger.error(f"Error registering webhook: {e}")
        return record

    async def dispatch_regression_alert(
        self,
        regression_event: Dict[str, Any],
        project_id: UUID,
    ) -> None:
        """
        Dispatches outbound notifications for a regression event to all active
        webhooks whose min_severity threshold is met.
        """
        webhooks = await self.get_active_webhooks(project_id)
        if not webhooks:
            return

        event_severity = regression_event.get("severity", "LOW")
        severity_rank = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
        event_rank = severity_rank.get(event_severity, 0)

        payload = self._build_payload(regression_event)

        async with httpx.AsyncClient(timeout=10.0) as client:
            for webhook in webhooks:
                min_rank = severity_rank.get(webhook.get("min_severity", "MEDIUM"), 1)
                if event_rank < min_rank:
                    logger.debug(
                        f"Skipping webhook {webhook['id']}: event severity {event_severity} "
                        f"below threshold {webhook['min_severity']}"
                    )
                    continue

                kind = webhook.get("kind", "GENERIC").upper()
                target_url = webhook["target_url"]
                dispatch_id = uuid4()
                status = "FAILED"
                response_code = None

                try:
                    if kind == "SLACK":
                        body = self._build_slack_body(regression_event)
                    else:
                        body = payload

                    resp = await client.post(
                        target_url,
                        content=json.dumps(body),
                        headers={"Content-Type": "application/json"},
                    )
                    response_code = resp.status_code
                    if resp.status_code < 400:
                        status = "SENT"
                    logger.info(
                        f"Dispatched alert to {kind} webhook {target_url}: HTTP {resp.status_code}"
                    )
                except Exception as e:
                    logger.error(f"Failed to dispatch alert to {target_url}: {e}")

                alerts_dispatched.labels(kind=kind, status=status).inc()

                # Record dispatch in DB
                if db_manager.pg_pool:
                    try:
                        async with db_manager.pg_pool.acquire() as conn:
                            await conn.execute(
                                """
                                INSERT INTO regression.alert_dispatches
                                    (id, regression_event_id, alert_webhook_id, status, response_code)
                                VALUES ($1, $2, $3, $4, $5);
                                """,
                                dispatch_id,
                                UUID(str(regression_event["id"])),
                                UUID(str(webhook["id"])),
                                status,
                                response_code,
                            )
                    except Exception as e:
                        logger.error(f"Error recording dispatch: {e}")

    def _build_payload(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Builds the generic JSON webhook payload."""
        return {
            "event_type": "regression_detected",
            "regression_id": event.get("id"),
            "project_id": event.get("project_id"),
            "evaluation_run_id": event.get("evaluation_run_id"),
            "severity": event.get("severity"),
            "regression_type": event.get("regression_type"),
            "baseline_score": event.get("baseline_score"),
            "current_score": event.get("current_score"),
            "score_delta": event.get("score_delta"),
            "summary": event.get("root_cause_analysis", {}).get("summary", ""),
            "created_at": str(event.get("created_at", "")),
        }

    def _build_slack_body(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Builds a Slack Block Kit message for the regression event."""
        severity = event.get("severity", "UNKNOWN")
        delta = event.get("score_delta", 0)
        emoji = {"CRITICAL": ":red_circle:", "HIGH": ":orange_circle:", "MEDIUM": ":yellow_circle:", "LOW": ":white_circle:"}.get(severity, ":white_circle:")
        rca = event.get("root_cause_analysis") or {}
        summary = rca.get("summary", "No summary available.")

        return {
            "text": f"{emoji} *Traject Regression Detected* — Severity: {severity}",
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": f"{emoji} Regression Detected — {severity}"},
                },
                {
                    "type": "section",
                    "fields": [
                        {"type": "mrkdwn", "text": f"*Score Delta:*\n`{delta:+.4f}`"},
                        {"type": "mrkdwn", "text": f"*Run ID:*\n`{event.get('evaluation_run_id', 'N/A')}`"},
                        {"type": "mrkdwn", "text": f"*Project:*\n`{event.get('project_id', 'N/A')}`"},
                        {"type": "mrkdwn", "text": f"*Type:*\n`{event.get('regression_type', 'N/A')}`"},
                    ],
                },
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"*Root Cause Summary:*\n{summary}"},
                },
            ],
        }


notification_service = NotificationService()
