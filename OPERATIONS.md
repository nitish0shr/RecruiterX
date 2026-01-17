# Operations Runbook

## Production Deployment Guide

This document covers deployment, monitoring, and troubleshooting for the Recruiting Copilot.

---

## Table of Contents

1. [Prerequisites](#prerequisites)
2. [Environment Configuration](#environment-configuration)
3. [Deployment Steps](#deployment-steps)
4. [Health Checks](#health-checks)
5. [Monitoring & Alerts](#monitoring--alerts)
6. [Kill Switches](#kill-switches)
7. [Troubleshooting](#troubleshooting)
8. [Rollback Procedures](#rollback-procedures)

---

## Prerequisites

### Required Accounts & Credentials

1. **Greenhouse**
   - Harvest API key with these scopes:
     - Read: candidates, jobs, applications, users, scheduled_interviews
     - Write: scheduled_interviews, activity_feed/notes
   - Webhook secret for signature verification
   - Webhook endpoint registered in Greenhouse

2. **Microsoft 365 / Azure AD**
   - App registration with these application permissions:
     - `Mail.Send` - Send emails
     - `Calendars.ReadWrite` - Create/update calendar events
     - `Schedule.Read.All` - Read free/busy schedules
     - `OnlineMeetings.ReadWrite.All` - Create Teams meetings (optional)
   - Service account email for mailbox operations

3. **Anthropic Claude API**
   - API key with access to Claude claude-sonnet-4-20250514 or newer

---

## Environment Configuration

### Required Environment Variables

```bash
# Adapter mode (CRITICAL - defaults to production)
ADAPTER_MODE=production  # or 'development' for testing

# Database
DATABASE_URL=postgresql://user:pass@host/recruiting_copilot

# Greenhouse
GREENHOUSE_API_KEY=your-greenhouse-api-key
GREENHOUSE_WEBHOOK_SECRET=your-webhook-secret

# Microsoft Graph
AZURE_TENANT_ID=your-tenant-id
AZURE_CLIENT_ID=your-client-id
AZURE_CLIENT_SECRET=your-client-secret
GRAPH_USER_EMAIL=recruiting-service@yourcompany.com

# Claude API
ANTHROPIC_API_KEY=sk-ant-...

# Kill switches (optional)
KILL_SWITCH_GLOBAL=false
KILL_SWITCH_JOBS=[]
KILL_SWITCH_CANDIDATES=[]

# Logging
LOG_LEVEL=INFO
```

### Creating a .env File

```bash
cp .env.example .env
# Edit .env with your actual credentials
chmod 600 .env  # Restrict permissions
```

---

## Deployment Steps

### Option A: Docker Compose (Recommended)

```bash
# 1. Build the container
docker-compose build

# 2. Start the service
docker-compose up -d

# 3. Check logs
docker-compose logs -f api

# 4. Verify health
curl http://localhost:8000/health
```

### Option B: Direct Python

```bash
# 1. Create virtual environment
python3 -m venv venv
source venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run database migrations
alembic upgrade head

# 4. Start the server
ADAPTER_MODE=production uvicorn src.api.app:app --host 0.0.0.0 --port 8000
```

### Option C: Kubernetes (Production)

```bash
# 1. Create secrets
kubectl create secret generic recruiter-secrets \
  --from-literal=GREENHOUSE_API_KEY=... \
  --from-literal=GREENHOUSE_WEBHOOK_SECRET=... \
  --from-literal=AZURE_CLIENT_SECRET=... \
  --from-literal=ANTHROPIC_API_KEY=...

# 2. Apply deployment
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml
kubectl apply -f k8s/ingress.yaml
```

---

## Health Checks

### Basic Health Check

```bash
curl http://localhost:8000/health
```

Expected response:
```json
{
  "status": "healthy",
  "adapter_mode": "production",
  "production_ready": true,
  "integrations": {
    "ats": "Greenhouse",
    "calendar": "Microsoft Graph",
    "email": "Microsoft Graph",
    "llm": "Claude API"
  }
}
```

### Deep Health Check

```bash
curl http://localhost:8000/health/deep
```

Tests actual connectivity to Greenhouse and Microsoft Graph.

---

## Monitoring & Alerts

### Key Metrics to Monitor

1. **Webhook Processing**
   - `greenhouse_webhook_received` - Webhook arrivals
   - `greenhouse_webhook_invalid_signature` - Signature failures (ALERT if >5/min)
   - `graph_notification_received` - Graph notifications

2. **Scheduling Operations**
   - `meeting_scheduled` - Successful meetings
   - `schedule_proposal_created` - Proposals generated
   - `scheduling_escalation` - Failed to schedule (ALERT)

3. **Email Queue**
   - `email_queued` - Emails awaiting approval
   - `email_sent` - Emails sent
   - `email_rejected` - Emails rejected

4. **Reconciliation**
   - `reconciliation_discrepancies` - Drift detected
   - `reconciliation_repairs` - Auto-repairs made
   - `reconciliation_errors` - Reconciliation failures (ALERT)

5. **API Errors**
   - `greenhouse_api_error` - Greenhouse failures
   - `msgraph_api_error` - Graph failures
   - `claude_api_error` - Claude failures

### Log Queries

**Find webhook failures:**
```bash
grep "greenhouse_webhook_invalid_signature" /var/log/recruiter/*.log
```

**Find scheduling escalations:**
```bash
grep "scheduling_escalation" /var/log/recruiter/*.log | jq .
```

**Find reconciliation drift:**
```bash
grep "reconciliation_discrepancies" /var/log/recruiter/*.log | jq '.discrepancies'
```

---

## Kill Switches

### Global Kill Switch

Stops ALL agent operations immediately:

```bash
# Via API
curl -X POST http://localhost:8000/api/admin/kill-switch \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"global_switch": true}'

# Via environment (requires restart)
export KILL_SWITCH_GLOBAL=true
docker-compose restart api
```

### Per-Job Kill Switch

Pause automation for specific jobs:

```bash
curl -X POST http://localhost:8000/api/admin/kill-switch \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"add_jobs": ["job-123", "job-456"]}'
```

### Per-Candidate Kill Switch

Pause automation for specific candidates:

```bash
curl -X POST http://localhost:8000/api/admin/kill-switch \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"add_candidates": ["candidate-789"]}'
```

---

## Troubleshooting

### Webhook Signature Failures

**Symptom:** `greenhouse_webhook_invalid_signature` errors

**Causes:**
1. Wrong webhook secret configured
2. Webhook secret changed in Greenhouse
3. Payload modified by proxy/load balancer

**Resolution:**
```bash
# Verify webhook secret matches Greenhouse
echo $GREENHOUSE_WEBHOOK_SECRET

# Check if proxy is modifying payload
# Raw body must be used for signature verification
```

### Microsoft Graph 401/403 Errors

**Symptom:** `msgraph_api_error` with 401 or 403

**Causes:**
1. Azure AD app permissions not granted
2. Admin consent not given
3. Token expired

**Resolution:**
```bash
# Check token acquisition
curl -X POST "https://login.microsoftonline.com/$AZURE_TENANT_ID/oauth2/v2.0/token" \
  -d "grant_type=client_credentials&client_id=$AZURE_CLIENT_ID&client_secret=$AZURE_CLIENT_SECRET&scope=https://graph.microsoft.com/.default"

# Verify permissions in Azure Portal
# Ensure admin consent is granted
```

### Subscription Expiration

**Symptom:** Missing inbound notifications

**Causes:**
1. Graph subscriptions expired (max 3 days)
2. Renewal job failed

**Resolution:**
```bash
# Check subscription status
curl http://localhost:8000/api/admin/subscriptions \
  -H "Authorization: Bearer $ADMIN_TOKEN"

# Force renewal
curl -X POST http://localhost:8000/api/admin/subscriptions/renew \
  -H "Authorization: Bearer $ADMIN_TOKEN"
```

### Reconciliation Drift

**Symptom:** Mismatches between Outlook and Greenhouse

**Resolution:**
```bash
# Run manual reconciliation
curl -X POST "http://localhost:8000/api/admin/reconciliation/run?auto_repair=false" \
  -H "Authorization: Bearer $ADMIN_TOKEN"

# Review discrepancies before enabling auto-repair
curl -X POST "http://localhost:8000/api/admin/reconciliation/run?auto_repair=true" \
  -H "Authorization: Bearer $ADMIN_TOKEN"
```

---

## Rollback Procedures

### Quick Rollback (Kill Switch)

```bash
# Enable global kill switch immediately
curl -X POST http://localhost:8000/api/admin/kill-switch \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -d '{"global_switch": true}'
```

### Container Rollback

```bash
# Rollback to previous image
docker-compose stop api
docker tag recruiter-copilot:current recruiter-copilot:failed
docker tag recruiter-copilot:previous recruiter-copilot:current
docker-compose up -d api
```

### Database Rollback

```bash
# Rollback last migration
alembic downgrade -1

# Rollback to specific revision
alembic downgrade <revision_id>
```

---

## Subscription Renewal Strategy

Graph subscriptions expire after ~3 days. The system automatically renews them:

1. **Automatic:** SubscriptionRenewalScheduler runs every 6 hours
2. **Manual:** POST `/api/admin/subscriptions/renew`

**If subscriptions lapse:**
1. Inbound notifications stop
2. Use manual polling fallback
3. Create new subscriptions via API

---

## Security Notes

- Never log full API keys or tokens
- Webhook secrets must be stored securely
- Use least-privilege API credentials
- Audit logs contain truncated sensitive data
- All candidate-impacting decisions require human approval
