
"""Graph and rule regressions that are awkward to express as full examples."""

import unittest

from log_classifier import classify
from prompt_conflict_checker import check, parse_prompt
from workflow_param_exporter import extract_rows, read_graph, render_csv


def api(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


class GraphTests(unittest.TestCase):
    def test_nested_editor_subgraph_with_object_links(self):
        inner = {
            "id": "inner",
            "inputNode": {"id": -10},
            "outputNode": {"id": -20},
            "inputs": [{"name": "latent_image"}],
            "nodes": [{"id": 5, "type": "KSampler", "widgets_values": [0, "fixed", 7, 1.5, "euler", "normal", 0],
                       "inputs": [{"name": "latent_image", "link": 1}]}],
            "links": [{"id": 1, "origin_id": -10, "origin_slot": 0, "target_id": 5, "target_slot": 0},
                      {"id": 2, "origin_id": 5, "origin_slot": 0, "target_id": -20, "target_slot": 0}],
        }
        outer = {
            "id": "outer",
            "inputs": [{"name": "latent_image"}],
            "nodes": [{"id": 3, "type": "inner", "inputs": [{"name": "latent_image", "link": 1}]}],
            "links": [[1, -10, 0, 3, 0, "LATENT"], [2, 3, 0, -20, 0, "LATENT"]],
        }
        document = {
            "definitions": {"subgraphs": [outer, inner]},
            "nodes": [
                {"id": 1, "type": "EmptyLatentImage", "widgets_values": [512, 768, 1]},
                {"id": 2, "type": "outer", "inputs": [{"name": "latent_image", "link": 3}]},
                {"id": 4, "type": "LatentUpscaleBy", "inputs": [{"name": "samples", "link": 4}],
                 "widgets_values": ["bicubic", 1.25]},
            ],
            "links": [[3, 1, 0, 2, 0, "LATENT"], [4, 2, 0, 4, 0, "LATENT"]],
        }
        graph = read_graph(document)
        row, = extract_rows(graph, "nested.json")
        self.assertFalse(graph.warnings)
        self.assertEqual((row["node"], row["width"], row["height"], row["seed"], row["denoise"]),
                         ("2/3/5", 512, 768, 0, 0))
        self.assertIn("scale_by=1.25", row["upscale_after"])

    def test_custom_sampler_helpers_and_runtime_size(self):
        graph = read_graph({"prompt": {
            "1": api("UNETLoader", unet_name="unet.safetensors"),
            "2": api("CLIPTextEncodeFlux", clip_l="character", t5xxl="by the river"),
            "3": api("BasicGuider", model=["1", 0], conditioning=["2", 0]),
            "4": api("KSamplerSelect", sampler_name="euler"),
            "5": api("BasicScheduler", model=["1", 0], scheduler="normal", steps=7, denoise=0.24),
            "6": api("RandomNoise", noise_seed=0),
            "7": api("LoadImage", image="masked.png"),
            "8": api("VAEEncodeForInpaint", pixels=["7", 0], mask=["7", 1]),
            "9": api("SamplerCustomAdvanced", noise=["6", 0], guider=["3", 0],
                     sampler=["4", 0], sigmas=["5", 0], latent_image=["8", 0]),
        }})
        row, = extract_rows(graph, "masked.json")
        self.assertEqual((row["ckpt"], row["sampler"], row["seed"], row["denoise"]),
                         ("unet.safetensors", "euler", 0, 0.24))
        self.assertEqual(row["positive"], "clip_l=character\nt5xxl=by the river")
        self.assertEqual(row["negative"], "")
        self.assertNotIn("width", row)

    def test_broken_and_cyclic_edges_leave_missing_fields(self):
        graph = read_graph({
            "1": api("KSamplerAdvanced", noise_seed=0, start_at_step=3, end_at_step=8,
                     model=["999", 0], positive=["2", 0], latent_image=["1", 0]),
            "2": api("Reroute", value=["3", 0]),
            "3": api("Reroute", value=["2", 0]),
        })
        row, = extract_rows(graph, "partial.json")
        self.assertEqual((row["seed"], row["start_at_step"], row["end_at_step"]), (0, 3, 8))
        self.assertNotIn("denoise", row)
        self.assertEqual(row["positive"], "")
        self.assertTrue(any("999" in item for item in graph.warnings))
        self.assertTrue(any("循环连接" in item for item in graph.warnings))

    def test_csv_escapes_formula_text_but_preserves_numeric_values(self):
        rendered = render_csv([{"positive": "=cmd()", "cfg": -1}])
        self.assertIn("'=cmd()", rendered)
        self.assertIn(",-1,", rendered)


class PromptTests(unittest.TestCase):
    def test_aliases_role_scopes_and_weighted_group(self):
        tags, parse_findings = parse_prompt(
            "[角色/甲]\n(blue_eyes:1.2), 蓝眼\n[角色/乙]\ngreen eyes, (mist, haze:1.3)\n"
        )
        self.assertFalse(parse_findings)
        self.assertEqual(len(tags), 4)
        self.assertFalse(check(tags, [], [], 0, 10))

    def test_long_prose_and_unbalanced_brackets(self):
        tags, parse_findings = parse_prompt("wide shot over river at dusk, (broken")
        findings = parse_findings + check(tags, [], [], 0, 10, max_chars=12)
        self.assertEqual([item.code for item in findings], ["UNBALANCED_GROUP", "TOO_MANY_CHARS"])


class LogTests(unittest.TestCase):
    def test_specific_cause_and_http_are_both_counted(self):
        total, groups = classify([
            'HTTP 400 {"type":"required_input_missing","authorization":"Bearer TEST_SECRET"}',
            'INFO Prompt executed in 400 seconds',
            'ERROR 400 Client Error: Bad Request for url',
            'ERROR No such file or directory: models/checkpoints/base.safetensors',
        ], 1)
        self.assertEqual(total, 4)
        self.assertEqual({key: value.count for key, value in groups.items()},
                         {"NODE": 1, "HTTP_400": 2, "MODEL": 1})
        self.assertNotIn("TEST_SECRET", groups["NODE"].examples[0][1])
        self.assertEqual(len(groups["HTTP_400"].examples), 1)

    def test_empty_log(self):
        self.assertEqual(classify([], 3), (0, {}))


if __name__ == "__main__":
    unittest.main()
