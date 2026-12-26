from ufbx_validation.driver import Tool, Context, Stage, ToolOptions, ToolResult
import os
import json

class Blender(Tool):
    def __init__(self, config):
        self.exe = config["exe"]
        self.timeout = config.get("timeout", 300)
        self.script_path = os.path.join(os.path.dirname(__file__), "scripts", "script.py")

    async def run(self, ctx: Context, stage: Stage, opts: ToolOptions) -> ToolResult:
        config = {
            "steps": stage.steps,
            "result": f"{stage.name}.json",
        }

        argv = [
            "--background",
            "--factory-startup",
            "--python-exit-code", "1",
            "--python", self.script_path,
            "--", json.dumps(config),
        ]

        output = await ctx.spawn_process(self.exe, argv, cwd=opts.case_path, timeout=self.timeout)
        if output.timed_out:
            return output

        path = os.path.join(opts.case_path, config["result"])
        try:
            with open(path, encoding="utf-8") as f:
                output.data = json.load(f)
                output.success = output.success and output.data.get("success") is True
        except (OSError, ValueError) as e:
            output.success = False
            output.data = {"error": str(e)}

        return output

def create_tool(config):
    return Blender(config)
