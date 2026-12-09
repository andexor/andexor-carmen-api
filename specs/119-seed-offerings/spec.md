<!--
SPDX-License-Identifier: Apache-2.0
Copyright 2026 Andexor Network, Inc.
Author: Ed Jenkins
-->

# Feature Specification: The offerings and their questions

**Created**: 2026-12-09

**Status**: Built (#286).

**Input**: The cards of the service pages of andexor.net (`specs/114-offerings/spec.md`, FR-008). Ed decided the list on 2026-12-09.

## Requirements

- **FR-001**: Migration `0070` adds the 27 offerings below, 13 `NEED` questions (219 to 231), and their links, and asks for a rescoring. Migrations `0071` and `0072` set the weight of those 13, and then of every question of the rubric, to 5 (Ed, 2026-12-09), until he has reviewed them. No endpoint changes.
- **FR-002**: An offering with no question has no Need: what it fixes cannot be seen from outside. It is in the catalog.
- **FR-003**: The smoke test expects an offering with a Need for its company.

A number is a question that was there before.

| Service | Offering | Questions |
|---------|----------|-----------|
| web-development | New Website | 203 |
| web-development | Website Redesign | 211, 204 |
| web-development | Website Speed | 205, 201 |
| web-development | Forms and Web Applications | Can customers send a request or sign up through a form on their own site? |
| web-development | Online Shop | Can customers buy or pay on their website? |
| web-development | Application Reliability and Security | - |
| web-hosting | Managed Website Hosting | 213, 212, 205 |
| web-hosting | Monitoring and Complex Setups | - |
| technical-seo | Local Search and Maps | Is the business listed on Google Maps with a claimed profile? |
| technical-seo | Search Authority | 202 |
| technical-seo | Indexing Fixes | Do the main pages of their site appear in search results? |
| technical-seo | Domain Strategy | Does their domain name match their business name? |
| agentic-systems | AI Phone Assistant | Is their phone answered at any hour? |
| agentic-systems | Appointment Booking | Can customers book an appointment online? |
| agentic-systems | Chat Assistant | 206 |
| agentic-systems | Quotes and Proposals | Can customers get a price or a quote online without waiting? |
| agentic-systems | Agent-to-Agent Sales | - |
| cost-reduction | Cloud Capacity Review | - |
| cost-reduction | Logs, Metrics, and Alerts | - |
| growth-marketing | Branded Email | Do they use email at their own domain? |
| growth-marketing | Newsletter | Do they send a newsletter? |
| growth-marketing | Blog | Do they publish articles on their site regularly? |
| growth-marketing | Social Media Campaigns | Are they active on social media? |
| growth-marketing | Press Releases | Have they announced news about themselves in the past year? |
| lead-generation | Lead Feed | 214, 208 |
| process-re-engineering | Process Documentation and Speed | - |
| process-re-engineering | Modernization and Adoption | - |
