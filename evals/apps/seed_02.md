# PRD: ShopFlow — One-Click Express Checkout

## 1. Document Metadata & Overview
- **Product:** ShopFlow Consumer Web & Mobile Web Storefront
- **Author:** Maya Patel, Principal Product Manager
- **Status:** Draft v2
- **Target Release:** Q4 (October 20)
- **Stakeholders:** Checkout Engineering, Payments Infrastructure, Fraud & Risk, Design

ShopFlow's current 4-step checkout requires returning shoppers to re-confirm shipping address, delivery speed, and payment method on every purchase. One-Click Express Checkout lets eligible logged-in shoppers complete a single-item purchase directly from the Product Detail Page (PDP) using their default saved address and card on file.

## 2. Problem Statement & Background
Across 1.2M monthly checkout sessions in Q2, mobile cart abandonment averaged 68%, and funnel telemetry shows 41% of returning logged-in shoppers drop off between clicking "Proceed to Checkout" and submitting the payment form. In 24 moderated user interviews, 17 returning buyers cited repetitive form confirmation as their main reason for postponing impulse purchases under $100.

## 3. Goals & Objectives
- Reduce friction for repeat shoppers purchasing single items directly from Product Detail Pages.
- Increase checkout conversion without elevating unauthorized charges or payment failures.

## 4. Success Metrics & Guardrails
- **Primary — Returning-User Checkout Conversion:** Increase returning-user checkout completion rate from 54% to 62% within 45 days of 100% rollout.
- **Primary — Average Order Value:** Increase overall average order value (AOV) by 5x within 1 week of launch (from $68 to $340).
- **Primary — Customer Sentiment:** Raise Express Checkout NPS to 85.
- **Guardrail — Payment Reliability:** Keep payment authorization failure rate <= 1.2% (baseline: 1.0%) and checkout confirmation API latency < 400ms at p95.
- **Guardrail — Order Cancellation / Chargeback Rate:** Keep post-purchase dispute rate <= 0.15% (baseline: 0.12%).

## 5. Target Users & Personas
- **Repeat Convenience Shopper (Primary):** Logged-in US shoppers who have completed >= 2 orders in the last 90 days, have at least one verified default Stripe card on file, and a verified US shipping address. Represents 38% of monthly GMV.
- **Power Replenishment Buyer (Secondary):** Subscribers reordering consumable items under $75 on mobile Safari during commutes.

## 6. Scope (In-Scope)
- "Buy Now in 1 Click" button on Product Detail Pages for eligible logged-in shoppers on Desktop Web (Chrome, Safari, Firefox, Edge) and Mobile Web (iOS Safari, Android Chrome).
- Confirmation bottom-sheet/modal displaying default shipping address, masked card last-4, itemized tax/shipping total, and a single "Confirm & Pay" action.
- US domestic shipping addresses and USD currency only, billed via saved Stripe card PaymentMethods.
- 15-minute post-order self-service cancellation window prior to warehouse fulfillment lock.

## 7. Non-Goals (Out of Scope)
- Guest checkout users without a ShopFlow account are out of scope for v1.
- Apple Pay, Google Pay, and Buy-Now-Pay-Later providers (Klarna, Affirm) are out of scope for v1.
- International multi-currency shipping and customs tax calculation are out of scope for v1.
- Multi-item cart express checkout (v1 is single-SKU PDP purchase only).

## 8. User Stories & Functional Requirements

### 8.1 Eligibility & Button Rendering
- **[P0] Render Express Checkout button on PDP:** Render the "Buy Now in 1 Click" button on Product Detail Pages for eligible returning shoppers with a saved Stripe card and US shipping address.
  - *Acceptance Criterion:* Button loads fast and works reliably.

### 8.2 Payment Execution & Cancellation
- **[P0] Idempotent one-click payment confirmation:** Submitting "Confirm & Pay" creates an order and authorizes the saved Stripe PaymentMethod using a client-generated UUID idempotency key.
  - *Acceptance Criterion:* Given an eligible shopper clicks "Confirm & Pay", the backend creates exactly one order record and confirms the Stripe PaymentIntent within 1,500ms p95; duplicate taps with the same idempotency key return the original order ID without double-charging.
- **[P1] Apple Pay biometric express sheet:** Support Apple Pay biometric confirmation inside the Express Checkout sheet with fallback to saved cards.
  - *Acceptance Criterion:* On Safari with Apple Pay enabled, tapping "Confirm & Pay" invokes `ApplePaySession` within 500ms and falls back to the saved Stripe card if the user cancels the biometric prompt.
- **Self-service order cancellation:** Allow shoppers to cancel an Express Checkout order within 15 minutes of placement via the Order Confirmation screen.
  - *Acceptance Criterion:* Clicking "Cancel Order" within 15 minutes voids the uncaptured PaymentIntent and transitions order status to `CANCELLED` within 2 seconds; after 15 minutes the button is disabled and explains fulfillment has begun.

## 9. Non-Functional Requirements
- **[P0] PCI & Security:** Card PAN/CVC must never touch ShopFlow servers; all charges execute exclusively via tokenized Stripe `pm_*` IDs over TLS 1.3 with CSRF token validation.
- **[P0] Availability:** Express Checkout eligibility check must degrade gracefully—if the Eligibility Service fails or exceeds 300ms timeout, hide the 1-Click button and leave standard "Add to Cart" unaffected.

## 10. UX / Design & User Flows
- **Happy Path:** PDP -> Tap "Buy Now in 1 Click" -> Review sheet (address, masked card, tax/shipping, total) -> Tap "Confirm & Pay" -> Order Confirmation screen with 15-minute "Cancel Order" countdown.
- **Declined Card State:** If Stripe returns `card_declined`, show an inline error banner with the specific decline reason and a CTA to switch to standard checkout to enter another card.
- **Out-of-Stock Race Condition:** If inventory drops to 0 before authorization, abort PaymentIntent creation and display "Item just sold out" without charging the user.

## 11. Technical Architecture & Dependencies
- **Services:** New `POST /v2/checkout/express` endpoint in `checkout-service` calling `payments-infra` (Owner: @jchen, Payments Platform) and `inventory-reservation-service` (Owner: @kokafor, Fulfillment Eng).
- **External API:** Stripe API `2025-10` with manual capture (`capture_method: manual`) held for 15 minutes before auto-capture job runs; SLA 99.99%.
- **Fallback Plan:** Feature flag circuit breaker automatically hides the Express button and routes 100% of users to standard checkout if `checkout-service` 5xx rate exceeds 0.5% over any 5-minute window.

## 12. Risks, Assumptions & Mitigations
- **Risk — Accidental one-tap purchases:** Users may tap "Buy Now" unintentionally on mobile. *Mitigation (Owner: Design + Checkout Eng):* Require a two-step review sheet ("Buy Now" -> "Confirm & Pay") plus a prominent 15-minute one-click cancel window before payment capture.
- **Risk — Fraudulent account takeover abuse:** Compromised accounts could place rapid orders with saved cards. *Mitigation (Owner: Fraud & Risk):* Enforce Stripe Radar velocity rules (max 3 express orders/hour per account) and require step-up 3DS verification for orders > $250 or newly changed shipping addresses.
- **Risk — Tax calculation latency spikes:** Live Avalara tax lookup could slow down sheet rendering. *Mitigation (Owner: Checkout Eng):* Cache ZIP-level tax estimates for 15 minutes and recompute exact tax synchronously only on final confirmation.

## 13. Rollout & Release Plan
- **Phase 1 (Week 1 — Oct 6):** 5% A/B test on US eligible traffic. Go/No-Go gate to proceed: payment auth failure rate <= 1.2%, checkout p95 latency < 400ms, zero P0/Sev-1 incidents, accidental cancel rate < 3%.
- **Phase 2 (Week 2 — Oct 13):** Expand to 25% of US eligible traffic AND open Express Checkout to UK and EU shoppers with GBP/EUR currency support. Go/No-Go gate: conversion lift >= +3% with p < 0.05 and dispute rate <= 0.15%.
- **Phase 3 (Week 3 — Oct 20):** 100% GA rollout.
- **Rollback Criteria:** Automated feature-flag rollback triggers immediately if checkout 5xx error rate > 0.5% for 5 minutes, payment auth failure rate > 2.0%, or duplicate-charge alert fires.

## 14. Open Questions & Appendix
- **Q1 (Owner: Finance, Due Sept 25):** Confirm whether 15-minute uncaptured auth holds impact debit card pending balances for major US banks.
- **Q2 (Owner: Analytics, Due Sept 28):** Finalize Snowplow event taxonomy for `express_sheet_viewed`, `express_confirmed`, and `express_cancelled_within_15m`.