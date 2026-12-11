# PRD: Workspace Dashboard Refresh

## 1. Document Metadata & Overview
- **Product:** Core SaaS Web Dashboard
- **Status:** Draft

## 2. Problem Statement & Background
Dashboard load latency increased from 1.2s to 2.9s p95 after adding 4 new widgets in Q1, and 34% of enterprise admins reported slow morning load times in the Q2 customer survey (n=180).

## 3. Goals & Objectives
- Speed up initial dashboard render for enterprise admins.

## 4. Success Metrics & Guardrails
- Reduce dashboard p95 time-to-interactive from 2.9s to < 1.0s within 30 days of launch.
- Guardrail: Maintain widget data freshness within 60 seconds and keep client JS error rate < 0.1%.

## 5. Scope (In-Scope)
- Lazy-load below-the-fold widgets on the Web Dashboard home route (`/dashboard`) for Enterprise and Pro tiers.

## 6. Non-Goals (Out of Scope)
- We will not build bad things.
- We will not crash the app.
- We will not make users sad.