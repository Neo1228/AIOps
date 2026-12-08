package aiops.target.toolruntime.tool.domain;

/** 툴 입력 속성의 JSON Schema 타입. 로컬 툴과 외부 MCP 툴의 공통 부분집합. */
public enum InputType {
    STRING("string"),
    INTEGER("integer"),
    NUMBER("number"),
    BOOLEAN("boolean"),
    ARRAY("array"),
    OBJECT("object");

    private final String jsonSchemaType;

    InputType(String jsonSchemaType) {
        this.jsonSchemaType = jsonSchemaType;
    }

    /** JSON Schema {@code type} 키워드 값. */
    public String jsonSchemaType() {
        return jsonSchemaType;
    }
}
