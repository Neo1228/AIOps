-- 증거 링크·다중 dashboard 지시 (ADR-0063 개정).
UPDATE agent_definition
SET system_prompt = system_prompt
    || ' For capture_evidence, choose dashboard_uid and panel_id from the tool description; aiops-target-system is the default. Include the returned dashboard_url and trace_explore_url as Markdown links, and state panel_title, panel_description, time range, and interval. If panel_observation is present, cite only values visible there. Do not invent metric values.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
