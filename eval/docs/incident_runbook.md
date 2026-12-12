# Northstar Cloud Inc. — Production Incident Runbook

## 1. Severity Tiers and Response SLAs
- **SEV-1 (Critical Outage):** Complete service unavailability or data loss affecting production customers. Initial acknowledgement SLA is 10 minutes, and status page updates are required every 30 minutes. Escalate immediately to the primary on-call engineer via PagerDuty channel `#inc-sev1`.
- **SEV-2 (Degraded Service):** Partial feature failure or elevated error rate above 2%. Initial acknowledgement SLA is 30 minutes, with updates every 2 hours.
- **SEV-3 (Minor Issue):** Non-blocking bug with an available workaround; triaged during next business day hours.

## 2. Common Error Codes and Remediation
- **ERR-5042 (Ingestion Queue Stalled):** Triggered when the background document embedding worker loses its database connection pool. Run `supervisorctl restart ingestion-worker` and verify the health endpoint returns `database: ok`.
- **ERR-4108 (Vector Dimension Mismatch):** Occurs when a query embedding vector length does not match the `chunks` table schema (`1536`). Check `EMBEDDING_MODEL` and `EMBEDDING_DIMENSION` environment variables immediately; do not alter table columns without an Alembic migration.
- **ERR-9001 (Upstream LLM Rate Limit Saturation):** Occurs when Groq returns sustained `429 Too Many Requests` errors for more than 60 seconds. Enable graceful fallback banner `AI_DEGRADED_MODE=true` and notify the platform lead.
- **ERR-3317 (Read Replica Lag Exceeded):** Triggered when PostgreSQL read replica replication lag exceeds 5 seconds. Route read queries back to primary using `READ_REPLICA_ENABLED=false`.

## 3. Database Failover Procedure
Before promoting a standby PostgreSQL node, confirm zero active Alembic migrations are running. Announce maintenance mode in `#ops-warroom`, promote the standby via `pg_ctl promote`, update the `DATABASE_URL` secret in the Render dashboard, and execute `GET /api/v1/health` from two regions to verify recovery.
