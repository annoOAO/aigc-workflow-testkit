
"""Turn local ComfyUI and reverse-proxy logs into a triage draft."""

import argparse
import codecs
import html
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern
    cause: str
    check: str
    reproduce: str


def rule(name, pattern, cause, check, reproduce):
    return Rule(name, re.compile(pattern, re.I), cause, check, reproduce)


RULES = {
    "OOM": rule("显存或内存不足",
                r"\bout\s+of\s+(?:video\s+)?memory\b|\b(?:OutOfMemoryError|MemoryError)\b"
                r"|(?:CUBLAS_STATUS_ALLOC_FAILED|CUDA_ERROR_OUT_OF_MEMORY)|显存不足|内存不足"
                r"|(?:not enough|insufficient) (?:gpu |video )?memory",
                "加载权重或生成中间张量时，设备或主机内存分配可能失败。",
                "定位失败节点，检查 GPU 峰值与主机内存。保持 seed，逐次降低尺寸、batch 或放大输入，确认哪一步触发。",
                "GPU 型号与显存、Torch/CUDA、失败节点、尺寸与 batch、超分倍率及显存峰值"),
    "DEPENDENCY": rule("依赖或运行库缺失",
                r"\bModuleNotFoundError\b|\bNo module named\b|\bImportError\b|\bDLL load failed\b"
                r"|\b(?:distribution|package)\b.{0,100}\b(?:not installed|not found)\b",
                "当前 Python 环境可能缺少自定义节点依赖，或二进制包版本不兼容。",
                "确认启动 ComfyUI 的 Python 路径，对照相关节点的依赖说明及 Torch/CUDA 版本检查实际安装。",
                "完整异常链、Python 路径与版本、自定义节点版本、相关包版本"),
    "MODEL": rule("模型或 LoRA 路径",
                r"\b(?:ckpt_name|lora_name|unet_name|vae_name|clip_name[12]?|model_name)\s*:"
                r".{0,300}\b(?:not in(?: list)?|not found|missing|required|does not exist)\b"
                r"|(?:[^\s]+[\\/])?[^\s]*\.(?:safetensors|ckpt|gguf|pth|pt)\b.{0,50}"
                r"\b(?:not found|does not exist|missing)\b"
                r"|(?:not found|no such file or directory|cannot find the file|missing).{0,240}"
                r"(?:\.(?:safetensors|ckpt|gguf|pth|pt)\b|[\\/]models[\\/])"
                r"|\b(?:model|checkpoint|lora)\s+(?:file\s+)?(?:not found|missing)\b",
                "保存的文件名可能与当前节点的模型列表或搜索目录不一致。",
                "核对节点下拉选项、扩展名和 extra_model_paths.yaml，再刷新模型列表。",
                "节点 ID 与类型、脱敏后的相对文件名、模型目录映射、缺失文件类别"),
    "NODE": rule("节点连接或参数校验",
                r"\b(?:required input is missing|required_input_missing|return_type_mismatch|return type mismatch"
                r"|value_not_in_list|value not in list|invalid[_ ]prompt"
                r"|prompt_outputs_failed_validation|failed to validate prompt|prompt has no outputs"
                r"|input[_ ]type[_ ]mismatch|node[_ ]errors|missing node type|unknown node"
                r"|not connected|missing required (?:input|parameter)|"
                r"does not exist in the workflow|does not exist in the prompt)\b"
                r"|cannot execute because (?:a node|node)|节点.{0,20}(?:断连|未连接|缺失)",
                "上游连线、节点类型或参数值可能与当前工作流和节点版本不匹配。",
                "从 node_errors 或校验信息定位节点，比较输入端类型、必填项与导出的 API payload。",
                "节点 ID、节点版本、脱敏 workflow/API payload、完整校验响应"),
    "PORT": rule("监听端口占用",
                r"\b(?:EADDRINUSE|WinError\s+10048|address already in use|only one usage of each socket address)\b",
                "目标端口可能已被另一个进程监听。",
                "用 Get-NetTCPConnection -LocalPort <端口> 查看本地监听 PID，再核对启动参数。",
                "监听地址和端口、占用 PID、ComfyUI 启动参数"),
    "PROXY": rule("连接或代理转发",
                r"\b(?:connection refused|ECONNREFUSED|WinError\s+10061|connection reset by peer|"
                r"upstream timed out|upstream prematurely closed|proxy error|proxyerror|"
                r"bad gateway|gateway time-out|gateway timeout|no live upstreams)\b",
                "代理可能无法建立上游连接，或上游处理超时、提前断开。",
                "分别检查本机后端与代理入口是否可达，核对 upstream 地址、端口和超时时间。",
                "代理类型、请求路径、上游地址和端口、同一时刻的两端日志"),
    "HTTP_400": rule("HTTP 400",
                     r"\b400\s+(?:bad request|client error)\b|\b(?:HTTP(?:/\d(?:\.\d)?)?|status(?:_code)?|code)"
                     r"""["']?\s*[:= ]\s*["']?400\b|HTTP/\d(?:\.\d)?["']?\s+400\b""",
                     "请求可能在客户端或服务端校验阶段被拒绝。",
                     "查看响应体里的 error 和 node_errors，核对 POST /prompt 的 JSON 结构和 Content-Type。",
                     "方法、路径、脱敏请求体和响应体、是否经过代理"),
    "HTTP_500": rule("HTTP 500",
                     r"\b500\s+(?:internal server error|server error)\b|\b(?:HTTP(?:/\d(?:\.\d)?)?|status(?:_code)?|code)"
                     r"""["']?\s*[:= ]\s*["']?500\b|HTTP/\d(?:\.\d)?["']?\s+500\b""",
                     "服务端或代理处理请求时可能触发未捕获的异常。",
                     "按请求时间或 ID 查找 Python traceback，直接请求后端并比较代理日志。",
                     "时间戳或 request ID、异常链、ComfyUI 和代理版本、最小请求"),
}
ERROR_LINE = re.compile(
    r"\b(?:error|critical|fatal|exception|traceback|failed|failure|[a-z_]+error)\b|错误|失败", re.I
)
ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
CREDENTIAL = re.compile(
    r"""(?i)(\b(?:authorization|proxy-authorization|cookie|set-cookie)\b["']?\s*[:=]\s*)[^\r\n]+"""
    r"""|(\b(?:api[_-]?key|access[_-]?token|token|password|secret)\b["']?\s*[:=]\s*)"""
    r"""(?:"[^"]*"|'[^']*'|[^&\s,;"']+)"""
)
USER_PATH = re.compile(r"(?i)([a-z]:[\\/]+Users[\\/]+|/(?:home|Users)/)[^\\/\s]+")


@dataclass
class Hits:
    count: int = 0
    examples: list = field(default_factory=list)


def redact(line):
    line = CREDENTIAL.sub(lambda m: (m[1] or m[2]) + "[REDACTED]", line)
    return USER_PATH.sub(r"\g<1>[user]", line)


def classify(lines, sample_limit, keep_sensitive=False):
    groups = {}
    total = 0
    for number, raw in enumerate(lines, 1):
        total = number
        line = ANSI_ESCAPE.sub("", raw).strip()
        categories = [key for key, item in RULES.items() if item.pattern.search(line)]
        # One likely cause per line. HTTP status remains independently visible.
        specific = next((key for key in categories if not key.startswith("HTTP_")), None)
        categories = ([specific] if specific else []) + [key for key in categories if key.startswith("HTTP_")]
        if not categories and ERROR_LINE.search(line):
            categories = ["UNCLASSIFIED"]
        for key in categories:
            group = groups.setdefault(key, Hits())
            group.count += 1
            if len(group.examples) < sample_limit:
                example = line if keep_sensitive else redact(line)
                if len(example) > 600:
                    example = example[:599] + "…"
                group.examples.append((number, example))
    return total, groups


def render_report(total, groups):
    lines = ["# ComfyUI 问题报告草稿", "", f"已读 {total} 行。统计按命中行计，同一行可同时命中原因和 HTTP 状态。",
             "", "## 分类统计", "", "| 类别 | 命中行 |", "| --- | ---: |"]
    keys = [key for key in (*RULES, "UNCLASSIFIED") if key in groups]
    if not keys:
        lines += ["| 无规则命中 | 0 |", "", "本次日志没有匹配已知规则的报错。"]
    for key in keys:
        name = RULES[key].name if key in RULES else "待人工归类"
        lines.append(f"| {name} ({key}) | {groups[key].count} |")
    for key in keys:
        item = RULES.get(key)
        lines += ["", f"## {item.name if item else '待人工归类'} ({key})", "",
                  "### 现象", ""]
        for number, sample in groups[key].examples:
            literal = "".join(char if char.isprintable() else " " for char in sample)
            lines.append(f"- 第 {number} 行 · <code>{html.escape(literal)}</code>")
        if not groups[key].examples:
            lines.append("本次未保留日志摘录。")
        lines += [
            "", "### 可能原因", "",
            item.cause if item else "当前行缺少已知特征，暂时无法判定。",
            "", "### 排查建议", "",
            item.check if item else "查看该行前后文和 traceback 末尾，用最小工作流复跑。",
            "", "### 待补复现信息", "",
            "- [ ] " + (item.reproduce if item else "异常链、失败节点、触发步骤和运行环境"),
            "- [ ] 预期结果、实际结果、出现频率和最小复现步骤",
        ]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="按规则分类 ComfyUI 和代理日志，输出统计与 Markdown 草稿。")
    parser.add_argument("log", type=Path, help="ComfyUI 或代理日志")
    parser.add_argument("--encoding", default="utf-8-sig", help="日志编码（默认 utf-8-sig，也可指定 gb18030 或 utf-16）")
    parser.add_argument("--max-examples", type=int, default=3, help="每类证据摘录条数（默认 3，0 表示仅统计）")
    parser.add_argument("--keep-sensitive", action="store_true", help="保留原始摘录中的路径和凭据")
    parser.add_argument("-o", "--output", type=Path, default=Path("log_report.md"), help="报告路径")
    args = parser.parse_args(argv)
    if args.max_examples < 0:
        parser.error("--max-examples 不能小于 0")
    try:
        codecs.lookup(args.encoding)
        if args.output.resolve() == args.log.resolve():
            parser.error("报告路径与输入文件相同")
        with args.log.open(encoding=args.encoding) as log:
            total, groups = classify(log, args.max_examples, args.keep_sensitive)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(render_report(total, groups), encoding="utf-8", newline="\n")
    except (OSError, UnicodeError, LookupError) as error:
        print(f"处理失败: {error}", file=sys.stderr)
        return 2
    for key in (*RULES, "UNCLASSIFIED"):
        if key in groups:
            print(f"{key}: {groups[key].count}")
    print(f"已读 {total} 行 → {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
