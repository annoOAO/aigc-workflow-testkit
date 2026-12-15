
"""Lint comma-delimited English and Chinese prompts for conflicting tags."""

import argparse
import html
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path


HEADERS = {
    "positive": "角色", "正向": "角色", "character": "角色", "角色": "角色",
    "scene": "场景", "场景": "场景", "camera": "镜头", "镜头": "镜头",
    "material": "材质", "材质": "材质", "negative": "负向", "负向": "负向", "负面": "负向",
}
HEADER = r"(?P<header>" + "|".join(HEADERS) + r")(?:(?:/|：|:)\s*(?P<name>.+?))?"
COLORS = {
    "black": ("black", "黑", "黑色"), "blue": ("blue", "蓝", "蓝色"),
    "brown": ("brown", "棕", "棕色", "褐色"), "green": ("green", "绿", "绿色"),
    "red": ("red", "红", "红色"), "silver": ("silver", "银", "银色"),
    "white": ("white", "白", "白色"), "blonde": ("blonde", "blond", "golden", "金", "金色"),
    "purple": ("purple", "violet", "紫", "紫色"), "pink": ("pink", "粉", "粉色"),
    "gray": ("gray", "grey", "灰", "灰色"), "orange": ("orange", "橙", "橙色"),
    "yellow": ("yellow", "黄", "黄色"), "hazel": ("hazel", "榛色"),
}
COLOR_NAMES = {alias: canonical for canonical, aliases in COLORS.items() for alias in aliases}
COLOR_PATTERN = "|".join(sorted(COLOR_NAMES, key=len, reverse=True))
TRAIT_PATTERN = re.compile(
    rf"({COLOR_PATTERN})\s*(?:colored\s+)?(hair|eyes?|头发|发色|发|眼睛|眼|瞳孔|瞳色|瞳)"
)
CLOTHES = {
    "suit": ("business suit", "suit", "西装"),
    "school uniform": ("school uniform", "校服"),
    "armor": ("armor", "armour", "plate armor", "盔甲", "铠甲"),
    "dress": ("dress", "evening gown", "wedding dress", "连衣裙", "婚纱", "礼服"),
    "swimwear": ("bikini", "swimsuit", "比基尼", "泳衣"),
    "nude": ("nude", "naked", "裸体", "全裸"),
}
CLOTHING_NAMES = {alias: canonical for canonical, aliases in CLOTHES.items() for alias in aliases}
SCENE = re.compile(r"\b(?:forest|cityscape|street|background|indoors|outdoors|room|beach)\b|森林|街道|背景|室内|海滩")
CAMERA = re.compile(r"\b(?:close.up|wide shot|full body|portrait|from above|dof|depth of field|\d+\s*mm)\b|特写|仰拍|俯拍|全身|景深")
MATERIAL = re.compile(r"\b(?:velvet|porcelain|satin|silk|leather|wood|texture|metallic)\b|丝绸|陶瓷|皮革|纹理|金属质感")
PAIRS = {"(": ")", "[": "]", "{": "}", "<": ">"}
ANSI = {"警告": "\033[33m", "冲突": "\033[31m"}


@dataclass(frozen=True)
class Tag:
    line: int
    text: str
    canonical: str
    block: str
    scope: str
    source: str


@dataclass(frozen=True)
class Finding:
    level: str
    code: str
    message: str
    evidence: tuple = ()


def normalize(text):
    value = unicodedata.normalize("NFKC", text).strip().casefold()
    if value.startswith("<") and value.endswith(">"):
        return value
    while len(value) >= 2 and value[0] in "([{" and PAIRS[value[0]] == value[-1]:
        value = re.sub(r":\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)$", "", value[1:-1].strip()).strip()
    return " ".join(re.sub(r"\\([,，、;；()\[\]{}<>\\])", r"\1", value).replace("_", " ").split())


def split_tags(line):
    """Keep commas inside weighted groups and escaped commas intact."""
    stack = []
    pieces = []
    start = 0
    escaped = False
    bad_bracket = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char in PAIRS:
            stack.append(PAIRS[char])
        elif char in PAIRS.values():
            if stack and char == stack[-1]:
                stack.pop()
            else:
                bad_bracket = True
        elif not stack and char in ",，、;；":
            pieces.append(line[start:index])
            start = index + 1
    pieces.append(line[start:])
    return pieces, bool(stack or bad_bracket)


def trait(value):
    match = TRAIT_PATTERN.fullmatch(value)
    if match:
        group = "发色" if match[2] in {"hair", "头发", "发色", "发"} else "瞳色"
        return group, COLOR_NAMES[match[1]]
    outfit = CLOTHING_NAMES.get(value)
    if not outfit:
        outfit = CLOTHING_NAMES.get(re.sub(rf"^(?:{COLOR_PATTERN})\s*", "", value))
    if outfit:
        return "服装", outfit
    return None


def inferred_block(value):
    if trait(value):
        return "角色"
    for block, pattern in (("镜头", CAMERA), ("场景", SCENE), ("材质", MATERIAL)):
        if pattern.search(value):
            return block
    return "未分块"


def parse_prompt(text, force_negative=False, source="提示词"):
    block, scope = "", "默认角色"
    tags, findings = [], []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"\[\s*" + HEADER + r"\s*\]", line, re.I)
        if match:
            block = HEADERS[match["header"].casefold()]
            scope = (match["name"] or "默认角色").strip()
            continue
        inline = re.match(r"^(" + "|".join(HEADERS) + r")\s*[:：]\s*(.*)$", line, re.I)
        if inline:
            block, scope = HEADERS[inline[1].casefold()], "默认角色"
            line = inline[2]
        pieces, bad_brackets = split_tags(line)
        if bad_brackets:
            findings.append(Finding("警告", "UNBALANCED_GROUP", f"{source}第 {number} 行括号未配对。"))
        for raw in pieces:
            value = normalize(raw)
            if value:
                category = "负向" if force_negative else (block or inferred_block(value))
                tags.append(Tag(number, raw.strip(), value, category, scope, source))
    return tags, findings


def normalized_match(tag):
    info = trait(tag.canonical)
    if info and info[0] in {"发色", "瞳色"}:
        return info
    return tag.canonical


def check(tags, required, stale, minimum, maximum, max_chars=3500):
    findings = []
    positive = [tag for tag in tags if tag.block != "负向"]
    negative = [tag for tag in tags if tag.block == "负向"]
    attributes = defaultdict(dict)
    for tag in positive:
        info = trait(tag.canonical)
        if info and tag.block in {"角色", "未分块"}:
            group, value = info
            attributes[tag.scope.casefold(), group].setdefault(value, tag)
    for (_, group), variants in attributes.items():
        if len(variants) > 1:
            evidence = tuple(variants.values())
            findings.append(Finding("冲突", "TRAIT_CONFLICT",
                                    f"{evidence[0].scope}有多组{group}，检查是否有意组合。", evidence))

    negative_lookup = {}
    for tag in negative:
        negative_lookup.setdefault(normalized_match(tag), tag)
    compared = set()
    for tag in positive:
        key = normalized_match(tag)
        if key in negative_lookup and key not in compared:
            findings.append(Finding("冲突", "POS_NEG", "同一标签出现在正向和负向。", (tag, negative_lookup[key])))
            compared.add(key)

    indexed = defaultdict(list)
    for tag in positive:
        indexed[tag.canonical].append(tag)
    for token in dict.fromkeys(required):
        matches = indexed[normalize(token)]
        if not matches:
            findings.append(Finding("警告", "TRIGGER_MISSING", f"正向缺少触发词 {token}。"))
        elif len(matches) > 1:
            findings.append(Finding("警告", "TRIGGER_DUPLICATE", f"正向重复触发词 {token}。", tuple(matches)))
    for token in dict.fromkeys(stale):
        if matches := indexed[normalize(token)]:
            findings.append(Finding("警告", "STALE_TRIGGER", f"正向包含待移除的旧词 {token}。", tuple(matches)))

    for name, group in (("正向", positive), ("负向", negative)):
        if (name == "正向" or group) and len(group) < minimum:
            findings.append(Finding("警告", "TOO_SHORT", f"{name}共有 {len(group)} 个标签，低于 {minimum}。"))
        if len(group) > maximum:
            findings.append(Finding("警告", "TOO_LONG", f"{name}共有 {len(group)} 个标签，超过 {maximum}。"))
        chars = sum(len(tag.text) for tag in group)
        if chars > max_chars:
            findings.append(Finding("警告", "TOO_MANY_CHARS", f"{name}标签共 {chars} 个字符，超过 {max_chars}。"))
    return findings


def clean(text):
    return "".join(char if char.isprintable() else f"\\u{ord(char):04x}" for char in text)


def markdown(text):
    return re.sub(r"([\\\x60*_\[\]~])", r"\\\1", html.escape(clean(text), quote=False))


def render_report(tags, findings):
    counts = Counter(tag.block for tag in tags)
    lines = ["# 提示词检查", "", "## 分块", ""]
    for block in ("角色", "场景", "镜头", "材质", "负向", "未分块"):
        labels = [markdown(tag.text) for tag in tags if tag.block == block]
        lines.append(f"- **{block}（{counts[block]}）**" + (" · " + "， ".join(labels) if labels else ""))
    lines.extend(["", "## 检查结果", ""])
    for item in findings:
        lines.append(f"- **{item.level} · {item.code}** {markdown(item.message)}")
        for tag in item.evidence:
            scope = f"，{markdown(tag.scope)}" if tag.block == "角色" else ""
            lines.append(f"  - {tag.block}{scope} · {markdown(tag.source)}第 {tag.line} 行 · {markdown(tag.text)}")
    if not findings:
        lines.append("未发现匹配规则的问题。")
    return "\n".join(lines) + "\n"


def color_enabled(mode):
    if mode != "auto":
        return mode == "always"
    if not sys.stdout.isatty() or "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb":
        return False
    if os.name != "nt":
        return True
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.restype = wintypes.HANDLE
    kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    handle = kernel.GetStdHandle(-11)
    flags = wintypes.DWORD()
    return bool(kernel.GetConsoleMode(handle, ctypes.byref(flags)) and
                kernel.SetConsoleMode(handle, flags.value | 0x0004))


def main(argv=None):
    parser = argparse.ArgumentParser(description="检查 ComfyUI 提示词并输出 Markdown 报告。")
    parser.add_argument("prompt", type=Path, help="UTF-8 正向提示词或分块文件")
    parser.add_argument("--negative", type=Path, help="单独的 UTF-8 负向提示词文件")
    parser.add_argument("--trigger", action="append", default=[], help="必需的正向触发词，可重复传参")
    parser.add_argument("--stale", action="append", default=[], help="待移除的旧角色词，可重复传参")
    parser.add_argument("--min-tags", default=3, type=int, help="分正负向计算标签数的下限（默认 3）")
    parser.add_argument("--max-tags", default=80, type=int, help="分正负向计算标签数的上限（默认 80）")
    parser.add_argument("--max-chars", default=3500, type=int, help="分正负向计算标签字符总数的上限（默认 3500）")
    parser.add_argument("--color", choices=("auto", "always", "never"), default="auto", help="终端颜色模式")
    parser.add_argument("--fail-on", choices=("conflict", "any"), help="命中指定严重程度时返回 1")
    parser.add_argument("-o", "--output", type=Path, default=Path("prompt_report.md"), help="报告路径")
    args = parser.parse_args(argv)
    if not 0 <= args.min_tags <= args.max_tags:
        parser.error("需要 0 <= --min-tags <= --max-tags")
    if args.max_chars < 1:
        parser.error("--max-chars 必须是正整数")
    try:
        tags, parse_findings = parse_prompt(args.prompt.read_text(encoding="utf-8-sig"))
        if args.negative:
            extra, extra_findings = parse_prompt(args.negative.read_text(encoding="utf-8-sig"), True, "负向文件")
            tags.extend(extra)
            parse_findings.extend(extra_findings)
        findings = parse_findings + check(tags, args.trigger, args.stale,
                                         args.min_tags, args.max_tags, args.max_chars)
        if args.output.resolve() in {path.resolve() for path in (args.prompt, args.negative) if path}:
            parser.error("报告路径与输入文件相同")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(render_report(tags, findings), encoding="utf-8", newline="\n")
    except (OSError, UnicodeError) as error:
        print(f"处理失败: {error}", file=sys.stderr)
        return 2

    use_color = color_enabled(args.color)
    for item in findings:
        label = f"[{item.level}] {item.code}"
        if use_color:
            label = f"{ANSI[item.level]}{label}\033[0m"
        evidence = " / ".join(clean(tag.text) for tag in item.evidence)
        print(f"{label} {clean(item.message)}" + (f" ({evidence})" if evidence else ""))
    print(f"{len(tags)} 个标签，{len(findings)} 条发现 → {args.output}")
    return int(bool(args.fail_on and any(
        args.fail_on == "any" or finding.level == "冲突" for finding in findings
    )))


if __name__ == "__main__":
    raise SystemExit(main())
