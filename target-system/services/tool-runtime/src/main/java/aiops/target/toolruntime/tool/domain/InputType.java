package aiops.target.toolruntime.tool.domain;

/** 툴 입력 속성의 JSON Schema 타입. 현재 툴에 필요한 타입만 보유. */
public enum InputType {
    STRING("string"),
    INTEGER("integer");

    private final String jsonSchemaType;

    InputType(String jsonSchemaType) {
        this.jsonSchemaType = jsonSchemaType;
    }

    /** JSON Schema {@code type} 키워드 값. */
    public String jsonSchemaType() {
        return jsonSchemaType;
    }
}
