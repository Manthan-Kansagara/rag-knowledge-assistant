# Northstar Cloud Inc. — Information Security Guidelines (SEC-301)

## 1. Authentication and Password Standards
All corporate accounts must use a password of at least 12 characters stored in the approved password manager. Hardware FIDO2 security keys (such as YubiKey 5C) are mandatory for production cloud consoles, GitHub organization access, and database admin panels. SMS-based one-time codes are prohibited for administrative accounts.

## 2. API Keys and Secret Rotation
Production JWT signing secrets and third-party AI provider keys (such as Groq and OpenAI keys) must be rotated every 90 days under schedule SEC-ROT-90. Secrets must never be committed to Git repositories, logged in application output, or shared in Slack messages. If a secret is accidentally exposed, revoke it within 15 minutes and file an incident report to `security@northstar.example`.

## 3. Data Classification Tiers
- **Tier 1 — Public:** Marketing docs, public API documentation, and published blog posts.
- **Tier 2 — Internal:** Engineering runbooks, onboarding guides, and team meeting notes (`visibility=shared`).
- **Tier 3 — Confidential:** Customer contracts, employee compensation files, and unreleased M&A memos (`visibility=private`, restricted to owner and explicitly authorized admins).

## 4. Endpoint Protection and Vulnerability Disclosure
All production API endpoints require TLS 1.2 or higher, explicit CORS origin allowlists, and sliding-window rate limiting on login and AI endpoints. Security researchers may report suspected vulnerabilities to `security@northstar.example` with a 48-hour acknowledgement target.
