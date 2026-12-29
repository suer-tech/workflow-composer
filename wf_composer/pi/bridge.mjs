import {createInterface} from "node:readline";
import fs from "node:fs/promises";
import path from "node:path";
import {ModelRuntime} from "@earendil-works/pi-coding-agent";
import {localError,diagnose,failure} from "./diagnostics.mjs";
import {runAgent,capabilities} from "./agent.mjs";

process.umask(0o077);
const emit = data => process.stdout.write(JSON.stringify(data)+"\n");
const home = process.argv[2];

async function handle({action,provider,...data}) {
  const offline = action==="preview" || action==="catalog";
  if (!offline) await fs.mkdir(home,{recursive:true,mode:0o700});
  const runtime = await ModelRuntime.create({
    credentials:offline ? {read:async()=>undefined,list:async()=>[]} : undefined,
    authPath:path.join(home,"auth.json"),modelsPath:null,
    modelsStorePath:path.join(home,"models-store.json"),allowModelNetwork:false,refreshOnCreate:!offline,
  });
  try {
    if (action === "preview") return await runAgent(runtime,home,{action,provider,...data},emit);
    if (action === "login") {
      const oauth = provider === "openai-codex";
      const signal = AbortSignal.timeout(180000);
      await runtime.login(provider,oauth ? "oauth" : "api_key",{
        signal,
        notify(event) {
          if (event.type === "auth_url" && new URL(event.url).origin === "https://auth.openai.com") emit({url:event.url});
        },
        async prompt(question) {
          if (!oauth && data.key) return data.key;
          if (question.type === "select") return "browser";
          if (question.type === "manual_code" && question.signal) {
            return new Promise((_,reject)=>{
              const fail=()=>reject(localError("cancelled"));
              signal.addEventListener("abort",fail,{once:true});
              question.signal.addEventListener("abort",fail,{once:true});
            });
          }
          throw localError("cancelled");
        },
      });
    } else if (action === "logout") {
      await runtime.logout(provider);
    } else if (action === "run") {
      if (!(await runtime.listCredentials()).some(c=>c.providerId===provider)) throw localError("auth");
      return await runAgent(runtime,home,{provider,...data},emit);
    }
    const models = {}, parameters = {};
    const providers = offline ? data.providers : (await runtime.listCredentials()).map(c=>c.providerId);
    for (const name of providers) {
      const entries = runtime.getModels(name);
      models[name] = entries.map(m=>m.id).sort();
      for (const m of entries) parameters["pi/"+name+"/"+m.id] = capabilities(m);
    }
    return {status:"ok",models,parameters};
  } finally {
    await runtime.settleCredentialWrites();
  }
}

try {
  const lines = createInterface({input:process.stdin, crlfDelay:Infinity});
  const input = lines[Symbol.asyncIterator]();
  try {
    const request = JSON.parse((await input.next()).value);
    let id = 0;
    const query = async (operation, args) => {
      const checkId = ++id;
      emit({checkId,operation,check:args});
      const reply = JSON.parse((await input.next()).value);
      if (reply.checkId !== checkId) throw new Error("Missing check result");
      return reply.result;
    };
    // Pi can request independent reads in parallel. Serialize the request/reply
    // pairs on this single stdin stream so a response cannot reach another tool.
    let pending = Promise.resolve();
    function ask(operation, args) {
      const current = pending.then(() => query(operation, args));
      pending = current.catch(() => {});
      return current;
    }
    request.runCheck = args => ask("check", args);
    if(request.storyTools?.length) request.storyQuery = (name,args) => ask("journal",{name,args});
    if(request.knowledge) request.readKnowledge = args => ask("knowledge",args);
    if(request.ocrTools?.length) request.readOcr = (name,args) => ask("ocr",{name,args});
    if (request.liveDiff) request.diff = async () => {
      const result = await ask("diff");
      if (typeof result?.diff !== "string") throw new Error("Cannot read current project diff");
      return result.diff;
    };
    emit(await handle(request));
  } finally {
    lines.close();
    process.stdin.destroy();
  }
} catch (e) {
  emit(failure(diagnose(e)));
  process.exitCode=1;
}
