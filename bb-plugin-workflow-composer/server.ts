import { defineRpcContract, type BbPluginApi } from "@get-bb/plugin-sdk";
import { z } from "zod";
import { action, board, composer, project, projectId } from "./composer.ts";

export const rpcContract = defineRpcContract({
  factories: { input: z.null(), output: z.array(project) },
  board: {
    input: z.object({ id: projectId, since: z.string().regex(/^\d+$/).optional() }),
    output: board.nullable(),
  },
  control: {
    input: z.strictObject({ id: projectId, action, stamp: z.string().regex(/^\d+$/) }),
    output: board,
  },
});

export default async function plugin(bb: BbPluginApi) {
  const settings = bb.settings.define({
    port: { type: "number", label: "Локальный порт Workflow Composer", default: 8765 },
  });
  const api = composer((await settings.get()).port);
  bb.rpc.register(rpcContract, {
    factories: () => api.projects(),
    board: ({ id, since }) => api.read(id, since),
    control: ({ id, action, stamp }) => api.control(id, action, stamp),
  });
}
