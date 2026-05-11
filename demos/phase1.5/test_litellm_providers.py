"""
litellm 多 Provider 真实调用测试 — Phase 1.5

测试对象（均通过 LLMClient 的 litellm 后端路由）：

  Provider        model 字符串                              思考模式
  ──────────────────────────────────────────────────────────────────
  OpenAI          openai/gpt-4o-mini                        —
  Gemini          gemini/gemini-2.5-flash                    —
  Anthropic       anthropic/claude-haiku-4-5                 —
  DashScope       dashscope/qwen3.5-plus                     非思考（enable_thinking=False）
  DashScope       dashscope/qwen3.5-plus                     思考（enable_thinking=True）
  DeepSeek        deepseek/deepseek-v4-flash                 非思考（thinking.type=disabled）
  DeepSeek        deepseek/deepseek-v4-flash                 思考（thinking.type=enabled）
  DeepSeek        deepseek/deepseek-v4-pro                   非思考

DeepSeek V4 说明（来自官方文档 api-docs.deepseek.com）：
  - deepseek-v4-flash：轻量快速，支持 thinking toggle（参数格式见下方）
  - deepseek-v4-pro：旗舰模型
  - deepseek-chat / deepseek-reasoner 于 2026-07-24 废弃，已替换为 V4

关于思考参数差异见文件末尾注释。

运行：
  .venv/bin/python demos/phase1.5/test_litellm_providers.py
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

# 加载 demos/.env
env_file = Path(__file__).parent.parent / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip())

import litellm
litellm.suppress_debug_info = True

DASHSCOPE_KEY = os.environ.get("DASHSCOPE_API_KEY")
DASHSCOPE_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"

# ── 模型列表 ──────────────────────────────────────────────────────────────────
#
# extra_body 的正确传法：
#   litellm.completion(..., extra_body={"enable_thinking": True})
#   litellm 会将 extra_body 的内容合并进 HTTP 请求体，转发给底层 provider。
#   对 dashscope/ 前缀，litellm 内部路由到 DashScope 的 OpenAI 兼容端点，
#   extra_body 会被正确合并（等价于 openai.chat.completions.create(extra_body=...)）。
#
# enable_thinking=False 在推理模型上不生效的原因：
#   - DeepSeek reasoner：thinking 是模型固有行为，DeepSeek API 不接受该参数。
#     要"非思考 DeepSeek"，必须换用 deepseek-chat（V3）。
#   - Qwen3.5-plus：是支持 enable_thinking 切换的混合模型，False/True 均有效。
#   - 通用规律：推理能力内置于权重（如 DeepSeek-R1、o1）的模型无法通过参数关闭；
#     通过 SFT 同时训练了思考/非思考两种模式的模型（如 Qwen3）才支持 toggle。

MODELS = [
    {
        "label": "OpenAI  gpt-4o-mini",
        "model": "openai/gpt-4o-mini",
        "api_key": os.environ.get("OPENAI_API_KEY"),
        "base_url": os.environ.get("OPENAI_BASE_URL"),
    },
    {
        "label": "Gemini  gemini-2.5-flash",
        "model": "gemini/gemini-2.5-flash",
        "api_key": os.environ.get("GEMINI_API_KEY"),
    },
    {
        "label": "Anthropic  claude-haiku-4-5",
        "model": "anthropic/claude-haiku-4-5",
        "api_key": os.environ.get("ANTHROPIC_API_KEY"),
    },
    {
        "label": "DashScope  qwen3.5-plus  [非思考]",
        "model": "dashscope/qwen3.5-plus",
        "api_key": DASHSCOPE_KEY,
        "base_url": DASHSCOPE_BASE,
        # enable_thinking=False：关闭 Qwen3 的 CoT 推理步骤，直接输出答案
        # 适用条件：模型必须是 Qwen3 系列（同时训练了思考/非思考两套模式）
        "extra_body": {"enable_thinking": False},
    },
    {
        "label": "DashScope  qwen3.5-plus  [思考模式]",
        "model": "dashscope/qwen3.5-plus",
        "api_key": DASHSCOPE_KEY,
        "base_url": DASHSCOPE_BASE,
        # enable_thinking=True：启用 CoT，响应体中 reasoning_content 字段包含思维链
        "extra_body": {"enable_thinking": True},
    },
    {
        "label": "DeepSeek  deepseek-v4-flash  [非思考]",
        "model": "deepseek/deepseek-v4-flash",
        "api_key": os.environ.get("DEEPSEEK_API_KEY"),
        # DeepSeek V4 Flash 关闭思考模式；参数格式与 Qwen 不同，使用嵌套结构
        "extra_body": {"thinking": {"type": "disabled"}},
    },
    {
        "label": "DeepSeek  deepseek-v4-flash  [思考模式]",
        "model": "deepseek/deepseek-v4-flash",
        "api_key": os.environ.get("DEEPSEEK_API_KEY"),
        # DeepSeek V4 Flash 开启思考模式；响应体中 reasoning_content 字段包含推理过程
        "extra_body": {"thinking": {"type": "enabled"}},
    },
    {
        "label": "DeepSeek  deepseek-v4-pro  [旗舰]",
        "model": "deepseek/deepseek-v4-pro",
        "api_key": os.environ.get("DEEPSEEK_API_KEY"),
        # DeepSeek V4 Pro 旗舰模型，默认非思考
    },
]

MESSAGES = [{"role": "user", "content": "用一句话介绍你自己，并回答：3 + 7 等于多少？"}]

# ── 执行 ──────────────────────────────────────────────────────────────────────

results = []
print(f"\n问题：{MESSAGES[0]['content']}\n")
print("-" * 72)

for cfg in MODELS:
    label = cfg["label"]

    if not cfg.get("api_key"):
        print(f"[SKIP]  {label}")
        print(f"        原因：未配置 API Key\n")
        results.append({"label": label, "status": "skip"})
        continue

    kwargs = {
        "model":    cfg["model"],
        "messages": MESSAGES,
        "api_key":  cfg["api_key"],
    }
    if cfg.get("base_url"):
        kwargs["base_url"] = cfg["base_url"]
    if cfg.get("extra_body"):
        kwargs["extra_body"] = cfg["extra_body"]

    t0 = time.perf_counter()
    try:
        resp = litellm.completion(**kwargs)
        elapsed = time.perf_counter() - t0

        msg = resp.choices[0].message
        content = (msg.content or "").replace("\n", " ")
        finish_reason = resp.choices[0].finish_reason
        reasoning = getattr(msg, "reasoning_content", None)

        print(f"[OK]    {label}  ({elapsed:.1f}s)")
        print(f"        回答：{content}")
        if reasoning:
            preview = str(reasoning).replace("\n", " ")[:120]
            print(f"        思考：{preview}…")
        print(f"        finish_reason={finish_reason}\n")

        results.append({"label": label, "status": "ok", "elapsed": elapsed})

    except Exception as e:
        elapsed = time.perf_counter() - t0
        print(f"[FAIL]  {label}  ({elapsed:.1f}s)")
        print(f"        {type(e).__name__}: {e}\n")
        results.append({"label": label, "status": "fail", "error": str(e)})

# ── 汇总 ──────────────────────────────────────────────────────────────────────

print("-" * 72)
ok   = sum(1 for r in results if r["status"] == "ok")
fail = sum(1 for r in results if r["status"] == "fail")
skip = sum(1 for r in results if r["status"] == "skip")
print(f"结果：{ok} 通过  {fail} 失败  {skip} 跳过  （共 {len(results)} 个）\n")

for r in results:
    mark = {"ok": "✓", "fail": "✗", "skip": "-"}[r["status"]]
    t = f"  {r['elapsed']:.1f}s" if r.get("elapsed") else ""
    print(f"  {mark}  {r['label']}{t}")
print()

# ── 思考参数差异说明 ──────────────────────────────────────────────────────────
#
# 各 Provider 的参数格式不同，使用时需注意：
#
#   1. Qwen3 系列（qwen3.5-plus、qwen3-max 等）— DashScope
#      ─ 参数名：enable_thinking（布尔值）
#      ─ extra_body={"enable_thinking": True}   → 输出 reasoning_content
#      ─ extra_body={"enable_thinking": False}  → 跳过推理，直接输出答案
#      ─ 原因：Qwen3 同时训练了思考/非思考两套行为，toggle 有效。
#
#   2. DeepSeek V4 系列（deepseek-v4-flash、deepseek-v4-pro）
#      ─ 参数名：thinking（嵌套对象）
#      ─ extra_body={"thinking": {"type": "enabled"}}   → 开启思考
#      ─ extra_body={"thinking": {"type": "disabled"}}  → 关闭思考
#      ─ 格式来源：DeepSeek 官方文档 api-docs.deepseek.com
#      ─ 注意：不接受 enable_thinking（Qwen 专有参数），两者不通用。
#
#   3. 已废弃模型（2026-07-24 sunset）
#      ─ deepseek-chat（V3）→ 替换为 deepseek-v4-flash（非思考）
#      ─ deepseek-reasoner（R1）→ 替换为 deepseek-v4-flash 思考模式
