-- SPDX-License-Identifier: Apache-2.0
-- Copyright 2026 Andexor Network, Inc.
-- Author: Ed Jenkins <ed@andexor.net>

-- Migration: seed_offerings.
-- Write only this migration's changes. Never edit another migration file, and do not insert into
-- schema_migration (tools/migrate.py does). Mark every column that holds an SRT code with a
-- "-- SRT domain: X" comment on its line, in CREATE TABLE or ALTER TABLE ... ADD COLUMN; the
-- triggers are generated. Add before you remove: a drop or a rename needs the line
-- "Unused since #<pull request>" (as a comment of its own). Then run ./tools/build_schema.sh and python3 tools/check_schemas.py.

-- #286, specs/119-seed-offerings/spec.md: the offerings from the cards of the service pages of andexor.net, as
-- Ed decided the list (2026-12-09), with their questions. Data alone: no table changes.
INSERT INTO service_offering (id, service_id, name, description, sort_order) VALUES
  ('new-website', 'web-development', 'New Website', 'A new site or a brochure site, on a strong technical foundation', 1),
  ('website-redesign', 'web-development', 'Website Redesign', 'A fresh, modern look for a site you already have', 2),
  ('website-speed', 'web-development', 'Website Speed', 'Find what slows your pages down and fix it', 3),
  ('forms-and-web-applications', 'web-development', 'Forms and Web Applications', 'Forms and applications built into your own site', 4),
  ('online-shop', 'web-development', 'Online Shop', 'Sell products and services on your website', 5),
  ('application-reliability-and-security', 'web-development', 'Application Reliability and Security', 'Observability, performance, hidden errors, and security scans for your applications', 6),
  ('managed-website-hosting', 'web-hosting', 'Managed Website Hosting', 'Hosting on AWS, Cloudflare, or Google Cloud, run for you', 1),
  ('monitoring-and-complex-setups', 'web-hosting', 'Monitoring and Complex Setups', 'Dashboards, and several applications that appear as one website', 2),
  ('local-search-and-maps', 'technical-seo', 'Local Search and Maps', 'Your business profile and its place on Google, Apple, and other maps', 1),
  ('search-authority', 'technical-seo', 'Search Authority', 'Brand and topical authority, with use case and competitor analysis', 2),
  ('indexing-fixes', 'technical-seo', 'Indexing Fixes', 'Pages that are crawled and not indexed', 3),
  ('domain-strategy', 'technical-seo', 'Domain Strategy', 'The domain names that suit your business and your products', 4),
  ('ai-phone-assistant', 'agentic-systems', 'AI Phone Assistant', 'A virtual assistant that answers the phone at any hour', 1),
  ('appointment-booking', 'agentic-systems', 'Appointment Booking', 'An assistant that books appointments on your calendar', 2),
  ('chat-assistant', 'agentic-systems', 'Chat Assistant', 'A chatbot that starts conversations and answers routine questions', 3),
  ('quotes-and-proposals', 'agentic-systems', 'Quotes and Proposals', 'An agent that gives quotes and writes proposals', 4),
  ('agent-to-agent-sales', 'agentic-systems', 'Agent-to-Agent Sales', 'Sales made between agents, without a website', 5),
  ('cloud-capacity-review', 'cost-reduction', 'Cloud Capacity Review', 'Databases and applications sized to what you use', 1),
  ('logs-metrics-and-alerts', 'cost-reduction', 'Logs, Metrics, and Alerts', 'Less noise in logs and alerts, and numbers kept as metrics', 2),
  ('branded-email', 'growth-marketing', 'Branded Email', 'Email from your own domain name', 1),
  ('newsletter', 'growth-marketing', 'Newsletter', 'A newsletter to your subscribers, set up to be delivered', 2),
  ('blog', 'growth-marketing', 'Blog', 'A blog on your website, with a content management system', 3),
  ('social-media-campaigns', 'growth-marketing', 'Social Media Campaigns', 'The right platforms and campaigns for your business', 4),
  ('press-releases', 'growth-marketing', 'Press Releases', 'Press releases about what your company does', 5),
  ('lead-feed', 'lead-generation', 'Lead Feed', 'A steady list of prospects that fit your ideal customer', 1),
  ('process-documentation-and-speed', 'process-re-engineering', 'Process Documentation and Speed', 'Processes written down, shortened, and automated', 1),
  ('modernization-and-adoption', 'process-re-engineering', 'Modernization and Adoption', 'Past legacy systems, and past doubts about a new tool or process', 2);

-- A new question is worded so that yes is the good outcome, and names its service.
INSERT INTO rubric_criterion (id, section, prompt, answer_type, weight, sort_order) VALUES
  ('00000000-0000-4000-8000-000000000219', 'NEED', 'Can customers send a request or sign up through a form on their own site?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000220', 'NEED', 'Can customers buy or pay on their website?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000221', 'NEED', 'Is the business listed on Google Maps with a claimed profile?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000222', 'NEED', 'Do the main pages of their site appear in search results?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000223', 'NEED', 'Does their domain name match their business name?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000224', 'NEED', 'Is their phone answered at any hour?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000225', 'NEED', 'Can customers book an appointment online?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000226', 'NEED', 'Can customers get a price or a quote online without waiting?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000227', 'NEED', 'Do they use email at their own domain?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000228', 'NEED', 'Do they send a newsletter?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000229', 'NEED', 'Do they publish articles on their site regularly?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000230', 'NEED', 'Are they active on social media?', 'YES_NO', 2, 4),
  ('00000000-0000-4000-8000-000000000231', 'NEED', 'Have they announced news about themselves in the past year?', 'YES_NO', 2, 4);
INSERT INTO rubric_criterion_service (criterion_id, service_id) VALUES
  ('00000000-0000-4000-8000-000000000219', 'web-development'),
  ('00000000-0000-4000-8000-000000000220', 'web-development'),
  ('00000000-0000-4000-8000-000000000221', 'technical-seo'),
  ('00000000-0000-4000-8000-000000000222', 'technical-seo'),
  ('00000000-0000-4000-8000-000000000223', 'technical-seo'),
  ('00000000-0000-4000-8000-000000000224', 'agentic-systems'),
  ('00000000-0000-4000-8000-000000000225', 'agentic-systems'),
  ('00000000-0000-4000-8000-000000000226', 'agentic-systems'),
  ('00000000-0000-4000-8000-000000000227', 'growth-marketing'),
  ('00000000-0000-4000-8000-000000000228', 'growth-marketing'),
  ('00000000-0000-4000-8000-000000000229', 'growth-marketing'),
  ('00000000-0000-4000-8000-000000000230', 'growth-marketing'),
  ('00000000-0000-4000-8000-000000000231', 'growth-marketing');

INSERT INTO rubric_criterion_offering (criterion_id, offering_id) VALUES
  ('00000000-0000-4000-8000-000000000203', 'new-website'),
  ('00000000-0000-4000-8000-000000000211', 'website-redesign'),
  ('00000000-0000-4000-8000-000000000204', 'website-redesign'),
  ('00000000-0000-4000-8000-000000000205', 'website-speed'),
  ('00000000-0000-4000-8000-000000000201', 'website-speed'),
  ('00000000-0000-4000-8000-000000000219', 'forms-and-web-applications'),
  ('00000000-0000-4000-8000-000000000220', 'online-shop'),
  ('00000000-0000-4000-8000-000000000213', 'managed-website-hosting'),
  ('00000000-0000-4000-8000-000000000212', 'managed-website-hosting'),
  ('00000000-0000-4000-8000-000000000205', 'managed-website-hosting'),
  ('00000000-0000-4000-8000-000000000221', 'local-search-and-maps'),
  ('00000000-0000-4000-8000-000000000202', 'search-authority'),
  ('00000000-0000-4000-8000-000000000222', 'indexing-fixes'),
  ('00000000-0000-4000-8000-000000000223', 'domain-strategy'),
  ('00000000-0000-4000-8000-000000000224', 'ai-phone-assistant'),
  ('00000000-0000-4000-8000-000000000225', 'appointment-booking'),
  ('00000000-0000-4000-8000-000000000206', 'chat-assistant'),
  ('00000000-0000-4000-8000-000000000226', 'quotes-and-proposals'),
  ('00000000-0000-4000-8000-000000000227', 'branded-email'),
  ('00000000-0000-4000-8000-000000000228', 'newsletter'),
  ('00000000-0000-4000-8000-000000000229', 'blog'),
  ('00000000-0000-4000-8000-000000000230', 'social-media-campaigns'),
  ('00000000-0000-4000-8000-000000000231', 'press-releases'),
  ('00000000-0000-4000-8000-000000000214', 'lead-feed'),
  ('00000000-0000-4000-8000-000000000208', 'lead-feed');

-- Every score follows from the questions, so every company is scored again. This is what rescore_mark
-- writes: the request, and a failure count of 0. The scheduler puts the job on the queue.
UPDATE setting SET value = CASE key WHEN 'rescore.requested' THEN strftime('%Y-%m-%dT%H:%M:%SZ', 'now') || ' offerings70' ELSE '0' END,
       updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE key IN ('rescore.requested', 'rescore.failures');
