# Model aliases

## Alias routing

Agents never reference provider model names directly. They use a model alias, and the llm-gateway routes the alias to a provider deployment.

| Alias | Upstream model | Typical use |
| --- | --- | --- |
| aiops-chat-small | qwen2.5:1.5b | default chat and tool calling |
| aiops-chat-large | qwen2.5:3b | longer answers and harder reasoning |

## Unknown aliases

A request with an alias that is not configured is rejected with HTTP 404 and error code MODEL_NOT_FOUND. Changing an alias mapping requires updating the gateway configuration; agent definitions keep the alias.

## Deterministic defaults

The provider applies temperature 0 and a fixed seed unless a request overrides them. Repeated requests with the same input therefore return the same output in most cases, which keeps experiment runs comparable.
