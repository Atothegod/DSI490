-- Run once as a database administrator. The app never creates roles. At every start
-- (migration 0002) it grants SELECT to the roles that exist:
--   pipeline_reader           views v1-v4 and case_events (no names or phone numbers)
--   pipeline_contacts_reader  pipeline_case_contacts only (names and phone numbers)
-- Other names can be set with PIPELINE_DB_ROLE and PIPELINE_CONTACTS_ROLE.
-- Set passwords outside version control, e.g. with \password pipeline_reader.
CREATE ROLE pipeline_reader LOGIN;
CREATE ROLE pipeline_contacts_reader LOGIN;
GRANT CONNECT ON DATABASE agentdb TO pipeline_reader, pipeline_contacts_reader;
