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
  length:"Pi получил незавершённый ответ модели (length). Исчерпан доступный объём ответа или контекста",
  iterations:"Достигнут лимит обращений к модели Pi", context:"Превышено окно контекста модели",
  sdk:"Ошибка Pi SDK", session:"Не удалось открыть сессию Pi", model:"Модель Pi недоступна",
};
export function localError(kind) {
  return Object.assign(new Error(kind), {composerKind:kind});
}

const networkCodes = new Set(["ECONNRESET","ECONNREFUSED","EAI_AGAIN","ENETUNREACH","UND_ERR_SOCKET",
  "ENOTFOUND","EPIPE","EHOSTUNREACH","ECONNABORTED"]);
const timeoutCodes = new Set(["ETIMEDOUT","UND_ERR_CONNECT_TIMEOUT","UND_ERR_HEADERS_TIMEOUT","UND_ERR_BODY_TIMEOUT"]);

function statusOf(value, response) {
  const status=value?.status ?? value?.statusCode ?? value?.response?.status ?? response?.status;
  if (status!=null) return Number(status);
  // Older session exports may only retain the leading three-digit HTTP status.
  const text=String(value?.errorMessage ?? value?.message ?? "").trimStart();
  return text[3]===" " || text[3]===":" ? Number(text.slice(0,3)) : NaN;
}

export function diagnose(value, turn=0, transport="auto", response) {
  const diagnostic=value?.diagnostics?.findLast(d=>d.type==="provider_transport_failure");
  const details=diagnostic?.details;
  const http=statusOf(value,response);
  const code=String(value?.cause?.code ?? value?.code ?? value?.error?.code ?? diagnostic?.error?.code ?? "");
  const ws=details && !details.fallbackTransport && details.configuredTransport!=="sse"
    && (details.eventsEmitted===true || details.configuredTransport==="websocket");
  const kind=Object.hasOwn(labels,value?.composerKind) ? value.composerKind :
    value?.stopReason==="aborted" || value?.name==="AbortError" || code==="ABORT_ERR" ? "cancelled" :
    ["unsupported_parameter","unsupported_value"].includes(code) ? "parameters" :
    code==="context_length_exceeded" ? "context" :
    http===401 || http===403 || code==="invalid_api_key" ? "auth" :
    http===429 || code==="rate_limit_exceeded" ? "rate_limit" :
    http===408 || timeoutCodes.has(code) || value?.name==="TimeoutError" ? "timeout" :
    [500,502,503,504].includes(http) ? "unavailable" :
    http>=400 && http<500 ? "invalid" : ws ? "websocket" :
    networkCodes.has(code) || (response?.sent && !response.received && !code) ? "network" : "sdk";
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
export function resilientStream(stream,{params,provider,writable,onFailure,onAttempt,onProgress,onPayload,onResult,wait=sleep}) {
  const codex=provider==="openai-codex";
  let transport=codex ? params.transport || "auto" : undefined;
  let remaining=writable ? 0 : (params.network_retries ?? 1);
  let turn=0;
  return async (model,context,options)=>{
    let attempt=0;
    for(;;) {
      onAttempt(++turn,transport);
      let result,exception,terminal;
      const attemptInfo={sent:false,received:false};
      try {
        const response=await stream(model,context,{
          ...options, maxRetries:0,
          async onPayload(payload,model) {
            attemptInfo.sent=true;
            const body=await options.onPayload?.(payload,model) ?? payload;
            onPayload?.(body);
            return body;
          },
          onResponse(response,model) {
            attemptInfo.received=true;
            attemptInfo.status=response?.status;
            return options.onResponse?.(response,model);
          },
          ...(transport ? {transport} : {}),
          ...(params.temperature!=null ? {temperature:params.temperature} : {}),
        });
        // Composer consumes completed messages, never partial deltas. Drain
        // the stream so an interrupted prefix doesn't enter the next turn.
        for await (const event of response) {
          if(event.type==="error" || event.type==="done") {
            terminal=event.message ?? event.error;
            break;
          }
          if(event.type?.endsWith("_delta") && event.delta) onProgress?.();
        }
        result=await response.result();
      } catch(error) {exception=error;}
      // SDK compaction calls streamFunction directly and emits no message_end.
      // Record each provider response exactly once, including failed attempts.
      onResult?.(result ?? terminal);
      if(exception || ["aborted","error"].includes(result?.stopReason)) {
        const issue=diagnose(exception || result,turn,transport,attemptInfo);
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
