-- assistant-basic에 외부 MCP 카탈로그 툴 허용 (ADR-0043). 외부 서버 미설정 시 ToolCatalog가 제외.
UPDATE agent_definition
SET allowed_tools = allowed_tools || ARRAY[
        'mcp_catalog_catalog_search',
        'mcp_catalog_service_status',
        'mcp_catalog_service_list',
        'mcp_catalog_service_history'
    ],
    system_prompt = system_prompt
        || ' Use mcp_catalog_* tools for service status, history, and catalog questions.'
WHERE agent_id = '00000000-0000-4000-8000-000000000101';
