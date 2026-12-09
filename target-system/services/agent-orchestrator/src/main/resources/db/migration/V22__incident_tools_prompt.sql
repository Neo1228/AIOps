-- Incident Intelligence 조회 도구 허용과 사용 지시 (ADR-0069). 인시던트 이력·자동 조치·사람 호출·자동화 KPI 질문용.
UPDATE agent_definition
SET allowed_tools = allowed_tools || ARRAY['incident_list', 'incident_detail', 'automation_kpi'],
    system_prompt = system_prompt
 || ' Incident history, auto-remediation, human-needed incidents and automation KPIs come from incident_list,'
 || ' incident_detail and automation_kpi. State the scope and window, quote their values, and answer with one'
 || ' short line per incident (id prefix, time, outcome, cause) without pasting URLs unless asked.'
 || ' For panel evidence of an incident, pass its capture_evidence_args to capture_evidence.'
WHERE name = 'assistant-basic';
