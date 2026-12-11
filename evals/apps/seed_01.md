# PRD: PulseChat — Threaded Replies & @mention Notifications

## 1. Document Metadata & Overview
- **Product:** PulseChat (B2B Team Collaboration Web & Desktop App)
- **Author:** Alex Rivera, Senior Product Manager
- **Status:** In Review
- **Target Release:** Q3 (July 15)
- **Stakeholders:** Engineering (Messaging Core, Web Client), Design, Customer Success

PulseChat currently renders all channel messages in a single flat chronological stream. This PRD defines v1 of single-level Threaded Replies and `@mention` notifications so teams can hold focused side-conversations without flooding shared channels.

## 2. Problem Statement & Background
Teams frequently complain that busy channels are hard to follow and important messages get lost in the scrollback. People say it feels chaotic when multiple topics happen at once, and leadership believes adding threads will make PulseChat much stickier for larger organizations.

## 3. Goals & Objectives
- Reduce visual noise in high-traffic channels by grouping replies under their parent message.
- Help team members quickly identify and respond to messages directed specifically at them via `@mentions`.
- Increase sustained daily engagement among multi-team workspaces.

## 4. Success Metrics & Guardrails
- **Thread Adoption Rate:** Increase weekly active channel replies from 28% to 40% of DAU within 60 days of GA.
- **Collaboration Satisfaction:** Improve team collaboration satisfaction score by 20%.
- **Mobile Mention Engagement:** Achieve 35% mobile push notification open rate on iOS and Android within 30 days of launch.

## 5. Target Users & Personas
- **Primary Audience:** All PulseChat users and anyone who communicates at work and wants better messaging.

## 6. Scope (In-Scope)
- Single-level reply threads anchored to any channel message on the PulseChat Web app (Chrome, Firefox, Safari) and Electron Desktop app (macOS, Windows).
- Right-hand Thread Detail sidebar showing parent message, chronological replies, and composer.
- `@mention` typeahead autocomplete inside channel and thread composers, plus a dedicated "Threads" unread inbox view.
- General channel UX improvements and other messaging enhancements as needed across all client surfaces.

## 7. Non-Goals (Out of Scope)
- Native iOS and Android mobile apps are out of scope for v1 (mobile thread support is deferred to Q4).
- Nested sub-threads deeper than 1 level (replies to replies remain flat inside the thread).
- AI-generated thread summaries or automatic action-item extraction.
- We will not build a buggy experience or degrade message security.

## 8. User Stories & Functional Requirements

### 8.1 Thread Creation & Viewing
- **[P0] Start and reply to a thread:** Users can click "Reply in thread" on any channel message to open the right-hand Thread Detail sidebar and submit a reply.
  - *Acceptance Criterion:* Given a user submits a non-empty reply, when the server acknowledges the POST `/v1/threads/{message_id}/replies` request, the reply persists in Postgres and renders in the sidebar for all active channel subscribers within 250ms p95.
- **[P1] Inline reply summary:** Display an inline thread reply counter and participant avatar stack beneath each parent message.

### 8.2 Mentions & Notifications
- **[P1] Mention autocomplete:** Autocomplete `@mention` dropdown as the user types a display name or handle inside a thread composer.
  - *Acceptance Criterion:* Autocomplete results should appear quickly as the user types.
- **[P2] Unread mentions inbox:** Highlight unread mentions in the Threads inbox.
  - *Acceptance Criterion:* The Threads inbox should feel clean, intuitive, and delightful to scan.
- **Mute thread notifications:** Allow users to mute individual threads so they stop receiving mention alerts for that thread.
  - *Acceptance Criterion:* Clicking "Mute thread" persists `muted=true` for `(user_id, thread_id)` and suppresses subsequent unread badges and alerts within 1 second.
- **[P1] Mobile push alerts for mentions:** Send push notifications to iOS and Android devices when a user is `@mentioned` in a thread.
  - *Acceptance Criterion:* Push payloads are dispatched via APNs and FCM within 3 seconds of message persistence for 99% of mentions.

## 9. Non-Functional Requirements
- **[P0] Latency:** Thread fetch (`GET /v1/threads/{message_id}/replies?limit=50`) must complete in < 200ms at p95 under 5,000 requests/second peak load.
- **[P0] Accessibility:** Thread sidebar and `@mention` dropdown must pass WCAG 2.1 AA keyboard navigation (Tab, Arrow keys, Enter, Escape) and screen-reader ARIA live region announcements.
- **[P1] Authorization:** Users cannot fetch or post replies to threads belonging to private channels where they are not active members (HTTP 403 enforced server-side).

## 10. UX / Design & User Flows
- **Entry Point:** Hovering a channel message reveals a quick-action toolbar with "Reply in thread". Clicking opens a 400px collapsible right-hand pane without losing main channel scroll position.
- **Deleted Parent State:** If a parent message is deleted while replies exist, render a tombstone placeholder ("This message was deleted") while keeping existing replies readable.
- **Empty State:** Opening the Threads inbox with zero active threads shows a concise explanation and CTA to return to the last active channel.

## 11. Technical Architecture & Dependencies
- **Data Model:** Add `parent_message_id` (nullable FK to `messages.id`, indexed on `(channel_id, parent_message_id, created_at)`) and a `thread_subscriptions` table tracking `last_read_at` and `muted`.
- **Realtime Fanout:** Reuse existing WebSocket gateway rooms per `channel_id` with a new `thread.reply.created` event envelope.
- **External Dependencies:** Thread mention routing relies on the Notifications Platform team's upcoming v2 event bus migration and the Search Indexing service schema update so threaded messages remain searchable.

## 12. Risks, Assumptions & Mitigations
- **Risk — Notification fatigue in large channels:** Users mentioned in active threads could be spammed. *Mitigation (Owner: Web Eng):* Batch unread count badges per thread and expose a one-click "Mute thread" action in the thread header.
- **Risk — WebSocket payload bloat:** Including full avatar URLs on every reply event could increase bandwidth. *Mitigation (Owner: Messaging Core):* Send compact user IDs in the event payload and hydrate from the client profile cache.
- **Risk — Database write amplification:** High-volume threads on channels with 10,000+ members could trigger lock contention on `thread_subscriptions` and degrade Postgres primary performance.

## 13. Rollout & Release Plan
- **Phase 1 (Week 1 — June 24):** Internal dogfooding across PulseChat employee workspaces (1% traffic).
- **Phase 2 (Week 2 — July 1):** Opt-in beta for 10% of Pro workspaces via feature flag `threads_v1_enabled`.
- **Phase 3 (Week 3 — July 15):** General Availability (100% rollout) to all Web and Desktop workspaces.

## 14. Open Questions & Appendix
- **Q1 (Owner: Legal, Due June 10):** Does message retention deletion purge child replies when a parent message expires under enterprise retention policies?
- **Q2 (Owner: Design, Due June 12):** Should users be able to check "Also send to channel" from inside a thread reply in v1, or defer to v1.1?