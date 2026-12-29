import {ModelRuntime} from '@earendil-works/pi-coding-agent';
import {requestRecorder} from './context.mjs';
import {diagnose, failure, resilientStream} from './diagnostics.mjs';
import {runAgent,capabilities} from './agent.mjs';
import {projectTools} from './tools.mjs';
import {createServer} from 'node:http';
import assert from 'node:assert/strict';

import fs from 'node:fs/promises';
import path from 'node:path';

// On a large single-line Verify report even a request for one line used to
// add the entire stdout twice. Every page remains reachable by its cursor.
{
  const log = "A".repeat(8191)+"🟢"+"X".repeat(2118111)+"Vision failed"+"B".repeat(12000);
  const local = projectTools(".",false,log,".",{"verify.json":log});
  const read = async (tool,args) => {
    const reply=await local.find(t=>t.name===tool).execute("page",args);
    return JSON.parse(reply.content[0].text);
  };
  const page=await read("read_artifact",{name:"verify.json",offset:1,limit:1});
  assert.equal(page.next_start,8191);
  assert.equal(page.text,log.slice(0,page.next_start));
  assert.equal(page.text,(await read("project_diff",{})).text);
  const match=await read("read_artifact",{name:"verify.json",query:"vision failed"});
  assert.ok(match.text.includes("Vision failed"));
  assert.ok(match.next_start>2100000 && match.text.length<10000);
  let rebuilt="",start=0;
  while(start!==null) {
    const part=await read("read_artifact",{name:"verify.json",start});
    assert.ok(part.text.length && part.text.length<=8192);
    rebuilt+=part.text;
    start=part.next_start;
  }
  assert.equal(rebuilt,log);
}
const recorder=requestRecorder();
recorder.capture({input:[{role:"developer",content:[{type:"input_text",text:"Pi"}]},
  {type:"reasoning",text:"private"}, {role:"user",content:"Task"}]});
recorder.capture({config:{systemInstruction:"Pi",tools:[{name:"read"}]},contents:[{role:"user",parts:[{text:"Task"}]}]});
recorder.capture({system_instruction:"Pi",input:[{type:"user_input",content:"Task"},{type:"function_result",result:"result"}]});
recorder.capture({system:[{text:"Pi"}],messages:[{role:"user",content:[{type:"tool_result",content:"result"}]}]});
const roles=recorder.snapshot.turns.map(ids=>ids.map(i=>recorder.snapshot.blocks[i].role));
assert.deepEqual(roles,[["developer","user"],["system","user","tools"],["system","user","tool"],["system","tool"]]);
assert.equal(recorder.snapshot.blocks.length,5);
assert.ok(!JSON.stringify(recorder.snapshot).includes("private"));

const broken = {
  stopReason:"error",errorMessage:"WebSocket error",
  diagnostics:[{type:"provider_transport_failure",error:{stack:"secret"},details:{
    configuredTransport:"auto",eventsEmitted:true,phase:"after_message_stream_start",requestBytes:169535,token:"secret"}}],
};
assert.ok(!JSON.stringify(failure(diagnose(broken,4))).includes("secret"));
assert.equal(diagnose(new Error("401 invalid bearer secret")).kind,"auth");
assert.equal(diagnose({statusCode:429,message:"secret"}).kind,"rate_limit");
assert.equal(diagnose({status:429,message:"request cancelled, invalid key"}).kind,"rate_limit");
assert.equal(diagnose({message:"cancelled timeout disconnected"}).kind,"sdk");
assert.equal(diagnose({message:"текст",code:"context_length_exceeded"}).kind,"context");
assert.equal(diagnose({errorMessage:"неизвестно",diagnostics:broken.diagnostics}).kind,"websocket");
assert.equal(diagnose({cause:{code:"ECONNRESET"}}).kind,"network");

async function simulate(queue,params={},writable=false) {
  const calls=[],errors=[],delays=[];
  const request={messages:[{role:"tool",text:"already read"}]};
  const stub=async (_,ctx,opts)=>{
    assert.equal(ctx,request);
    assert.equal(opts.maxRetries,0);
    assert.equal(opts.maxTokens,undefined);
    calls.push(opts.transport);
    const value=queue.shift();
    return {result:async()=>value, async *[Symbol.asyncIterator](){
      yield {type:"start"};yield {type:"text_delta",delta:"partial"};
      yield {type:value.stopReason==="error" ? "error":"done"};
    }};
  };
  const send=resilientStream(stub,{provider:"openai-codex",params,writable,onAttempt(){},
    onFailure:issue=>errors.push(issue),wait:async ms=>delays.push(ms)});
  const delivered=[];
  while(queue.length) {
    const reply=await send({},request,{});
    for await(const event of reply) delivered.push(event.type);
    if((await reply.result()).stopReason==="error") break;
  }
  return {calls,errors,delays,delivered};
}
const good={stopReason:"stop"};
await simulate([good],{max_tokens:512});
const resumed=await simulate([{stopReason:"toolUse"},broken,good,broken,good]);
assert.deepEqual(resumed.calls,["auto","auto","sse","sse"]);
assert.deepEqual(resumed.delivered,["done","done","error"]);
assert.equal(resumed.errors[0].turn,2);
assert.equal(resumed.errors[0].phase,"after_message_stream_start");
assert.deepEqual(resumed.delays,[1000]);
assert.deepEqual((await simulate([broken,good],{},true)).calls,["auto"]);
assert.deepEqual((await simulate([broken,good],{network_retries:0})).calls,["auto"]);
assert.deepEqual((await simulate([broken,good],{iterations:1})).calls,["auto"]);
assert.deepEqual((await simulate([broken,broken,good],{network_retries:2})).delays,[1000,2000]);
assert.deepEqual((await simulate([{stopReason:"error",errorMessage:"401 invalid"},good])).calls,["auto"]);
assert.deepEqual((await simulate([good],{transport:"sse"})).calls,["sse"]);

const temp = process.argv[2];
const workspace=path.join(temp,'repo'), home=path.join(temp,'private');
await Promise.all([workspace,home].map(p=>fs.mkdir(p)));
const expected = [], seen = [];
const server = createServer(async (req, res) => {
  let data = '';
  for await (const chunk of req) data+=chunk;
  const body=JSON.parse(data);
  seen.push(body);
  const next=expected.shift();
  if(next==="network") { req.socket.destroy();return; }
  if(next==="auth") {
    res.writeHead(401,{"Content-Type":"application/json"});
    res.end(JSON.stringify({error:{message:"Unauthorized example-sensitive-value"}}));
    return;
  }
  const tool=Array.isArray(next);
  const usage={prompt_tokens:next?.input ?? 10, completion_tokens:next?.output ?? 1};
  usage.total_tokens=usage.prompt_tokens+usage.completion_tokens;
  if(next?.cached) usage.prompt_tokens_details={cached_tokens:next.cached};
  const delta=tool ? {role:'assistant',tool_calls:[{index:0,id:'test_'+seen.length,type:'function',function:{name:next[0],arguments:JSON.stringify(next[1])}}]} : {role:'assistant',content:next?.content ?? 'completed'};
  res.writeHead(200,{'Content-Type':'text/event-stream'});
  for (const choice of [{delta,finish_reason:null},{delta:{},finish_reason:tool?'tool_calls':next?.reason ?? 'stop'}]){
    res.write('data: '+JSON.stringify({id:'r',model:'test',object:'chat.completion.chunk',choices:[{index:0,...choice}],usage})+'\n\n');
  }
  res.end('data: [DONE]\n\n');
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
try {
  const runtime=await ModelRuntime.create({authPath:path.join(home,'auth.json'),modelsPath:null,modelsStorePath:path.join(home,'models.json'),refreshOnCreate:false});
  runtime.registerProvider('fixture',{
    baseUrl:'http://127.0.0.1:'+server.address().port+'/v1', api:'openai-completions',apiKey:'local-test',
    models:['test','reasoning'].map(id=>({id,name:id,reasoning:id==='reasoning',input:['text'],contextWindow:64000,maxTokens:4096,cost:{input:0,output:0,cacheRead:0,cacheWrite:0}}))
  });
  await runtime.setRuntimeApiKey('fixture','local-test');
  assert.ok(!Object.hasOwn(capabilities(runtime.getModel("fixture","test")), "max_tokens"));
  const req={provider:'fixture',id:'test',workspace,prompt:'Build example',writable:true,diff:'diff fixture',artifacts:{"plan.md":"saved plan"}};
  expected.push(['write',{path:'test.txt',content:'hello'}],['read',{path:'test.txt'}],['edit',{path:'test.txt',edits:[{oldText:'hello',newText:'world'}]}],['write',{path:'../outside.txt',content:'never'}]);
  const parameters={max_tokens:512,temperature:0.25,iterations:5,disabled_tools:["ls"]};
  const rules = path.join(workspace,"AGENTS.md");
  const override = path.join(workspace,"AGENTS.override.md");
  await fs.writeFile(rules,"Fixture repo rule");
  await fs.writeFile(override,"Fixture override");
  const custom = await runAgent(runtime,home,{...req,parameters:{...parameters,max_tokens:999999},action:"preview"},()=>{});
  assert.match(custom.system,/Fixture override/);
  assert.doesNotMatch(custom.system,/Fixture repo rule/);
  await fs.writeFile(override,"   ");
  const preview=await runAgent(runtime,home,{...req,parameters,action:"preview"},()=>{});
  assert.match(preview.system,/Workflow Composer saves/);
  assert.equal(preview.system.split("Fixture repo rule").length,2);
  assert.match(preview.system,/<project_context>/);
  assert.equal(seen.length,0);
  assert.equal(preview.context_window,64000);
  assert.ok(preview.system.includes("After compaction") && !preview.system.includes("story_read"));
  const withJournal=await runAgent(runtime,home,{...req,action:"preview",storyTools:["story_overview","story_read"],
    parameters:{disabled_tools:["read_artifact"]}},()=>{});
  assert.ok(withJournal.system.includes("story_overview, story_read"));
  const updates=[];
  let snapshot;
  const out=await runAgent(runtime,home,{...req,parameters},e=>{ if(e.pi) snapshot=e.pi; if(e.context_usage) updates.push(e.context_usage); });
  assert.equal(snapshot.turns.length,seen.length);
  assert.equal(seen[0].temperature,0.25);
  // Pi itself supplies the model's limit. An old workflow's 512-token cap must not override it.
  assert.equal(seen[0].max_completion_tokens ?? seen[0].max_tokens,4096);
  assert.ok(!seen[0].tools.some(t=>t.function.name==="ls"));
  const first=snapshot.turns[0].map(i=>snapshot.blocks[i]);
  assert.equal(first[0].text,seen[0].messages[0].content);
  assert.equal(first[0].text,preview.system);
  const last=snapshot.turns.at(-1).map(i=>snapshot.blocks[i]);
  assert.equal(last.filter(m=>m.role==="tool").at(-1).text,seen.at(-1).messages.at(-1).content);
  assert.equal(first.find(m=>m.role==="user").text,req.prompt);
  assert.deepEqual(JSON.parse(first.find(m=>m.role==="tools").text),seen[0].tools);
  assert.ok(!JSON.stringify(snapshot).includes("local-test"));
  assert.equal(out.status,"ok");
  assert.equal(snapshot.context_window,64000);
  assert.equal(snapshot.usage.length,seen.length);
  assert.equal(updates.length,seen.length);
  for(const counts of snapshot.usage) assert.deepEqual(counts,{input_tokens:10,cached_input_tokens:0,output_tokens:1});
  assert.equal(out.input_tokens,seen.length*10);
  assert.equal(updates.at(-1).total.input_tokens,out.input_tokens);
  assert.match(seen.at(-1).messages.at(-1).content,/outside permitted/);
  assert.equal(await fs.readFile(path.join(workspace,'test.txt'),'utf8'),'world');
  await assert.rejects(fs.access(path.join(temp,'outside.txt')));
  expected.push(['find',{pattern:'*.txt'}],['grep',{pattern:'world'}],['project_diff',{}],['read_artifact',{name:'plan.md'}]);
  const out2=await runAgent(runtime,home,{...req,prompt:'Review',writable:false,session_id:out.session_id},()=>{});
  assert.ok(seen.at(-1).messages.some(m=>m.role==="user" && (m.content===req.prompt ||
    (Array.isArray(m.content) && m.content.some(block=>block.type==="text" && block.text===req.prompt)))));
  await fs.writeFile(path.join(temp,"resumed-session.txt"),out.session_id);
  const results=seen.at(-1).messages.filter(m=>m.role==='tool').map(m=>m.content);
  assert.ok(results.includes('saved plan'));
  assert.ok(results.includes('diff fixture'));
  assert.ok(results.includes('test.txt:1:world'));
  assert.equal(out2.session_id,out.session_id);
  assert.deepEqual(seen.at(-1).tools.map(t=>t.function.name).sort(),['find','grep','ls','project_diff','read','read_artifact']);

  const verify={...req,writable:false,prompt:"Verify",artifacts:{"verify/test.log":"test details"}};
  expected.push(["read_artifact",{name:"verify/test.log"}],{content:"previous classification"});
  const initial=await runAgent(runtime,home,verify,()=>{});
  assert.notEqual(initial.session_id,out.session_id);
  assert.equal(initial.text,"previous classification");
  assert.equal(seen.at(-1).messages.at(-1).content,"test details");
  const followup={...verify,session_id:initial.session_id,prompt:"Decide route"};
  for(const [reason,content,kind] of [["length","","length"],["length","partial","length"],["stop"," ","empty"]]) {
    expected.push({reason,content});
    const failed=await runAgent(runtime,home,followup,e=>{if(e.pi) snapshot=e.pi;});
    assert.equal(failed.status,"failed");
    assert.equal(failed.text,undefined);
    assert.equal(failed.session_id,initial.session_id);
    assert.equal(failed.diagnostic.kind,kind);
    assert.equal(snapshot.diagnostics.at(-1).kind,kind);
    assert.equal(failed.input_tokens,10);
  }
  expected.push({content:"current decision"});
  const current=await runAgent(runtime,home,followup,()=>{});
  assert.equal(current.text,"current decision");

  // Exercise the SDK's actual tool dispatch and the messages returned to the
  // next provider request. An archived artifact must not shadow the current one.
  {
    const storyTools=["story_overview","story_search","story_read","story_note"];
    const calls=[
      ["story_overview",{phase:"plan",section:"artifacts",limit:2}],
      ["story_search",{query:"regression",attempt_id:"plan-v1"}],
      ["story_read",{id:"finding-1",offset:0,limit:64}],
      ["story_note",{title:"Review",text:"Retain regression coverage for finding-1."}],
      ["read_artifact",{name:"plan.md",attempt_id:"plan-v1",version:1,start:5,limit:16}],
      ["read_artifact",{name:"plan.md"}],
    ];
    const results=[
      {attempt_id:"plan-v1",name:"plan.md",version:1},
      {items:[{id:"finding-1"}]},
      {text:"missing regression coverage"},
      {id:"note-1",saved:true},
      {text:"old plan excerpt",next_offset:21},
    ];
    const queries=[],tools=[],firstRequest=seen.length;
    expected.push(...structuredClone(calls),{content:"reviewed both versions"});
    const story=await runAgent(runtime,home,{
      ...req,prompt:"Review Story evidence",writable:false,storyTools,
      storyQuery:async(name,args)=>{
        queries.push([name,args]);
        return results[queries.length-1];
      },
    },event=>{if(event.tool && event.duration==null) tools.push(event.tool);});
    assert.equal(story.text,"reviewed both versions");
    const requests=seen.slice(firstRequest);
    assert.equal(requests.length,calls.length+1);
    const names=requests[0].tools.map(t=>t.function.name);
    assert.ok([...storyTools,"read_artifact"].every(name=>names.includes(name)));
    assert.deepEqual(tools,calls.map(([name])=>name));
    assert.deepEqual(queries,[...calls.slice(0,4),
      ["story_read",{name:"plan.md",attempt_id:"plan-v1",version:1,offset:5,limit:16}]]);
    assert.deepEqual(requests.slice(1,-1).map(body=>JSON.parse(body.messages.at(-1).content)),[...results.slice(0,-1),{...results.at(-1),next_start:21}]);
    assert.equal(requests.at(-1).messages.at(-1).content,"saved plan");
  }

  expected.push(["project_diff",{}],["write",{path:"fresh.txt",content:"new file"}],["project_diff",{}]);
  let reads=0;
  const live=await runAgent(runtime,home,{...req,diff:async()=>{
    reads++;
    return fs.readFile(path.join(workspace,"fresh.txt"),"utf8").catch(()=>"");
  }},()=>{});
  assert.equal(live.status,"ok");
  assert.equal(reads,2);
  assert.equal(seen.at(-1).messages.at(-1).content,"new file");
  const checks={checks:["test","lint"],runCheck:async args=>({status:"passed",purpose:args.purpose})};
  expected.push(["run_check",{purpose:"test"}]);
  const checked=await runAgent(runtime,home,{...req,...checks},()=>{});
  assert.equal(checked.status,"ok");
  assert.match(seen.at(-1).messages.at(-1).content,/passed/);
  const readonly=await runAgent(runtime,home,{...req,...checks,writable:false,action:"preview"},()=>{});
  assert.ok(readonly.definitions.some(t=>t.name==="run_check"));
  assert.ok(!readonly.definitions.some(t=>t.name==="write"));
  expected.push(["edit",{path:"test.txt",edits:[{oldText:"world",newText:"review only"}]}],
    ["read",{path:"test.txt"}],["write",{path:"draft.txt",content:"only in memory"}],
    ["read",{path:"draft.txt"}],["run_check",{purpose:"lint"}]);
  const draft=await runAgent(runtime,home,{...req,...checks,writable:false,scratch:true},()=>{});
  assert.equal(draft.status,"ok");
  assert.match(JSON.stringify(seen.at(-1).messages),/review only/);
  assert.match(JSON.stringify(seen.at(-1).messages),/only in memory/);
  assert.equal(await fs.readFile(path.join(req.workspace,"test.txt"),"utf8"),"world");
  await assert.rejects(fs.stat(path.join(req.workspace,"draft.txt")), {code:"ENOENT"});
  const off=await runAgent(runtime,home,{...req,...checks,parameters:{disabled_tools:["run_check"]},action:"preview"},()=>{});
  assert.ok(!off.definitions.some(t=>t.name==="run_check"));
  const ocrTools=[{name:"get_trace",description:"Trace",parameters:{type:"object",properties:{page:{type:"integer"}},additionalProperties:false}}];
  expected.push(["get_trace",{page:1}]);
  const ocr=await runAgent(runtime,home,{...req,writable:false,ocrTools,readOcr:async(name,args)=>{
    assert.equal(name,"get_trace");
    assert.equal(args.page,1);
    return {events:["validation_result"]};
  }},()=>{});
  assert.equal(ocr.status,"ok");
  assert.match(seen.at(-1).messages.at(-1).content,/validation_result/);
  expected.push(["get_trace",{page:2}]);
  const research=await runAgent(runtime,home,{...req,writable:false,ocrTools,session_id:ocr.session_id,
    prompt:"Prepare context_pack.md",readOcr:async(name,args)=>{
      assert.equal(name,"get_trace");
      assert.equal(args.page,2);
      return {events:["previous_attempt"]};
    }},()=>{});
  assert.equal(research.status,"ok");
  assert.equal(research.session_id,ocr.session_id);
  const history=seen.at(-1).messages;
  assert.deepEqual(history.filter(m=>m.role==="user").map(m=>typeof m.content==="string" ?
    m.content : m.content.map(p=>p.text).join("")),[req.prompt,"Prepare context_pack.md"]);
  assert.match(JSON.stringify(history),/validation_result/);
  assert.match(history.at(-1).content,/previous_attempt/);
  const knowledge=await runAgent(runtime,home,{...req,action:"preview",writable:false,readKnowledge:async()=>({})},()=>{});
  assert.ok(knowledge.definitions.some(t=>t.name==="read_knowledge"));
  assert.ok(!preview.definitions.some(t=>t.name==="read_knowledge"));
  expected.push(["read_knowledge",{id:"*"}],["read_knowledge",{id:"sums"}]);
  const lookup=await runAgent(runtime,home,{...req,writable:false,readKnowledge:async args=>{
    if(args.id==="*") return {index:[{id:"sums",title:"Currency totals"}]};
    assert.equal(args.id,"sums");
    return {text:"Only add confirmed sums"};
  }},()=>{});
  assert.equal(lookup.status,"ok");
  assert.match(seen.at(-2).messages.at(-1).content,/Currency totals/);
  assert.doesNotMatch(JSON.stringify(seen.at(-2).messages),/Only add confirmed sums/);
  assert.match(seen.at(-1).messages.at(-1).content,/Only add confirmed sums/);
  const reasoning = await runAgent(runtime,home,{...req,id:"reasoning",parameters:{thinking:"high"}},()=>{});
  assert.equal(reasoning.status,"ok");
  assert.equal(seen.at(-1).reasoning_effort,"high");
  const noTools=await runAgent(runtime,home,{...req,action:"preview",parameters:{disabled_tools:["read","ls","find","grep","write","edit","project_diff","read_artifact"]}},()=>{});
  assert.equal(noTools.definitions.length,0);
  assert.ok(!noTools.system.includes("After compaction"));
  const count=seen.length;
  expected.push(["read",{path:"test.txt"}]);
  const limited=await runAgent(runtime,home,{...req,parameters:{iterations:1}},()=>{});
  assert.equal(limited.status,"failed");
  assert.equal(seen.length,count+1);

  const before=seen.length;
  expected.push(["read",{path:"test.txt"}],"network");
  const success=await runAgent(runtime,home,{...req,writable:false},e=>{ if(e.pi) snapshot=e.pi; });
  assert.equal(success.status,"ok",JSON.stringify(snapshot.diagnostics));
  assert.equal(seen.length,before+3);
  assert.deepEqual(seen.at(-1).messages,seen.at(-2).messages);
  assert.equal(snapshot.diagnostics[0].turn,2);
  assert.equal(snapshot.diagnostics[0].retryDelayMs,1000);
  assert.equal(success.input_tokens,20);

  expected.push(["read",{path:"test.txt"}],"auth");
  const rejected=await runAgent(runtime,home,{...req,writable:false},e=>{ if(e.pi) snapshot=e.pi; });
  assert.equal(rejected.status,"failed");
  assert.equal(rejected.input_tokens,10);
  assert.equal(rejected.diagnostic.kind,"auth");
  assert.ok(rejected.session_id);
  assert.ok(!JSON.stringify([rejected,snapshot]).includes("example-sensitive-value"));
  assert.equal(seen.length,before+5);

  // Pi compacts before the next request once the projected history exceeds
  // its threshold. Keep the new user assignment intact and summarize the prior turn.
  const recent="current assignment "+"x".repeat(90000);
  const seed=async(input=30000)=>{
    expected.push({content:"prior answer",input});
    return runAgent(runtime,home,{...req,prompt:"old fact: A=17",writable:false},()=>{});
  };
  const resume=async(initial,replies)=>{
    const calls=seen.length, events=[];
    expected.push(...replies);
    const reply=await runAgent(runtime,home,{...req,prompt:recent,session_id:initial.session_id,
      writable:false,parameters:{network_retries:0}},e=>events.push(e));
    const pi=events.find(e=>e.pi)?.pi;
    return {reply,pi,events,requests:seen.slice(calls)};
  };
  const summary={content:"Remember A=17 from the previous request",input:99,cached:23,output:7};
  const toolTurn=Object.assign(["read",{path:"test.txt"}],{input:50000});
  const compacted=await resume(await seed(),[toolTurn,summary,{content:"new answer"}]);
  assert.equal(compacted.reply.text,"new answer");
  assert.equal(compacted.requests.length,3);
  assert.ok(JSON.stringify(compacted.requests[1].messages).includes("old fact: A=17"));
  assert.ok(JSON.stringify(compacted.requests[1].messages).includes("preserve the current phase goal"));
  assert.ok(!JSON.stringify(compacted.requests[2].messages).includes("Additional focus:"));
  assert.ok(JSON.stringify(compacted.requests[2].messages).includes(summary.content));
  assert.ok(JSON.stringify(compacted.requests[2].messages).includes(recent));
  assert.equal(compacted.requests[2].messages.at(-1).content,"world");
  assert.equal(compacted.pi.turns.length,3);
  assert.ok(!compacted.pi.turns[1].some(id=>compacted.pi.blocks[id].role==="tools"));
  assert.equal(compacted.reply.input_tokens,50109);
  assert.equal(compacted.reply.cached_input_tokens,23);
  assert.equal(compacted.reply.output_tokens,9);
  assert.deepEqual(compacted.events.filter(e=>e.compaction).map(e=>e.compaction.status),["started","completed"]);
  const compact=compacted.pi.compactions[0];
  assert.equal(compact.reason,"threshold");
  assert.deepEqual(compact.turns,[2]);
  assert.deepEqual(compact.usage,{input_tokens:99,cached_input_tokens:23,output_tokens:7});
  assert.deepEqual(compacted.pi.usage[1],compact.usage);
  assert.ok(compact.tokens_before > compact.tokens_after);
  const accounted=compacted.events.filter(e=>e.context_usage).map(e=>e.context_usage);
  assert.equal(accounted[1].is_compaction,true);
  assert.equal(accounted.length,3);
  assert.equal(accounted[2].total.input_tokens,50109);
  assert.ok(!JSON.stringify(compact).includes("A=17"));

  // A length stop can require separate summaries of the history and the
  // interrupted turn before Pi retries that turn once.
  const overflow={content:"incomplete",reason:"length",input:51888};
  const prefix={content:"Current work: preserve the assignment",input:123,cached:11,output:4};
  const recovered=await resume(await seed(),[overflow,summary,prefix,{content:"recovered answer"}]);
  assert.equal(recovered.reply.text,"recovered answer");
  assert.equal(recovered.requests.length,4);
  assert.deepEqual(recovered.pi.compactions[0].turns,[2,3]);
  assert.equal(recovered.pi.compactions[0].reason,"overflow");
  assert.equal(recovered.pi.compactions[0].will_retry,true);
  assert.deepEqual(recovered.pi.compactions[0].usage,{input_tokens:222,cached_input_tokens:34,output_tokens:11});
  assert.ok(JSON.stringify(recovered.requests[3].messages).includes(summary.content));
  assert.ok(JSON.stringify(recovered.requests[3].messages).includes(prefix.content));
  assert.ok(JSON.stringify(recovered.requests[2].messages).includes("preserve the current phase goal"));
  assert.ok(!JSON.stringify(recovered.requests[3].messages).includes("incomplete"));
  assert.equal(recovered.reply.input_tokens,52120);
  assert.equal(recovered.reply.output_tokens,13);
  assert.equal(recovered.reply.cached_input_tokens,34);
  const file=path.join(home,"sessions",recovered.reply.session_id);
  const rows=(await fs.readFile(file,"utf8")).trim().split("\n").map(line=>JSON.parse(line));
  const entry=rows.find(row=>row.type==="compaction");
  assert.ok(entry.summary.includes(summary.content) && entry.summary.includes(prefix.content));
  assert.ok(rows.some(row=>row.message?.role==="user" && JSON.stringify(row.message).includes(recent)));
  assert.ok(!JSON.stringify(recovered.events.filter(e=>e.compaction)).includes(summary.content));

  for(const brokenSummary of [{content:" "},{content:"partial",reason:"length"},"auth"]) {
    const failed=await resume(await seed(),[overflow,summary,brokenSummary]);
    assert.equal(failed.reply.status,"failed");
    assert.equal(failed.reply.text,undefined);
    assert.equal(failed.pi.compactions[0].status,"failed");
    assert.equal(failed.pi.compactions[0].will_retry,false);
    assert.equal(failed.reply.input_tokens,51888+99+(brokenSummary==="auth"?0:10));
    assert.equal(failed.requests.length,3);
    assert.ok(!JSON.stringify(failed.events).includes("example-sensitive-value"));
    const file=path.join(home,"sessions",failed.reply.session_id);
    const history=(await fs.readFile(file,"utf8")).trim().split("\n").map(line=>JSON.parse(line));
    assert.ok(!history.some(row=>row.type==="compaction"));
    assert.ok(history.some(row=>row.message?.role==="user" && JSON.stringify(row.message).includes(recent)));
  }
  const settled=await resume(await seed(),[{content:"complete answer",input:50000},"auth"]);
  assert.equal(settled.reply.text,"complete answer");
  assert.equal(settled.pi.compactions[0].status,"failed");
  assert.equal(settled.reply.input_tokens,50000);
  assert.ok(!JSON.stringify(settled.events).includes("example-sensitive-value"));
  const exhausted=await resume(await seed(),[overflow,summary,prefix,overflow]);
  assert.equal(exhausted.requests.length,4);
  assert.equal(exhausted.reply.status,"failed");
  assert.equal(exhausted.reply.diagnostic.kind,"length");
  assert.equal(exhausted.reply.input_tokens,2*51888+222);
  assert.equal(exhausted.reply.output_tokens,13);
  assert.deepEqual(exhausted.pi.compactions.map(c=>c.status),["completed","failed"]);
  assert.deepEqual(exhausted.pi.compactions[1].turns,[]);
  assert.equal(expected.length,0);
} finally {
  server.close();

}
