import fs from "node:fs/promises";
import path from "node:path";
import {
  createReadToolDefinition, createWriteToolDefinition, createEditToolDefinition,
  createLsToolDefinition, createFindToolDefinition, createGrepToolDefinition,
} from "@earendil-works/pi-coding-agent";

const hidden = name => /^(\.git|\.wf-composer|\.env(?:\..*)?|node_modules|composer-data|\.venv|\.ssh|\.codex|\.pi)$/i.test(name);
const result = text => ({content:[{type:"text",text}],details:{}});
const denied = () => { throw new Error("Path outside permitted project files"); };

// Pi resolves absolute paths and ~. Check the resolved path at the filesystem operation.
export function projectTools(root, writable, diff, privateDir, artifacts = {}, recovering = false, checks = [], runCheck) {
  async function checked(file, creating = false) {
    const rel = path.relative(root, file);
    if (path.isAbsolute(rel) || rel === ".." || rel.startsWith(".." + path.sep)) denied();
    let current = root;
    for (const part of rel.split(path.sep).filter(Boolean)) {
      if (hidden(part) || /[:\x00-\x1f]|[. ]$/.test(part)) denied();
      current = path.join(current,part);
      if (path.relative(privateDir,current) === "") denied();
      const info = await fs.lstat(current).catch(error => {
        if (creating && error.code === "ENOENT") return null;
        throw error;
      });
      if (info && !info.isDirectory() && !(info.isFile() && info.nlink === 1)) denied();
      if (info && path.relative(current,await fs.realpath(current)) !== "") denied();
    }
    return current;
  }
  const read = {
    access: async file => fs.access(await checked(file)),
    readFile: async file => fs.readFile(await checked(file)),
  };
  const write = {
    writeFile: async (file,text) => fs.writeFile(await checked(file,true),text),
    mkdir: async dir => fs.mkdir(await checked(dir,true),{recursive:true}),
  };
  const list = {
    exists: async file => Boolean(await checked(file)),
    stat: async file => fs.stat(await checked(file)),
    readdir: async dir => (await fs.readdir(await checked(dir))).filter(name => !hidden(name)),
  };
  async function* walk(dir, base = dir) {
    for (const entry of await fs.readdir(await checked(dir),{withFileTypes:true})) {
      if (hidden(entry.name) || entry.isSymbolicLink()) continue;
      const file = path.join(dir,entry.name);
      if (path.relative(privateDir,file) === "") continue;
      if (entry.isDirectory()) yield* walk(file,base);
      else if (entry.isFile()) yield path.relative(base,file).split(path.sep).join("/");
    }
  }
  async function glob(pattern,dir,{limit}) {
    const files = [];
    for await (const name of walk(dir)) {
      if (path.matchesGlob(name,pattern) || path.matchesGlob(path.basename(name),pattern)) files.push(name);
      if (files.length >= Math.min(1000,limit)) break;
    }
    return files;
  }
  // Native grep delegates recursive traversal to an external binary. Use the same
  // checked walk as find so ignored directories and links stay out of search.
  const grep = createGrepToolDefinition(root);
  grep.description = "Search for literal text in files or directories. Returns file names, line numbers and matches. No regex.";
  grep.execute = async (_,args,signal) => {
    const dir = await checked(path.resolve(root,args.path || "."));
    const fold = text => args.ignoreCase ? text.toLowerCase() : text;
    const needle = fold(args.pattern), lines = [];
    const files = (await fs.stat(dir)).isDirectory() ? walk(dir) : [""];
    for await (const name of files) {
      signal?.throwIfAborted();
      if (args.glob && !path.matchesGlob(name,args.glob) && !path.matchesGlob(path.basename(name),args.glob)) continue;
      const file = path.resolve(dir,name);
      const info = await fs.lstat(file);
      if (info.nlink > 1 || info.size > 2*1024*1024) continue;
      const data = await read.readFile(file);
      if (data.includes(0)) continue;
      for (const [index,line] of data.toString().split(/\r?\n/).entries()) {
        if (fold(line).includes(needle)) lines.push(path.relative(root,file)+":"+(index+1)+":"+line.slice(0,400));
        if (lines.length >= Math.min(100,args.limit || 100)) return result(lines.join("\n"));
      }
    }
    return result(lines.join("\n") || "No matches");
  };
  const tools = [
    createReadToolDefinition(root,{operations:read}),
    createLsToolDefinition(root,{operations:list}),
    createFindToolDefinition(root,{operations:{exists:list.exists,glob}}), grep,
  ];
  if (writable) tools.push(createEditToolDefinition(root,{operations:{...read,...write}}),
    createWriteToolDefinition(root,{operations:recovering ? {...write,
      writeFile:async (file,text)=>fs.writeFile(await checked(file,true),text,{flag:"wx"}),
    } : write}));
  if (diff != null) tools.push({
    name:"project_diff", label:"Git diff", executionMode:"sequential", description:"View current project changes since the start of Build, including edits made in this turn.",
    parameters:{type:"object",properties:{}}, execute:async () => result((typeof diff === "function" ? await diff() : diff) || "No changes"),
  });
  if (writable && checks.length && runCheck) tools.push({
    name:"run_check", label:"Composer check", executionMode:"sequential",
    description:"Run a configured local Composer check on the current files. Use after editing. " +
      "Read failures and fix them. Verify runs independently. No shell, flags or external trials. " +
      "Report unavailable checks accurately. A pending Verify run alone does not block a completed implementation.",
    parameters:{type:"object",additionalProperties:false,required:["purpose"],properties:{
      purpose:{type:"string",enum:checks},
      project:{type:"string",description:"Exact project directory relative to workspace, e.g. . for root. Omit for a single project."},
      files:{type:"array",items:{type:"string"},maxItems:25,minItems:1,
        description:"Optional existing pytest or Ruff .py files relative to project. Omit for the configured suite."},
    }},
    execute:async (_id,args,signal)=>{
      signal?.throwIfAborted();
      return result(JSON.stringify(await runCheck(args)));
    },
  });
  const names = Object.keys(artifacts);
  if (names.length) tools.push({
    name:"read_artifact", label:"Artifact", description:"Read a saved phase output of this task and current Story.",
    parameters:{type:"object",properties:{name:{type:"string",enum:names},
      query:{type:"string",description:"Find matching lines instead of reading the full artifact"},
      offset:{type:"integer",minimum:1},limit:{type:"integer",minimum:1}},required:["name"]},
    execute:async (_,args) => {
      if (!Object.hasOwn(artifacts,args.name)) denied();
      const value=artifacts[args.name];
      if(!args.query && !args.offset && !args.limit)return result(value);
      const rows=value.split(/\r?\n/).map((text,i)=>[i+1,text]);
      const needle=args.query?.toLowerCase();
      return result(rows.filter(([i,text])=>i>=(args.offset||1) && (!needle || text.toLowerCase().includes(needle)))
        .slice(0,args.limit || 40).map(([i,text])=>i+": "+text).join("\n") || "No matches");
    },
  });
  return tools;
}
