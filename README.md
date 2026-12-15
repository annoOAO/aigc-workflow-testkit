
# aigc-workflow-testkit

在 8 GB 显存上用 ComfyUI 做图时，一套工作流常常包含基础采样、多 LoRA、低降噪二采、4× 超分和蒙版重绘。改几轮参数之后，保存的 JSON、提示词和失败日志很难放在一起回看。这个仓库提供三个独立命令，用于检查提示词、存档采样参数和整理失败案例。

三个脚本都只用 Python 标准库，支持 Python 3.10+。在 Windows PowerShell 中进入仓库根目录后即可运行。样例中的底模、LoRA 文件名和日志凭据均为演示值，复跑检查只需要仓库里的文本文件。

## 1. 导出工作流参数

```powershell
python -X utf8 workflow_param_exporter.py --help
python -X utf8 workflow_param_exporter.py samples/workflow_api.json samples/workflow_editor.json --out-dir results
```

脚本接受普通工作流 JSON 和 API 格式 JSON，可以一次读多个文件。每个采样节点输出一行，通过连接向上查找底模、多 LoRA 及各自的 model/CLIP 权重、正负提示词、采样输入尺寸，并记录 steps、CFG、sampler、scheduler、denoise、seed 和前后关联的缩放节点。蒙版重绘如果另有采样节点，也会单独出一行。

样例对比了两份文件中的二采节点 9：

| 导出格式 | 二采输入 | Denoise | 步数 | 输入缩放算法 | coat_detail 的 model 权重 |
| --- | --- | ---: | ---: | --- | ---: |
| API | 768 × 1088 | 0.22 | 12 | bislerp | 0.35 |
| 普通 | 768 × 1088 | 0.30 | 14 | bicubic | 0.50 |

两份样例在二采后都接了 `4x-UltraSharp.pth`。完整结果见 [CSV](samples/expected/workflow_params.csv) 和 [Markdown 对照表](samples/expected/workflow_params.md)。

- CSV 使用 UTF-8 BOM，便于 Windows Excel 导入。长 seed 建议在 Excel 里按文本列导入，以保留全部数字。可能触发电子表格公式的文本会加单引号前缀。
- 尺寸指采样输入，输出超分单独记录模型、算法、倍率或节点里保存的目标尺寸。依赖外部图片或运行结果的尺寸留空。`KSamplerAdvanced` 的 `start_at_step` 和 `end_at_step` 单独保留，`denoise` 字段按文件实值读取。
- 支持普通图的两种连线表示、标准子图连线、常见 Primitive 和 Reroute，以及 `KSampler`、`KSamplerAdvanced`、`SamplerCustom` 和 `SamplerCustomAdvanced`。新版本组件与自定义节点可能有自己的控件顺序、动态表达式和子图代理控件。这些值可能需要改用 API 导出或根据实际节点追加映射。导出值来自保存的文件，运行时随机种子以实际记录为准。
- 缺失字段在 CSV 里留空，在 Markdown 中显示为 `—`。批量处理遇到坏文件会提示并继续，若至少有一个成功文件仍会输出结果，退出码为 `2`。

## 2. 检查提示词

```powershell
python -X utf8 prompt_conflict_checker.py --help
python -X utf8 prompt_conflict_checker.py samples/prompt.txt --trigger rain_style --trigger coat_detail --stale old_mira --max-tags 16 -o results/prompt_report.md
```

输入 UTF-8 纯文本。可以写成逗号分隔的标签，也可以用 `[角色/名字]`、`[场景]`、`[镜头]`、`[材质]`、`[负向]` 显式分块。多个角色分别写块，块内才比较角色属性。没有标题时按词表归类，未命中的标签保留在「未分块」。单独保存的负向词可通过 `--negative neg.txt` 追加。空行及以 `#` 开头的行会被忽略。

样例输出 23 个标签、8 条发现。其中 `(black hair:1.2)` 和「银发」在同一角色块触发发色冲突，`blue eyes` 和负向「蓝眼」命中正负重复。样例还包含重复的 `rain_style`、缺失的 `coat_detail` 和残留的 `old_mira`。见 [提示词报告](samples/expected/prompt_report.md)。

- 用 `--trigger` 指定 LoRA 说明中要求的触发词，用 `--stale` 指定替换角色后需要清理的旧词。这两个选项均可重复传入。匹配基于归一化标签，忽略大小写、下划线与空格的差别及常见外层权重。
- 阈值可用 `--min-tags`、`--max-tags`、`--max-chars` 调整，字符和标签数分别按正负向统计。括号里的逗号不拆分，所以组合权重标签只计一项。这些阈值适用于文本检查，实际 token 数取决于模型的 tokenizer。
- 发色、瞳色和整套服装使用中英词表。多色头发、刻意叠穿也可能触发提示，未列入词表的同义词和复杂自然语言关系可能漏报。
- 交互式终端默认检测颜色支持。`--color never` 可关闭颜色。自动化任务可以加 `--fail-on conflict` 或 `--fail-on any`，达到阈值时先写报告，再返回 `1`。

## 3. 分类日志

```powershell
python -X utf8 log_classifier.py --help
python -X utf8 log_classifier.py samples/comfyui_proxy.log --max-examples 3 -o results/log_report.md
```

脚本逐行读取 ComfyUI 或代理日志。每行保留一个优先命中的原因类别，HTTP 400/500 另行统计，因此类别计数之和可能超过错误行数。报告为每类保留带行号的证据、可能原因、排查建议和待补的复现信息。缺少明确特征的错误行归为 `UNCLASSIFIED`。

样例共 13 行，命中两条模型路径问题，以及各一条 OOM、依赖缺失、节点校验、端口占用、代理错误、HTTP 400、HTTP 500 和待归类错误。见 [问题报告草稿](samples/expected/log_report.md)。

- 默认读取 UTF-8，可指定 `--encoding gb18030` 或 `--encoding utf-16`。`--max-examples 0` 只统计，不保留摘录。
- 摘录默认遮盖常见的凭据字段及用户主目录名。复杂日志格式的敏感内容可能漏检，分享报告前可检查摘录，原始日志保留在原路径。
- 规则匹配提供排查方向。代理状态和后端 traceback 需要按请求时间或 ID 对照，才能确认同一次故障的根因。

## 复现测试

```powershell
python -X utf8 -m unittest discover -s tests -v
```

测试用临时目录运行三个 CLI，把生成结果与 `samples/expected/` 对照。额外覆盖子图连线、断链和循环、零值采样参数、坏 JSON、多人分块、单独负向文件、GB18030、HTTP 与错误原因重叠以及凭据遮盖。三个命令正常处理返回 `0`，参数、输入输出或解码错误返回 `2`。

## 已知报错与修复记录

| 可复现现象 | 当前处理和排查方式 |
| --- | --- |
| 二采步数正确，但对照表把最后的 4× 超分也记到首采 | 下游查找到下一采样节点即停止。样例验证 4× 模型只从二采节点向下出现。 |
| 工作流连线引用缺失，或重新接线出现循环 | 循环保护与断链提示保留能读取的字段。按 stderr 中的节点或连接 ID 检查相应节点。 |
| 「蓝眼」和 `blue_eyes` 看起来不同，实际同时写进正负向 | 已加入标签归一化和基础发色、瞳色别名。多人样例也验证角色块之间不会误判为同一人的属性冲突。 |
| `POST /prompt` 返回 400，响应正文还包含节点错误 | 状态与原因分别计数，支持访问日志和常见 ComfyUI 校验短语。用报告中的节点 ID 对照 API JSON。 |
| 模型列表没有保存时的模型，或 8 GB 环境在超分阶段 OOM | 报告分别归类为 `MODEL` 和 `OOM`，保留模型字段或异常片段。补记模型路径、节点 ID、输入尺寸和显存峰值后再复跑。 |
| Windows 导出的日志无法按 UTF-8 解码 | 明确报告解码错误。核对日志工具的保存编码后，用 `--encoding` 重新读取。 |

许可证见 [BSD Zero Clause License](LICENSE)。
