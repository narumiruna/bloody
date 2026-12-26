# Generate text from a Blood application

[`pkg/ai`](../pkg/ai) is a separate Blood library. It does not add commands to the CLI or give CodeMode scripts access to a model. On Linux, install curl 8.4 or later with HTTPS support at `/usr/bin/curl`. A workspace application can use this manifest:

```blood
Package {
    name: "chat"
    caps: [.Clock, .Process, .Random]
    deps: [Dep { name: "ai", caps: [.Clock, .Process, .Random] }]
}
```

Choose a provider with `ai.provider(id)`, list its models with `provider.models()`, then call `provider.model(id)`. The built-in [catalogs](../pkg/ai/models.blood) do not guarantee account access. The same ID can have different limits on each provider.

## OpenAI API key

Pass a literal key from your application's secret store. Requests go to the OpenAI Responses API and can incur charges.

```blood
pub fn ask_openai(key: str, prompt: str) -> ai.Completion
    needs { std.sys.Process, std.sys.Clock } fails { ai.Error } {
    let model = ai.provider("openai")?.model("gpt-4.1-mini")?
    let credential = ai.Credential.ApiKey { key: key.clone() }
    ai.complete(model, credential, [ai.Message { role: .User, content: prompt.clone() }])?
}
```

## Codex OAuth

Call `let login = ai.begin_login()?` with `std.sys.Random`. Open `login.url` in the user's browser. Your application must collect the full redirect URL at `http://localhost:1455/auth/callback` and pass it to `ai.finish_login(login, callback)?`. The library does not start a listener. Keep the returned credential for ChatGPT Codex requests.

```blood
pub fn ask_codex(credential: ai.Credential, prompt: str) -> ai.Completion
    needs { std.sys.Process, std.sys.Clock } fails { ai.Error } {
    let model = ai.provider("openai-codex")?.model("gpt-6.1-sol")?
    ai.complete(model, credential, [ai.Message { role: .User, content: prompt.clone() }])?
}
```

Both examples return `.text` and optional `.usage` after the response completes. Pass messages in conversation order, including earlier `.Assistant` replies. Codex sends `Follow the instructions in the conversation.` as its top-level instruction and keeps `.Developer` messages in order. It uses server-sent events internally. Model requests have a 600-second curl timeout and an 8 MiB limit each for the curl input and response body. The library does not follow redirects, retry, switch providers, or refresh automatically.

For a vision-capable model, attach one or more images to a user message in `ai.complete` or `ai.respond`. Supply encoded file bytes (`Vec<u8>`) in PNG, JPEG, WebP or non-animated GIF format. The library sends text first (omit it with `content: ""`), then images in order as base64 data URLs. The 8 MiB request limit includes that encoding and all conversation history. File paths in text are not read automatically.

```blood
let message = ai.Message {
    role: .User
    content: "What does this screenshot show?"
    images: [ai.Image { format: .Png, data: move png_bytes }]
}
```

**Protect credentials in your application.** Keep a separate record per provider. `ai.encode_credential` and `ai.decode_credential` handle one plaintext JSON record, not a file. OAuth `expires` is Unix time in milliseconds. When `credential.expired()` is true, call `ai.refresh(credential)?` and securely replace the old record with the returned one before the next request. Keep credentials, login state and callback URLs out of logs, scripts, worker messages and snapshots.

## Function calls

Use `ai.respond(model, credential, input, tools)` for one Responses request with tools. Each [`ai.Tool`](../pkg/ai/tools.blood) has a name, description, and ordered list of required parameter names. Arguments form a flat object. Each parameter is a string by default. For example:

```blood
let tools = [ai.Tool { name: "read", description: "Read a project file", parameters: ["path"] }]
let input: Vec<ai.Item> = [.Message(ai.Message { role: .User, content: "Read README.md" })]
let reply = ai.respond(model, credential, input, tools)?
```

Use the same `ai.ToolMode` in `ai.fits(model, input, tools, effort, mode)` and `ai.respond(model, credential, input, tools, fit_history, effort, mode)`. This replaces the trailing `disable_tools` and `multiple_calls` flags:

| Previous flags | Mode | Request |
| --- | --- | --- |
| Both omitted or `false, false` | `.Single` (default) | Request at most one tool call. |
| `false, true` | `.Parallel` | Allow multiple tool calls. |
| `true` with either value of the second flag | `.Disabled` | Keep tool definitions, prohibit calls and require the full history. |

For a local size check, use `ai.check_fit(model, input, tools, effort, mode)?`. It checks the full input without trimming or sending a request. Unlike the boolean `ai.fits`, it distinguishes `.RequestTooLarge` from errors such as `.InvalidImage` and `.InvalidResponse`. It uses the transport serializer and reserves 16 KiB for the URL and headers. Pass `.Some(credential)` as the last argument to account for larger headers. This check does not verify access, refresh credentials, or check the model's token window. The transport still checks the actual authenticated curl configuration before dispatch.

For incremental text on either provider, use `ai.respond_stream(model, credential, input, tools, effort, multiple_calls) { delta => … }`. The callback receives provisional text fragments, not tool arguments. Replace the preview with the returned `Completion.text` rather than appending it. Only the successful return value contains verified calls and usage.

For more detail on a failed stream, use `ai.respond_stream_detailed` with the same arguments. It fails with `ai.StreamFailure` instead of `ai.Error`. The `error` field holds the original error. The optional `issue` field identifies a validation step, such as `.ToolCall`, `.Usage` or `.UnexpectedEnd`, without exposing the response body. If the transfer fails after a refusal or an explicit incomplete response, `error` keeps the transfer failure and `issue` records `.Refusal` or `.ProviderIncomplete`.

For text placement failures, `ai.respond_stream_with_diagnostics` takes the same arguments and fails with `ai.StreamDiagnostic`. It preserves `error` and `issue` and adds an optional `position_reason` for `.TextPosition`: `.InvalidField`, `.NoUniqueMessage`, `.UnknownItem`, `.ItemConflict` or `.ContentOutOfRange`. All three functions send at most one request. The [bd retry policy](bd.md#model-request-retries) is separate from the library.

For `.ContentOutOfRange`, the optional `StreamDiagnostic.text_range` contains an `ai.TextRange`. Its `event` and `check` identify where validation failed. The zero-based `output_index` and `content_index` refer to the rejected position, not the next cursor position. Each source (`output_source`, `content_source`) is `.Explicit` or `.Inferred`. For a deferred check these are the annotation's original sources. If the parser knows the message size, `part_count` gives the number of parts and `sealed_by` identifies the first event that established it. Neither is inferred from a partial stream. See the [debug example and check names](bd.md#debug-logging).

A text event's explicit output index must agree with its item ID and type. Without an index, a known ID identifies the message. If both fields are absent, the parser uses the only open message, excluding reasoning, calls and completed messages. It rejects ambiguous positions and invalid fields rather than guessing. Text deltas can still start a stream without any item events. An annotation must refer to a part that exists when the message is complete.

When `response.output_item.added` introduces a message with `status: "completed"` and `content: []`, the parser keeps it open for the first part. A later item snapshot or the final response must confirm the message before the parser returns text or tool calls. A completed message with content still fixes the part count immediately.

If a text position or snapshot fails validation, the parser publishes no further text and cannot return a successful completion. It still checks the rejected event and later events for a provider stop, so callers can avoid retrying a refusal or cancellation.

For a JSON boolean or a restricted set of strings, include the parameter name in `parameters` and specify its type in `types`:

```blood
let tool = ai.Tool { name: "choose", description: "Choose a size", parameters: ["size", "apply"] }
tool.types.insert("size", .StringEnum(["small", "large"]))
tool.types.insert("apply", .Boolean)
```

`ai.validate_call` returns a string map. For a boolean parameter, it accepts only JSON `true` or `false` (not quoted strings) and returns the corresponding text `"true"` or `"false"`.

A reply can contain text, calls, or both. Keep assistant text in the history and append each `.Call` with one matching `.Output { call_id, output }` or `.ImageOutput { call_id, output, image }`. Before dispatch, use `ai.validate_call(tools, call)` to check the name, argument types, and exact keys. Return a tool error for invalid arguments or a denied call. The library does not execute tools. See [the agent loop](../pkg/agent/loop.blood) and [the coding tools](../pkg/coding-agent/tools.blood).
