import {setTimeout as sleep} from "node:timers/promises";

// Only closed sets and numbers may cross the bridge. Error messages, stack
// traces, headers and provider response bodies can contain secrets.
const labels = {
  websocket:"Соединение WebSocket прервано", network:"Сбой сети при обращении к модели",
  timeout:"Истекло время ожидания", cancelled:"Запрос отменён",
  auth:"Проверьте подключение и доступ к модели", rate_limit:"Достигнут лимит провайдера",
  unavailable:"Сервис провайдера временно недоступен", invalid:"Провайдер отклонил запрос",
  parameters:"Выбранная модель не поддерживает заданные параметры",
  empty:"Модель не вернула текст", incomplete:"Модель не завершила ответ",
  iterations:"Достигнут лимит обращений к модели Pi", context:"Превышено окно контекста",
  sdk:"Ошибка Pi SDK", session:"Не удалось открыть сессию Pi", model:"Модель Pi недоступна",
};
export function diagnose(value, turn=0, transport="auto") {
  const diagnostic=value?.diagnostics?.findLast(d=>d.type==="provider_transport_failure");
  const details=diagnostic?.details;
  const message=String(value?.errorMessage || value?.message || "");
  const http=Number(value?.status ?? value?.statusCode ?? message.match(/^(?:HTTP(?: error)?\s*)?([45]\d\d)\b/i)?.[1]);
  const code=String(value?.cause?.code || value?.code || "");
  const ws=/websocket/i.test(message) || (details && !details.fallbackTransport && details.eventsEmitted===true && details.configuredTransport!=="sse");
  const kind= value?.stopReason==="aborted" || /cancelled|aborted|callback/i.test(message) ? "cancelled" :
    /unsupported (thinking|tokens|temperature)/i.test(message) ? "parameters" :
    /context_length_exceeded|context window|context length/i.test(message) ? "context" :
    http===401 || http===403 || /disconnected|Unauthorized|invalid api key/i.test(message) ? "auth" :
    http===429 || /rate limit|usage limit/i.test(message) ? "rate_limit" :
    http===408 || /timeout|timed out|ETIMEDOUT/i.test(message+" "+code) ? "timeout" :
    [500,502,503,504].includes(http) ? "unavailable" :
    http>=400 && http<500 ? "invalid" : ws ? "websocket" :
    /ECONNRESET|ECONNREFUSED|EAI_AGAIN|ENETUNREACH|fetch failed|socket hang up|network error|connection error|UND_ERR_SOCKET|connection reset/i.test(message+" "+code) ? "network" :
    ["empty","incomplete","iterations","session","model"].includes(message) ? message : "sdk";
  const issue={kind,turn,transport:ws ? "websocket" : transport};
  if(diagnostic) issue.type="provider_transport_failure";
  if(Number.isInteger(http) && http>=400 && http<=599) issue.http=http;
  if(["before_message_stream_start","after_message_stream_start"].includes(details?.phase)) issue.phase=details.phase;
  if(Number.isSafeInteger(details?.requestBytes)) issue.requestBytes=details.requestBytes;
  if(Number.isSafeInteger(value?.durationMs)) issue.durationMs=value.durationMs;
  if(["error","aborted","toolUse"].includes(value?.stopReason)) issue.stopReason=value.stopReason;
  if(["ECONNRESET","ECONNREFUSED","EAI_AGAIN","ENETUNREACH","ETIMEDOUT"].includes(code)) issue.code=code;
  return issue;
}

export function failure(issue) {
  return {status:"failed", error:labels[issue.kind]+(issue.turn ? " · запрос №"+issue.turn : "")+".",diagnostic:issue};
}

// Retry only the current provider request. Prior tool results remain in the
// context. No partial tool calls are returned to the agent for execution.
export function resilientStream(stream,{params,provider,writable,onFailure,onAttempt,onProgress,wait=sleep}) {
  const codex=provider==="openai-codex";
  let transport=codex ? params.transport || "auto" : undefined;
  let remaining=writable ? 0 : (params.network_retries ?? 1);
  let turn=0;
  return async (model,context,options)=>{
    let attempt=0;
    for(;;) {
      onAttempt(++turn,transport);
      let result,exception;
      try {
        const response=await stream(model,context,{
          ...options, maxRetries:0,
          ...(transport ? {transport} : {}),
          ...(params.max_tokens ? {maxTokens:params.max_tokens} : {}),
          ...(params.temperature!=null ? {temperature:params.temperature} : {}),
        });
        // Composer consumes completed messages, never partial deltas. Drain
        // the stream so an interrupted prefix doesn't enter the next turn.
        for await (const event of response) {
          if(event.type==="error" || event.type==="done") break;
          if(event.type?.endsWith("_delta") && event.delta) onProgress?.();
        }
        result=await response.result();
      } catch(error) {exception=error;}
      if(exception || ["aborted","error"].includes(result?.stopReason)) {
        const issue=diagnose(exception || result,turn,transport);
        const temporary=["network","websocket","timeout","unavailable"].includes(issue.kind);
        const retry=temporary && remaining>0 && turn<(params.iterations ?? 60) && !options.signal?.aborted;
        if(retry) {
          remaining--;
          if(codex && issue.kind==="websocket" && transport==="auto") transport="sse";
          issue.retryDelayMs=1000 * 2**attempt++;
          issue.retryTransport=transport;
        }
        onFailure(issue,result);
        if(retry) {
          await wait(issue.retryDelayMs,undefined,{signal:options.signal});
          continue;
        }
        if(exception) throw exception;
      }
      const event=["error","aborted"].includes(result.stopReason) ?
        {type:"error",reason:result.stopReason,error:result} :
        {type:"done",reason:result.stopReason,message:result};
      return {result:async()=>result, async *[Symbol.asyncIterator]() {yield event;}};
    }
  };
}
