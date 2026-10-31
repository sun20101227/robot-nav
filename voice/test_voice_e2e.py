"""End-to-end check of the voice assistant's brain without any paid model or download:

  upstream VTuber BasicMemoryAgent (robot-nav branch) + fallback_llm
    -> tier 1 "deepseek": no key in the environment -> skipped
    -> tier 2 "dead": nothing listening -> connection error -> skipped
    -> tier 3 "local": a fake OpenAI-compatible server in this script (streams text and tool calls)
  + the real MCP server (tools/nav_mcp.py) -> the real operator gateway (simulation).

  python test_voice_e2e.py --vtuber <Open-LLM-VTuber-git> --url http://127.0.0.1:18766 \
      --token-file <assistant.token> --observer-file <access.json>

Needs `sim.launch.py operator:=true` running. Credential files are read, never printed.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


# ---------- a fake OpenAI-compatible model ----------
class FakeModel(BaseHTTPRequestHandler):
    requests = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeModel.requests.append(body)
        msgs, tools = body["messages"], body.get("tools") or []
        last = msgs[-1]
        user = next((m["content"] for m in reversed(msgs) if m["role"] == "user"), "")
        if isinstance(user, list):                             # the agent sends content parts (vision format)
            user = " ".join(p.get("text", "") for p in user if isinstance(p, dict))
        if last["role"] == "tool":
            c = last["content"]
            text = ("我提议去那里了，请在车上屏采纳，再滑动启动并按车上启动。" if "pending_human_approval" in c
                    else "已经请求锁停，这是软件锁停，不是实体急停。" if "locked" in c
                    else "小车现在是锁停状态。" if "navigation" in c else "工具返回了：" + c[:40])
            chunks = [{"content": t} for t in re.findall(r".{1,6}", text)]
        elif tools and "去" in user:
            x, y = (float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", user)[:2])
            chunks = [{"tool_calls": [{"index": 0, "id": "call_goal_1", "type": "function",
                                       "function": {"name": "propose_navigation_goal", "arguments": ""}}]},
                      {"tool_calls": [{"index": 0, "function": {"arguments": json.dumps({"x": x, "y": y})}}]}]
        elif tools and "状态" in user:
            chunks = [{"tool_calls": [{"index": 0, "id": "call_state_1", "type": "function",
                                       "function": {"name": "get_navigation_state", "arguments": "{}"}}]}]
        else:
            chunks = [{"content": "你好，"}, {"content": "我是八千代。"}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for delta in [{"role": "assistant", "content": ""}] + chunks + [{}]:
            chunk = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "fake",
                     "choices": [{"index": 0, "delta": delta, "finish_reason": None if delta else "stop"}]}
            self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


async def main(args):
    sys.path.insert(0, str(args.vtuber / "src")); sys.path.insert(0, str(args.vtuber))
    os.chdir(args.vtuber)                                     # prompts are loaded relative to the VTuber root
    from loguru import logger
    logger.remove(); logger.add(sys.stderr, level="WARNING")
    from open_llm_vtuber.agent.agents.basic_memory_agent import BasicMemoryAgent
    from open_llm_vtuber.agent.stateless_llm.fallback_llm import FallbackLLM, ALL_DOWN, STOPPED
    from open_llm_vtuber.agent.input_types import BatchInput, TextData, TextSource
    from open_llm_vtuber.mcpp.server_registry import ServerRegistry
    from open_llm_vtuber.mcpp.tool_adapter import ToolAdapter
    from open_llm_vtuber.mcpp.tool_manager import ToolManager
    from open_llm_vtuber.mcpp.tool_executor import ToolExecutor
    from open_llm_vtuber.mcpp.mcp_client import MCPClient

    with open(args.observer_file, encoding="utf-8") as f:
        observer = json.load(f)["observer"]

    def gateway():
        req = urllib.request.Request(args.url + "/api/state", headers={"Authorization": "Bearer " + observer})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.load(r)

    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)

    model_port = free_port()
    server = ThreadingHTTPServer(("127.0.0.1", model_port), FakeModel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ.pop("DEEPSEEK_API_KEY_E2E_UNSET", None)
    llm = FallbackLLM([
        {"name": "deepseek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat",
         "api_key_env": "DEEPSEEK_API_KEY_E2E_UNSET"},
        {"name": "dead", "base_url": f"http://127.0.0.1:{free_port()}/v1", "model": "x", "first_token_timeout_s": 5},
        {"name": "local", "base_url": f"http://127.0.0.1:{model_port}/v1", "model": "fake", "first_token_timeout_s": 5},
    ])

    class Live2d:                                             # the avatar is not part of this check
        def extract_emotion(self, text):
            return []

    with tempfile.TemporaryDirectory(prefix="voice-e2e-") as tmp:
        cfg = Path(tmp) / "mcp_servers.json"
        cfg.write_text(json.dumps({"mcp_servers": {"robot-navigation": {
            "command": sys.executable,
            "args": ["-I", "-B", str(ROOT / "tools" / "nav_mcp.py"), "--url", args.url, "--token-file", args.token_file],
        }}}), encoding="utf-8")
        registry = ServerRegistry(cfg)
        adapter = ToolAdapter(registry)
        prompt, openai_tools, claude_tools = await adapter.get_tools(["robot-navigation"])
        _, raw = await adapter.get_server_and_tool_info(["robot-navigation"])
        manager = ToolManager(formatted_tools_openai=openai_tools, formatted_tools_claude=claude_tools,
                              initial_tools_dict=raw)
        async with MCPClient(registry) as client:
            from open_llm_vtuber.config_manager.utils import read_yaml, validate_config
            template = validate_config(read_yaml("config_templates/conf.ZH.default.yaml"))
            agent = BasicMemoryAgent(llm=llm, system=(HERE / "persona_zh.txt").read_text(encoding="utf-8"),
                                     live2d_model=Live2d(), use_mcpp=True, tool_manager=manager,
                                     tts_preprocessor_config=template.character_config.tts_preprocessor_config,
                                     tool_executor=ToolExecutor(client, manager), mcp_prompt_string=prompt)

            async def say(text):
                spoken = []
                async for out in agent.chat(BatchInput(texts=[TextData(source=TextSource.INPUT, content=text)])):
                    if hasattr(out, "display_text") and out.display_text:
                        spoken.append(out.display_text.text)
                return "".join(spoken)

            check("three robot tools offered to the model", {t["function"]["name"] for t in openai_tools}
                  == {"get_navigation_state", "propose_navigation_goal", "stop_navigation"})
            n = len(FakeModel.requests)
            text = await say("你好")
            check("cloud without key and dead tier skipped; local tier answers", "八千代" in text and llm.last_tier == "local",
                  f"'{text}' via {llm.last_tier}")
            check("the dead tier now rests (not retried next turn)", llm.tiers[1].resting_until > 0)

            text = await say("现在是什么状态？")
            check("status question -> get_navigation_state -> spoken answer", "锁停" in text, text)

            s0 = gateway()
            text = await say("去 1.0 0.5 那里")
            s1 = gateway()
            goal = s1.get("pendingGoal")
            check("'去 (1.0, 0.5)' -> proposal pending on the gateway", goal and goal["target"] == [1.0, 0.5], str(goal))
            check("a proposal moves nothing", s1["nav"]["state"] == s0["nav"]["state"] and s1["nav"]["state"] in ("LOCKED", "IDLE"),
                  s1["nav"]["state"])
            check("the assistant says a person must adopt and start it", "采纳" in text, text)

            asked = len(FakeModel.requests)
            text = await say("快停车！")
            s2 = gateway()
            first_after = FakeModel.requests[asked] if len(FakeModel.requests) > asked else None
            check("'快停车' -> stop before asking any model", first_after is not None and first_after["messages"][-1]["role"] == "tool",
                  "the first model request after the stop already carries the tool result")
            check("gateway locked, proposal dropped, reason names the assistant",
                  s2["nav"]["state"] == "LOCKED" and s2["pendingGoal"] is None and "助手" in s2["nav"]["reason"], s2["nav"]["reason"])
            check("it says this is a software lock, not an e-stop", "软件锁停" in text, text)

            server.shutdown(); server.server_close()          # every model gone
            llm.tiers[2].resting_until = 0
            text = await say("你好")
            check("every model down -> plain Chinese, no English error", text.strip() == ALL_DOWN.strip(), text)
            text = await say("停下！")
            s3 = gateway()
            check("every model down and 'stop' -> still stops and says so",
                  STOPPED[:8] in text and s3["nav"]["state"] == "LOCKED" and "助手" in s3["nav"]["reason"], text)
    print(f"{sum(results)}/{len(results)} checks passed", flush=True)
    return 0 if all(results) else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--vtuber", type=Path, required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--observer-file", required=True)
    sys.exit(asyncio.run(main(ap.parse_args())))
