"""make_vtuber_conf.py against the real VTuber templates (robot-nav branch). No model, no network.

  python test_make_vtuber_conf.py <Open-LLM-VTuber-git>     (with the VTuber environment's Python)
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
VTUBER = Path(sys.argv.pop(1) if len(sys.argv) > 1 else HERE.parent.parent / "Open-LLM-VTuber-git").resolve()
sys.path.insert(0, str(VTUBER / "src"))
sys.path.insert(0, str(HERE))

import make_vtuber_conf  # noqa: E402
from open_llm_vtuber.config_manager.utils import read_yaml, validate_config  # noqa: E402


class Generate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="vtuber-conf-")
        self.vt = Path(self.tmp.name)
        shutil.copytree(VTUBER / "config_templates", self.vt / "config_templates")
        (self.vt / "mcp_servers.json").write_text(json.dumps({"mcp_servers": {"time": {"command": "uvx", "args": []}}}))
        self.token = self.vt / "never-created" / "assistant.token"

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, **kw):
        args = dict(gateway="http://127.0.0.1:8766", token_file=self.token, python=Path(sys.executable),
                    allow_hardware=True, pc_ollama=None, board_ollama="http://127.0.0.1:11434/v1",
                    board_model="qwen2.5:1.5b", pc_model="qwen2.5:7b", tts="sherpa")
        args.update(kw)
        return make_vtuber_conf.build(self.vt, **args)

    def test_valid_for_the_vtuber_and_robot_specific(self):
        conf_path, _ = self.build(pc_ollama="http://192.168.1.20:11434/v1")
        cwd = os.getcwd(); os.chdir(VTUBER)
        try:
            conf = validate_config(read_yaml(str(conf_path)))
        finally:
            os.chdir(cwd)
        ch = conf.character_config
        basic = ch.agent_config.agent_settings.basic_memory_agent
        self.assertEqual((basic.llm_provider, basic.use_mcpp, basic.mcp_enabled_servers), ("fallback_llm", True, ["robot-navigation"]))
        tiers = ch.agent_config.llm_configs.fallback_llm.tiers
        self.assertEqual([t.name for t in tiers], ["deepseek", "pc", "robot"])
        self.assertEqual(tiers[0].api_key_env, "DEEPSEEK_API_KEY")
        self.assertIn("stop_navigation", ch.persona_prompt)
        self.assertEqual((ch.character_name, conf.system_config.host), ("八千代", "localhost"))
        self.assertEqual((ch.asr_config.asr_model, ch.tts_config.tts_model), ("sherpa_onnx_asr", "sherpa_onnx_tts"))
        text = conf_path.read_text(encoding="utf-8")
        self.assertIn("# 使用的 LLM 提供商", text, "template comments are kept")
        self.assertNotIn("sk-", text)

    def test_mcp_entry_merged_and_token_never_read(self):
        _, servers_path = self.build()
        servers = json.loads(servers_path.read_text(encoding="utf-8"))["mcp_servers"]
        self.assertIn("time", servers, "other servers are kept")
        nav = servers["robot-navigation"]
        self.assertIn("--allow-hardware", nav["args"])
        self.assertEqual(nav["args"][nav["args"].index("--token-file") + 1], str(self.token.resolve()))
        self.assertFalse(self.token.exists())

    def test_edge_tts_option_and_no_pc_tier(self):
        conf_path, _ = self.build(tts="edge")
        cwd = os.getcwd(); os.chdir(VTUBER)
        try:
            conf = validate_config(read_yaml(str(conf_path)))
        finally:
            os.chdir(cwd)
        self.assertEqual(conf.character_config.tts_config.tts_model, "edge_tts")
        self.assertEqual([t.name for t in conf.character_config.agent_config.llm_configs.fallback_llm.tiers], ["deepseek", "robot"])


if __name__ == "__main__":
    unittest.main()
