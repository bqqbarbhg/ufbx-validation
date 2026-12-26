from ufbx_validation.driver import Tool, Context, Stage, ToolOptions, ToolResult
import os
import json

class Blender(Tool):
    def __init__(self, config):
        super().__init__(config)
        self.exe = config["exe"]
        self.timeout = config.get("timeout", 300)
        self.script_path = os.path.join(os.path.dirname(__file__), "scripts", "script.py")

    async def run(self, ctx: Context, stage: Stage, opts: ToolOptions) -> ToolResult:
        steps = []
        for step in stage.steps:
            step = dict(step)
            if "input" in step and not os.path.isabs(step["input"]):
                step["input"] = os.path.join(opts.case_path, step["input"])
            if step["type"] == "export":
                step["output"] = os.path.join(opts.case_path, step["output"])
            elif step["type"] == "snapshot":
                step.setdefault("output", "snapshot.png")
            steps.append(step)

        config = {
            "steps": steps,
            "result": "result.json",
        }

        argv = [
            "--background",
            "--factory-startup",
            "--python-exit-code", "1",
            "--python", self.script_path,
            "--", json.dumps(config),
        ]

        output = await ctx.spawn_process(
            self.exe,
            argv,
            cwd=opts.stage_path,
            timeout=self.timeout,
            log_path=os.path.join(opts.stage_path, "log.txt"),
        )

        if output.timed_out:
            return output

        path = os.path.join(opts.stage_path, config["result"])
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
