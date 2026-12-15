# ComfyUI 问题报告草稿

已读 13 行。统计按命中行计，同一行可同时命中原因和 HTTP 状态。

## 分类统计

| 类别 | 命中行 |
| --- | ---: |
| 显存或内存不足 (OOM) | 1 |
| 依赖或运行库缺失 (DEPENDENCY) | 1 |
| 模型或 LoRA 路径 (MODEL) | 2 |
| 节点连接或参数校验 (NODE) | 1 |
| 监听端口占用 (PORT) | 1 |
| 连接或代理转发 (PROXY) | 1 |
| HTTP 400 (HTTP_400) | 1 |
| HTTP 500 (HTTP_500) | 1 |
| 待人工归类 (UNCLASSIFIED) | 1 |

## 显存或内存不足 (OOM)

### 现象

- 第 3 行 · <code>2026-12-10T20:02:12 ERROR torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 512.00 MiB.</code>

### 可能原因

加载权重或生成中间张量时，设备或主机内存分配可能失败。

### 排查建议

定位失败节点，检查 GPU 峰值与主机内存。保持 seed，逐次降低尺寸、batch 或放大输入，确认哪一步触发。

### 待补复现信息

- [ ] GPU 型号与显存、Torch/CUDA、失败节点、尺寸与 batch、超分倍率及显存峰值
- [ ] 预期结果、实际结果、出现频率和最小复现步骤

## 依赖或运行库缺失 (DEPENDENCY)

### 现象

- 第 5 行 · <code>2026-12-10T20:03:03 ERROR ModuleNotFoundError: No module named &#x27;insightface&#x27;</code>

### 可能原因

当前 Python 环境可能缺少自定义节点依赖，或二进制包版本不兼容。

### 排查建议

确认启动 ComfyUI 的 Python 路径，对照相关节点的依赖说明及 Torch/CUDA 版本检查实际安装。

### 待补复现信息

- [ ] 完整异常链、Python 路径与版本、自定义节点版本、相关包版本
- [ ] 预期结果、实际结果、出现频率和最小复现步骤

## 模型或 LoRA 路径 (MODEL)

### 现象

- 第 6 行 · <code>2026-12-10T20:04:21 lora_name: &#x27;coat_detail.safetensors&#x27; not in [&#x27;rain_style.safetensors&#x27;]</code>
- 第 11 行 · <code>2026-12-10T20:06:12 ERROR FileNotFoundError: [Errno 2] No such file or directory: &#x27;C:\Users\[user]\ComfyUI\models\upscale_models\4x-UltraSharp.pth&#x27;</code>

### 可能原因

保存的文件名可能与当前节点的模型列表或搜索目录不一致。

### 排查建议

核对节点下拉选项、扩展名和 extra_model_paths.yaml，再刷新模型列表。

### 待补复现信息

- [ ] 节点 ID 与类型、脱敏后的相对文件名、模型目录映射、缺失文件类别
- [ ] 预期结果、实际结果、出现频率和最小复现步骤

## 节点连接或参数校验 (NODE)

### 现象

- 第 7 行 · <code>2026-12-10T20:04:21 Required input is missing: latent_image (KSampler 9)</code>

### 可能原因

上游连线、节点类型或参数值可能与当前工作流和节点版本不匹配。

### 排查建议

从 node_errors 或校验信息定位节点，比较输入端类型、必填项与导出的 API payload。

### 待补复现信息

- [ ] 节点 ID、节点版本、脱敏 workflow/API payload、完整校验响应
- [ ] 预期结果、实际结果、出现频率和最小复现步骤

## 监听端口占用 (PORT)

### 现象

- 第 9 行 · <code>2026-12-10T20:05:05 ERROR OSError: [WinError 10048] Address already in use at 127.0.0.1:8188</code>

### 可能原因

目标端口可能已被另一个进程监听。

### 排查建议

用 Get-NetTCPConnection -LocalPort <端口> 查看本地监听 PID，再核对启动参数。

### 待补复现信息

- [ ] 监听地址和端口、占用 PID、ComfyUI 启动参数
- [ ] 预期结果、实际结果、出现频率和最小复现步骤

## 连接或代理转发 (PROXY)

### 现象

- 第 10 行 · <code>2026-12-10T20:05:42 [error] connect() failed (111: Connection refused) while connecting to upstream</code>

### 可能原因

代理可能无法建立上游连接，或上游处理超时、提前断开。

### 排查建议

分别检查本机后端与代理入口是否可达，核对 upstream 地址、端口和超时时间。

### 待补复现信息

- [ ] 代理类型、请求路径、上游地址和端口、同一时刻的两端日志
- [ ] 预期结果、实际结果、出现频率和最小复现步骤

## HTTP 400 (HTTP_400)

### 现象

- 第 8 行 · <code>127.0.0.1 - - [10/Dec/2026:20:04:21 +0800] &quot;POST /prompt HTTP/1.1&quot; 400 194</code>

### 可能原因

请求可能在客户端或服务端校验阶段被拒绝。

### 排查建议

查看响应体里的 error 和 node_errors，核对 POST /prompt 的 JSON 结构和 Content-Type。

### 待补复现信息

- [ ] 方法、路径、脱敏请求体和响应体、是否经过代理
- [ ] 预期结果、实际结果、出现频率和最小复现步骤

## HTTP 500 (HTTP_500)

### 现象

- 第 12 行 · <code>127.0.0.1 - - [10/Dec/2026:20:06:12 +0800] &quot;POST /prompt?token=[REDACTED] HTTP/1.1&quot; 500 87</code>

### 可能原因

服务端或代理处理请求时可能触发未捕获的异常。

### 排查建议

按请求时间或 ID 查找 Python traceback，直接请求后端并比较代理日志。

### 待补复现信息

- [ ] 时间戳或 request ID、异常链、ComfyUI 和代理版本、最小请求
- [ ] 预期结果、实际结果、出现频率和最小复现步骤

## 待人工归类 (UNCLASSIFIED)

### 现象

- 第 4 行 · <code>2026-12-10T20:02:12 ERROR execution error for node 12 ImageUpscaleWithModel</code>

### 可能原因

当前行缺少已知特征，暂时无法判定。

### 排查建议

查看该行前后文和 traceback 末尾，用最小工作流复跑。

### 待补复现信息

- [ ] 异常链、失败节点、触发步骤和运行环境
- [ ] 预期结果、实际结果、出现频率和最小复现步骤
