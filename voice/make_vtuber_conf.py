"""Writes the robot's Open-LLM-VTuber configuration (run with the VTuber environment's Python).

  python make_vtuber_conf.py --vtuber ~/Open-LLM-VTuber --token-file ~/.config/yachiyo/assistant.token --allow-hardware
      [--gateway http://127.0.0.1:8766] [--pc-ollama http://192.168.1.20:11434/v1] [--tts sherpa|edge]

Produces, in the VTuber directory:
  conf.robot-nav.yaml   from config_templates/conf.ZH.default.yaml (comments kept): fallback_llm (DeepSeek ->
                        Ollama on a PC, if given -> Ollama on the robot), the 八千代 persona, only the robot-navigation
                        MCP server, offline SenseVoice speech recognition, offline or Edge speech synthesis,
                        listening on localhost only (the kiosk browser on the robot may then use the microphone).
  mcp_servers.json      the robot-navigation entry added or replaced; other entries are kept.
Never reads the token file or any key: the DeepSeek key comes from the DEEPSEEK_API_KEY environment variable at run
time. An existing conf.robot-nav.yaml is replaced; conf.yaml is never touched (copy the file over it yourself).
"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

from ruamel.yaml import YAML
from ruamel.yaml.scalarstring import LiteralScalarString

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def _nav_entry(python, url, token_file, allow_hardware):
    spec = importlib.util.spec_from_file_location("configure_nav_mcp", ROOT / "tools" / "configure_nav_mcp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.build_config(python, url, token_file, allow_hardware)["mcp_servers"]["robot-navigation"]


def build(vtuber: Path, gateway: str, token_file: Path, python: Path, allow_hardware: bool,
          pc_ollama: str | None, board_ollama: str, board_model: str, pc_model: str, tts: str):
    yaml = YAML()                       # round trip: the template's comments stay in the generated file
    yaml.preserve_quotes = True
    yaml.width = 4096
    conf = yaml.load((vtuber / "config_templates" / "conf.ZH.default.yaml").read_text(encoding="utf-8"))

    conf["system_config"]["host"] = "localhost"
    ch = conf["character_config"]
    ch["conf_name"], ch["conf_uid"] = "yachiyo_robot", "yachiyo_robot_001"
    ch["character_name"], ch["human_name"] = "八千代", "你"
    ch["persona_prompt"] = LiteralScalarString((HERE / "persona_zh.txt").read_text(encoding="utf-8"))

    agent = ch["agent_config"]
    agent["conversation_agent_choice"] = "basic_memory_agent"
    basic = agent["agent_settings"]["basic_memory_agent"]
    basic["llm_provider"] = "fallback_llm"
    basic["use_mcpp"] = True
    basic["mcp_enabled_servers"] = ["robot-navigation"]
    tiers = [{"name": "deepseek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat",
              "api_key_env": "DEEPSEEK_API_KEY", "temperature": 0.5, "first_token_timeout_s": 6}]
    if pc_ollama:
        tiers.append({"name": "pc", "base_url": pc_ollama, "model": pc_model, "temperature": 0.5,
                      "first_token_timeout_s": 15})
    tiers.append({"name": "robot", "base_url": board_ollama, "model": board_model, "temperature": 0.5,
                  "first_token_timeout_s": 30})
    fb = agent["llm_configs"]["fallback_llm"]
    fb["tiers"] = tiers
    fb["stop_fast_path"] = True
    fb["stop_tool_name"] = "stop_navigation"

    asr = ch["asr_config"]
    asr["asr_model"] = "sherpa_onnx_asr"
    asr["sherpa_onnx_asr"]["model_type"] = "sense_voice"
    tts_conf = ch["tts_config"]
    if tts == "edge":
        tts_conf["tts_model"] = "edge_tts"
        tts_conf["edge_tts"]["voice"] = "zh-CN-XiaoyiNeural"
    else:
        tts_conf["tts_model"] = "sherpa_onnx_tts"
        model = "./models/vits-melo-tts-zh_en"
        s = tts_conf["sherpa_onnx_tts"]
        s["vits_model"], s["vits_lexicon"], s["vits_tokens"] = f"{model}/model.onnx", f"{model}/lexicon.txt", f"{model}/tokens.txt"
        s["vits_dict_dir"] = f"{model}/dict"
        s["tts_rule_fsts"] = ",".join(f"{model}/{n}.fst" for n in ("number", "phone", "date", "new_heteronym"))
        s["num_threads"] = 2

    out = vtuber / "conf.robot-nav.yaml"
    with out.open("w", encoding="utf-8", newline="\n") as f:
        yaml.dump(conf, f)

    servers_path = vtuber / "mcp_servers.json"
    servers = json.loads(servers_path.read_text(encoding="utf-8")) if servers_path.exists() else {"mcp_servers": {}}
    servers.setdefault("mcp_servers", {})["robot-navigation"] = _nav_entry(python, gateway, token_file, allow_hardware)
    servers_path.write_text(json.dumps(servers, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    return out, servers_path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vtuber", type=Path, required=True, help="Open-LLM-VTuber directory (robot-nav branch)")
    ap.add_argument("--token-file", type=Path, required=True, help="the gateway's assistant.token (path only)")
    ap.add_argument("--gateway", default="http://127.0.0.1:8766")
    ap.add_argument("--python", type=Path, default=Path(sys.executable), help="Python with the MCP SDK (the VTuber venv)")
    ap.add_argument("--allow-hardware", action="store_true", help="the gateway drives the real robot")
    ap.add_argument("--pc-ollama", help="optional middle tier, e.g. http://192.168.1.20:11434/v1")
    ap.add_argument("--pc-model", default="qwen2.5:7b")
    ap.add_argument("--board-ollama", default="http://127.0.0.1:11434/v1")
    ap.add_argument("--board-model", default="qwen2.5:1.5b")
    ap.add_argument("--tts", choices=("sherpa", "edge"), default="sherpa", help="sherpa = offline (default), edge = online")
    a = ap.parse_args(argv)
    conf, servers = build(a.vtuber.expanduser().resolve(), a.gateway, a.token_file.expanduser(), a.python,
                          a.allow_hardware, a.pc_ollama, a.board_ollama, a.board_model, a.pc_model, a.tts)
    print(f"wrote {conf}\nupdated {servers}\nnext: cp {conf.name} conf.yaml && DEEPSEEK_API_KEY=... uv run run_server.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
