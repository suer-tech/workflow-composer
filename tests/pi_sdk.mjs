import {ModelRuntime} from '@earendil-works/pi-coding-agent';
import {requestRecorder} from './context.mjs';
import {diagnose, failure, resilientStream} from './diagnostics.mjs';
import {runAgent} from './agent.mjs';
import {createServer} from 'node:http';
import assert from 'node:assert/strict';

import fs from 'node:fs/promises';
import path from 'node:path';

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
assert.equal(diagnose({cause:{code:"ECONNRESET"}}).kind,"network");

async function simulate(queue,params={},writable=false) {
  const calls=[],errors=[],delays=[];
  const request={messages:[{role:"tool",text:"already read"}]};
  const stub=async (_,ctx,opts)=>{
    assert.equal(ctx,request);
    assert.equal(opts.maxRetries,0);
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
  const delta=next ? {role:'assistant',tool_calls:[{index:0,id:'test_'+seen.length,type:'function',function:{name:next[0],arguments:JSON.stringify(next[1])}}]} : {role:'assistant',content:'completed'};
  res.writeHead(200,{'Content-Type':'text/event-stream'});
  for (const choice of [{delta,finish_reason:null},{delta:{},finish_reason:next?'tool_calls':'stop'}]){
    res.write('data: '+JSON.stringify({id:'r',model:'test',object:'chat.completion.chunk',choices:[{index:0,...choice}],usage:{prompt_tokens:10,completion_tokens:1,total_tokens:11}})+'\n\n');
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
  const req={provider:'fixture',id:'test',workspace,prompt:'Build example',writable:true,diff:'diff fixture',artifacts:{"plan.md":"saved plan"}};
  expected.push(['write',{path:'test.txt',content:'hello'}],['read',{path:'test.txt'}],['edit',{path:'test.txt',edits:[{oldText:'hello',newText:'world'}]}],['write',{path:'../outside.txt',content:'never'}]);
  const parameters={max_tokens:512,temperature:0.25,iterations:5,disabled_tools:["ls"]};
  const rules = path.join(workspace,"AGENTS.md");
  const override = path.join(workspace,"AGENTS.override.md");
  await fs.writeFile(rules,"Fixture repo rule");
  await fs.writeFile(override,"Fixture override");
  const custom = await runAgent(runtime,home,{...req,parameters,action:"preview"},()=>{});
  assert.match(custom.system,/Fixture override/);
  assert.doesNotMatch(custom.system,/Fixture repo rule/);
  await fs.writeFile(override,"   ");
  const preview=await runAgent(runtime,home,{...req,parameters,action:"preview"},()=>{});
  assert.match(preview.system,/Workflow Composer saves/);
  assert.equal(preview.system.split("Fixture repo rule").length,2);
  assert.match(preview.system,/<project_context>/);
  assert.equal(seen.length,0);
  assert.equal(preview.context_window,64000);
  const updates=[];
  let snapshot;
  const out=await runAgent(runtime,home,{...req,parameters},e=>{ if(e.pi) snapshot=e.pi; if(e.context_usage) updates.push(e.context_usage); });
  assert.equal(snapshot.turns.length,seen.length);
  assert.equal(seen[0].temperature,0.25);
  assert.equal(seen[0].max_completion_tokens ?? seen[0].max_tokens,512);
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
  assert.ok(!readonly.definitions.some(t=>t.name==="run_check"));
  const off=await runAgent(runtime,home,{...req,...checks,parameters:{disabled_tools:["run_check"]},action:"preview"},()=>{});
  assert.ok(!off.definitions.some(t=>t.name==="run_check"));
  const reasoning = await runAgent(runtime,home,{...req,id:"reasoning",parameters:{thinking:"high"}},()=>{});
  assert.equal(reasoning.status,"ok");
  assert.equal(seen.at(-1).reasoning_effort,"high");
  const noTools=await runAgent(runtime,home,{...req,action:"preview",parameters:{disabled_tools:["read","ls","find","grep","write","edit","project_diff","read_artifact"]}},()=>{});
  assert.equal(noTools.definitions.length,0);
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
} finally {
  server.close();

}
