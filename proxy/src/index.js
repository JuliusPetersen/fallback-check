// POST /v1/chat/completions in OpenAI format -> Workers AI.
// Lets the harness talk to the same API shape as Langdock's Completion API,
// so switching to Langdock is a base URL and a key.
const MODELS = {
  "gpt-oss-120b": "@cf/openai/gpt-oss-120b",
  "gpt-oss-20b": "@cf/openai/gpt-oss-20b",
  "llama-3.3-70b": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
};

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/v1/models") {
      return Response.json({ object: "list", data: Object.keys(MODELS).map((id) => ({ id, object: "model" })) });
    }
    if (request.method !== "POST" || url.pathname !== "/v1/chat/completions") {
      return Response.json({ error: { message: "POST /v1/chat/completions only" } }, { status: 404 });
    }
    let body;
    try {
      body = await request.json();
    } catch {
      return Response.json({ error: { message: "invalid JSON" } }, { status: 400 });
    }
    const model = MODELS[body.model];
    if (!model || !Array.isArray(body.messages)) {
      return Response.json({ error: { message: `unknown model or missing messages: ${body.model}` } }, { status: 400 });
    }
    const input = { messages: body.messages, max_tokens: body.max_completion_tokens || 1200 };
    if (typeof body.temperature === "number") input.temperature = body.temperature;
    if (model.includes("gpt-oss")) input.reasoning = { effort: body.reasoning_effort || "low" };
    try {
      const out = await env.AI.run(model, input);
      return Response.json(normalize(out, body.model));
    } catch (err) {
      return Response.json({ error: { message: String((err && err.message) || err) } }, { status: 502 });
    }
  },
};

// Workers AI returns either an OpenAI-style object or {response, usage}.
function normalize(out, model) {
  if (out && Array.isArray(out.choices)) return { ...out, model };
  if (out && Array.isArray(out.output)) {
    const msg = out.output.find((o) => o.type === "message");
    const text = msg ? msg.content.map((c) => c.text || "").join("") : "";
    return wrap(text, out.usage, model);
  }
  return wrap((out && out.response) || "", out && out.usage, model);
}

function wrap(text, usage, model) {
  const u = usage || {};
  return {
    object: "chat.completion",
    model,
    choices: [{ index: 0, message: { role: "assistant", content: text }, finish_reason: "stop" }],
    usage: {
      prompt_tokens: u.prompt_tokens ?? u.input_tokens ?? 0,
      completion_tokens: u.completion_tokens ?? u.output_tokens ?? 0,
    },
  };
}
