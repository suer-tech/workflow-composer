// Retain prompt content only. Transport headers, credentials, model reasoning,
// signatures and binary data are not part of the text inspector.
function contentText(value) {
  if (typeof value === "string") return value;
  if (!Array.isArray(value)) return "";
  return value.map(part => {
    if (typeof part === "string") return part;
    if (!part || part.thought || /thinking|reasoning/.test(part.type)) return "";
    if (typeof part.text === "string") return part.text;
    if (part.type === "tool_result") return contentText(part.content);
    if (part.type === "tool_use") return JSON.stringify({name:part.name,input:part.input});
    if (part.functionCall || part.functionResponse) return JSON.stringify(part.functionCall || part.functionResponse);
    return "⟨Нетекстовое вложение⟩";
  }).filter(Boolean).join("\n");
}

export function requestRecorder(defaultTools=[]) {
  // A tool loop resends much of the same transcript. Keep each block once.
  const blocks = [], turns = [], ids = new Map();
  function capture(body) {
    const indices = [];
    function add(role, text) {
      if (!text) return;
      const key = role + "\n" + text;
      if (!ids.has(key)) {
        ids.set(key,blocks.length);
        blocks.push({role,text});
      }
      indices.push(ids.get(key));
    }
    const config = body.config ?? body.generation_config ?? {};
    const system = body.system ?? body.instructions ?? body.system_instruction ?? config.systemInstruction;
    add("system",contentText(system?.parts ?? system));
    const messages = body.messages ?? body.input ?? body.contents;
    if (typeof messages === "string") add("user",messages);
    if (Array.isArray(messages)) for (const m of messages) {
      if (m.type === "function_call") add("assistant",JSON.stringify({name:m.name,arguments:m.arguments}));
      else if (m.type === "function_call_output") add("tool",contentText(m.output));
      else if (m.type === "function_result") add("tool",contentText(m.result));
      else if (m.type === "user_input") add("user",contentText(m.content));
      else if (m.type === "model_output") add("assistant",contentText(m.content));
      else if (["user","assistant","model","tool","system","developer"].includes(m.role)) {
        const role = m.parts?.some(p=>p.functionResponse) ? "tool" : m.role === "model" ? "assistant" : m.role;
        // Anthropic wraps tool results in a user message.
        if (role === "user" && Array.isArray(m.content) && m.content.some(p=>p.type === "tool_result")) {
          for (const part of m.content) add(part.type === "tool_result" ? "tool" : "user",contentText([part]));
        } else add(role, contentText(m.content ?? m.parts));
        for (const call of m.tool_calls ?? m.toolCalls ?? []) add("assistant", JSON.stringify(call.function));
      }
    }
    if (!indices.length) return;
    const tools = body.tools ?? config.tools ?? body.request?.tools ?? body.tool_definitions;
    const definitions=Array.isArray(tools) ? tools : defaultTools;
    if(definitions.length){
      const schemas=JSON.stringify(definitions,(key,value)=>{
        if(/^(authorization|x-api-key|headers|access_token|password|apiKey|client_secret)$/i.test(key))return undefined;
        return typeof value==="string"?value.replace(/(Bearer\s+|sk-)[a-zA-Z0-9._-]{8,}/gi,"[redacted]"):value;
      },2);
      add("tools",schemas);
      if(!Array.isArray(tools))add("source","SDK tool definitions (provider schema unavailable)");
    }
    const params = {};
    for (const k of ["model","max_tokens","max_output_tokens","max_completion_tokens","maxTokens","temperature","top_p","tool_choice",
                     "parallel_tool_calls","text","response_format","reasoning_effort","stream","store"]) {
      if (body[k] !== undefined) params[k] = body[k];
    }
    for (const k of ["temperature","maxOutputTokens","max_output_tokens","tool_choice","toolConfig"]) {
      if (config[k] !== undefined) params[k] = config[k];
    }
    if (body.reasoning?.effort) params.reasoning_effort = body.reasoning.effort;
    if (Object.keys(params).length) add("parameters",JSON.stringify(params,null,2));
    turns.push(indices);
  }
  return {capture, snapshot:{blocks,turns}};
}
