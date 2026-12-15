
"""Compare sampler settings from saved ComfyUI graphs without running them."""

import argparse
import csv
import io
import json
import re
import sys
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path


# Widget order in the editor export. Empty entries consume UI-only widgets.
WIDGETS = {
    "CheckpointLoaderSimple": "ckpt_name",
    "CheckpointLoader": "config_name ckpt_name",
    "UNETLoader": "unet_name weight_dtype",
    "LoraLoader": "lora_name strength_model strength_clip",
    "LoraLoaderModelOnly": "lora_name strength_model",
    "CLIPTextEncode": "text",
    "CLIPTextEncodeSDXL": "width height crop_w crop_h target_width target_height text_g text_l",
    "CLIPTextEncodeFlux": "clip_l t5xxl guidance",
    "EmptyLatentImage": "width height batch_size",
    "EmptySD3LatentImage": "width height batch_size",
    "EmptyHunyuanLatentVideo": "width height length batch_size",
    "KSampler": "seed _ steps cfg sampler_name scheduler denoise",
    "KSamplerAdvanced": "add_noise noise_seed _ steps cfg sampler_name scheduler start_at_step end_at_step return_with_leftover_noise",
    "SamplerCustom": "add_noise noise_seed _ cfg",
    "KSamplerSelect": "sampler_name",
    "BasicScheduler": "scheduler steps denoise",
    "RandomNoise": "noise_seed _",
    "CFGGuider": "cfg",
    "UpscaleModelLoader": "model_name",
    "ImageScale": "upscale_method width height crop",
    "ImageScaleBy": "upscale_method scale_by",
    "ImageCrop": "width height x y",
    "LatentUpscale": "upscale_method width height crop",
    "LatentUpscaleBy": "upscale_method scale_by",
}
SAMPLERS = {"KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced"}
COLUMNS = (
    "workflow", "node", "sampler_node", "ckpt", "lora", "positive", "negative", "width",
    "height", "steps", "cfg", "sampler", "scheduler", "denoise", "seed", "start_at_step",
    "end_at_step", "upscale_before", "upscale_after",
)
MODEL_KEYS = ("ckpt_name", "unet_name")


@dataclass(frozen=True)
class Ref:
    node: str
    slot: int


@dataclass
class Node:
    kind: str
    inputs: dict


class Graph:
    def __init__(self):
        self.nodes = {}
        self.ports = {}
        self.warnings = set()

    def resolve(self, ref):
        seen = set()
        while isinstance(ref, Ref):
            if ref in seen:
                self.warnings.add(f"循环连接 {ref.node}:{ref.slot}")
                return None
            seen.add(ref)
            if ref in self.ports:
                ref = self.ports[ref]
                continue
            node = self.nodes.get(ref.node)
            if node and node.kind in {"Reroute", "Reroute (rgthree)"}:
                ref = next(iter(node.inputs.values()), None)
                continue
            if node is None:
                self.warnings.add(f"找不到连接节点 {ref.node}:{ref.slot}")
                return None
            break
        return ref

    def scalar(self, value):
        seen = set()
        while isinstance(value := self.resolve(value), Ref):
            if value in seen:
                self.warnings.add(f"循环取值 {value.node}:{value.slot}")
                return None
            seen.add(value)
            node = self.nodes[value.node]
            if not node.kind.startswith(("Primitive", "String", "Int", "Float")):
                return None
            value = next((node.inputs[key] for key in ("value", "text", "string", "seed")
                          if key in node.inputs), None)
        return value if isinstance(value, (str, int, float, bool)) else None

    def upstream(self, values, stop_samplers=False):
        queue = deque(values)
        seen = set()
        while queue:
            ref = self.resolve(queue.popleft())
            if not isinstance(ref, Ref) or ref.node in seen:
                continue
            seen.add(ref.node)
            node = self.nodes[ref.node]
            if stop_samplers and node.kind in SAMPLERS:
                # A sampler preserves the dimensions of its input latent.
                queue.append(node.inputs.get("latent_image"))
                continue
            yield ref.node, node
            queue.extend(node.inputs.values())


def link_parts(link):
    if isinstance(link, list) and len(link) >= 5:
        return link[:5]
    if isinstance(link, dict):
        return [link.get(key) for key in ("id", "origin_id", "origin_slot", "target_id", "target_slot")]
    return (None,) * 5


def editor_graph(graph, document, prefix="", definitions=None, parents=()):
    definitions = dict(definitions or {})
    definition_block = document.get("definitions") or {}
    definitions.update({str(item["id"]): item for item in definition_block.get("subgraphs", [])
                        if isinstance(item, dict) and "id" in item})
    editor_nodes = [item for item in document["nodes"] if isinstance(item, dict) and "id" in item]
    ids = {str(item["id"]): prefix + str(item["id"]) for item in editor_nodes}
    in_node = str((document.get("inputNode") or {}).get("id", -10))
    out_node = str((document.get("outputNode") or {}).get("id", -20))
    links = {}
    outgoing = {}
    for item in document.get("links") or []:
        link_id, origin, slot, target, target_slot = link_parts(item)
        if origin is None or not isinstance(slot, int):
            continue
        origin = str(origin)
        ref = Ref(prefix + "@input" if origin == in_node else prefix + origin, slot)
        links[str(link_id)] = ref
        if str(target) == out_node and isinstance(target_slot, int):
            outgoing[target_slot] = ref

    for raw in editor_nodes:
        node_id = ids[str(raw["id"])]
        kind = str(raw.get("type", ""))
        raw_inputs = raw.get("inputs") or []
        slots = [item if isinstance(item, dict) else {} for item in raw_inputs]
        values = raw.get("widgets_values") or []
        keys = WIDGETS.get(kind, "").split()
        if kind == "PrimitiveNode":
            keys = ["value"]
        if isinstance(values, list):
            # Some older exports omit the seed control widget.
            if "_" in keys and len(values) == len(keys) - 1 and not isinstance(
                values[keys.index("_")], str
            ):
                keys.remove("_")
            inputs = {key: value for key, value in zip(keys, values) if key != "_"}
        else:
            inputs = dict(values) if isinstance(values, dict) else {}
        for slot in slots:
            name = slot.get("name")
            link_id = slot.get("link")
            if name and link_id is not None:
                inputs[name] = links.get(str(link_id))
                if inputs[name] is None:
                    graph.warnings.add(f"节点 {node_id} 引用了缺失连接 {link_id}")
        if raw.get("mode") in (2, 4):
            if raw["mode"] == 4:
                by_type = defaultdict(list)
                for slot in slots:
                    value = inputs.get(slot.get("name"))
                    if isinstance(value, Ref):
                        by_type[slot.get("type")].append(value)
                for index, output in enumerate(raw.get("outputs") or []):
                    matching = by_type[output.get("type")]
                    if len(matching) == 1:
                        graph.ports[Ref(node_id, index)] = matching[0]
            graph.warnings.add(f"跳过禁用或旁路节点 {node_id} ({kind})")
        elif kind in definitions:
            if kind in parents:
                graph.warnings.add(f"子图 {node_id} 递归引用 {kind}")
                continue
            child_prefix = f"{node_id}/"
            definition = definitions[kind]
            for index, entry in enumerate(definition.get("inputs") or slots):
                if isinstance(entry, dict):
                    value = inputs.get(entry.get("name"))
                    if value is None and index < len(slots):
                        value = inputs.get(slots[index].get("name"))
                    graph.ports[Ref(child_prefix + "@input", index)] = value
            child_outputs = editor_graph(graph, definition, child_prefix, definitions, (*parents, kind))
            for index, value in child_outputs.items():
                graph.ports[Ref(node_id, index)] = value
        else:
            graph.nodes[node_id] = Node(kind, inputs)
    return outgoing


def read_graph(document):
    if not isinstance(document, dict):
        raise ValueError("工作流顶层应为 JSON 对象")
    graph = Graph()
    if isinstance(document.get("nodes"), list):
        editor_graph(graph, document)
        return graph

    for wrapper in ("prompt", "workflow"):
        wrapped = document.get(wrapper)
        if isinstance(wrapped, dict):
            try:
                return read_graph(wrapped)
            except ValueError:
                continue

    for node_id, raw in document.items():
        if not isinstance(raw, dict) or not isinstance(raw.get("class_type"), str):
            continue
        inputs = raw.get("inputs") or {}
        if not isinstance(inputs, dict):
            graph.warnings.add(f"节点 {node_id} 的 inputs 应为对象")
            inputs = {}
        graph.nodes[node_id] = Node(raw["class_type"], {
            key: Ref(str(value[0]), value[1])
            if isinstance(value, list) and len(value) == 2
            and isinstance(value[0], (str, int)) and isinstance(value[1], int)
            else value
            for key, value in inputs.items()
        })
    if not graph.nodes:
        raise ValueError("找不到 API 节点或普通格式的 nodes 数组")
    return graph


def values_of(graph, node, keys):
    return {key: value for key in keys if (value := graph.scalar(node.inputs.get(key))) is not None}


def prompt_text(graph, value):
    pieces = []
    for _, node in graph.upstream([value]):
        if node.kind.startswith("CLIPTextEncode"):
            for key, value in values_of(graph, node, ("text", "text_g", "text_l", "clip_l", "t5xxl")).items():
                if isinstance(value, str) and value.strip():
                    pieces.append(value if key == "text" else f"{key}={value}")
    return "\n".join(pieces)


def dimensions(graph, latent):
    dimensions = {}
    levels = deque([(latent, 0)])
    seen = set()
    best_depth = {}
    while levels:
        ref, depth = levels.popleft()
        ref = graph.resolve(ref)
        if not isinstance(ref, Ref) or ref in seen:
            continue
        seen.add(ref)
        node = graph.nodes[ref.node]
        if node.kind in {"LatentUpscaleBy", "ImageScaleBy", "ImageUpscaleWithModel",
                         "LoadImage", "LoadImageMask", "ImagePadForOutpaint"}:
            # These sizes require evaluating the graph or reading an external image.
            continue
        for key, value in values_of(graph, node, ("width", "height")).items():
            if node.kind.startswith("CLIPTextEncode") or not isinstance(value, (int, float)) or value <= 0:
                continue
            if key not in best_depth:
                best_depth[key] = depth
                dimensions[key] = value
            elif best_depth[key] == depth and dimensions[key] != value:
                dimensions[key] = None
        for key in ("samples", "latent_image", "latent", "image", "pixels", "destination", "source"):
            levels.append((node.inputs.get(key), depth + 1))
    return {key: value for key, value in dimensions.items() if value is not None}


def upscale_details(graph, nodes):
    result = []
    for node_id, node in nodes:
        settings = values_of(graph, node, ("upscale_method", "scale_by", "width", "height"))
        if node.kind == "ImageUpscaleWithModel":
            for _, loader in graph.upstream([node.inputs.get("upscale_model")]):
                settings.update(values_of(graph, loader, ("model_name",)))
        if settings and ("upscale_method" in settings or node.kind == "ImageUpscaleWithModel"):
            details = ", ".join(f"{key}={value}" for key, value in settings.items())
            result.append(f"{node_id} {node.kind} ({details})")
    return " / ".join(result)


def extract_rows(graph, filename):
    downstream = defaultdict(list)
    for target, node in graph.nodes.items():
        for value in node.inputs.values():
            ref = graph.resolve(value)
            if isinstance(ref, Ref):
                downstream[ref.node].append(target)

    for node_id, node in graph.nodes.items():
        if node.kind not in SAMPLERS:
            continue
        row = {"workflow": filename, "node": node_id, "sampler_node": node.kind}
        direct = values_of(graph, node, (
            "steps", "cfg", "sampler_name", "scheduler", "denoise", "seed",
            "noise_seed", "start_at_step", "end_at_step",
        ))
        for _, helper in graph.upstream(node.inputs.get(key) for key in ("guider", "sampler", "sigmas", "noise")):
            if helper.kind in {"CFGGuider", "BasicScheduler", "KSamplerSelect", "RandomNoise"}:
                for key, value in values_of(
                    graph, helper, ("cfg", "steps", "scheduler", "denoise", "sampler_name", "noise_seed")
                ).items():
                    direct.setdefault(key, value)
        row.update(direct)
        row["sampler"] = direct.get("sampler_name")
        row["seed"] = direct.get("seed", direct.get("noise_seed"))
        model_inputs = [node.inputs.get(key) for key in ("model", "guider", "sigmas")]
        ckpts, loras = [], []
        for _, source in graph.upstream(model_inputs):
            ckpts.extend(str(value) for value in values_of(graph, source, MODEL_KEYS).values())
            lora = values_of(graph, source, ("lora_name", "strength_model", "strength_clip"))
            if lora.get("lora_name"):
                loras.append("{} (model={}, clip={})".format(
                    lora["lora_name"], lora.get("strength_model", "—"), lora.get("strength_clip", "—")))
        row["ckpt"] = " / ".join(dict.fromkeys(ckpts))
        row["lora"] = " → ".join(reversed(loras))

        conditioning = dict(node.inputs)
        for _, guider in graph.upstream([node.inputs.get("guider")]):
            if guider.kind in {"CFGGuider", "BasicGuider"}:
                for key in ("positive", "negative", "conditioning"):
                    if key in guider.inputs:
                        conditioning.setdefault(key, guider.inputs[key])
        row["positive"] = prompt_text(graph, conditioning.get("positive", conditioning.get("conditioning")))
        row["negative"] = prompt_text(graph, conditioning.get("negative"))
        latent = node.inputs.get("latent_image")
        row.update(dimensions(graph, latent))
        row["upscale_before"] = upscale_details(graph, graph.upstream([latent], stop_samplers=True))
        queue = deque(downstream[node_id])
        seen = {node_id}
        following = []
        while queue:
            child = queue.popleft()
            if child in seen:
                continue
            seen.add(child)
            if graph.nodes[child].kind not in SAMPLERS:
                following.append((child, graph.nodes[child]))
                queue.extend(downstream[child])
        row["upscale_after"] = upscale_details(graph, following)
        yield row


def markdown_cell(value):
    if value is None or value == "":
        return "—"
    escaped = str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    escaped = re.sub(r"([\\|\x60*_~\[\]])", r"\\\1", escaped)
    return escaped.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")


def render_markdown(rows):
    table = ["# ComfyUI 采样参数对照", "", "| " + " | ".join(COLUMNS) + " |",
             "| " + " | ".join("---" for _ in COLUMNS) + " |"]
    table.extend("| " + " | ".join(markdown_cell(row.get(key)) for key in COLUMNS) + " |"
                 for row in rows)
    return "\n".join(table) + "\n"


def render_csv(rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({
            key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
            else value for key, value in row.items()
        })
    return output.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description="按采样节点导出 ComfyUI workflow 采样参数。")
    parser.add_argument("workflows", type=Path, nargs="+", help="一个或多个 JSON 文件，支持 API 和普通格式")
    parser.add_argument("--out-dir", type=Path, default=Path("."), help="CSV 和 Markdown 输出目录（默认当前目录）")
    args = parser.parse_args(argv)

    rows, failed = [], False
    for path in args.workflows:
        try:
            graph = read_graph(json.loads(path.read_text(encoding="utf-8-sig")))
            extracted = list(extract_rows(graph, path.name))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as error:
            print(f"{path}: {error}", file=sys.stderr)
            failed = True
            continue
        rows.extend(extracted)
        for warning in sorted(graph.warnings):
            print(f"{path}: {warning}", file=sys.stderr)
        if not extracted:
            print(f"{path}: 无受支持的采样节点", file=sys.stderr)
            failed = True
    if not rows:
        return 2

    try:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        csv_path = args.out_dir / "workflow_params.csv"
        markdown_path = args.out_dir / "workflow_params.md"
        inputs = {path.resolve() for path in args.workflows}
        if inputs.intersection((csv_path.resolve(), markdown_path.resolve())):
            parser.error("输出路径与输入文件相同")
        with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
            stream.write(render_csv(rows))
        markdown_path.write_text(render_markdown(rows), encoding="utf-8", newline="\n")
    except OSError as error:
        print(f"写入失败: {error}", file=sys.stderr)
        return 2
    print(f"{len(rows)} 个采样节点 → {csv_path}, {markdown_path}")
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
