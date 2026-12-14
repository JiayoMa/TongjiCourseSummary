# 架构与关键决策

本文记录实现过程中由实测得出、且容易踩坑的结论。修改相关代码前建议先读。

## 数据链路

```
课程页 ──> 课程详情接口 ──> 讲次列表(sub_id)
                              │
                              ▼
                        播放地址接口(需 token)
                              │
                              ▼
                        视频直链(无需鉴权)
                              │
                              ▼
                    PyAV 流式解码 ──> 音轨(内存) ──> WAV
                              │                    │
                              │                    ▼
                              │              归一化 ──> FunASR ──> 文本+时间戳
                              ▼
                       视频数据不落盘
```

## 决策 1：为什么用 PyAV 而不是 ffmpeg 命令行

- 目标环境往往没有 sudo，装不了系统 ffmpeg。
- PyAV 内置解码器，纯 pip 安装即可。
- 可直接 `av.open(http_url)` 流式解码，无需先下载整段视频。

代价：PyAV 的 HTTP 层对请求头敏感，见决策 2。

## 决策 2：必须显式设置 User-Agent

`av.open(url)` 使用默认 UA 时，CDN 会返回非媒体内容，PyAV 抛：

```
InvalidDataError: Invalid data found when processing input
```

同一 URL 用 curl 访问却正常（200 / 206）。原因不在链接，而在请求头。

**结论**：始终传 `options={"user_agent": ..., "referer": ...}`。

## 决策 3：为什么选 FunASR 而不是 whisper

| | faster-whisper large-v3 | FunASR Paraformer |
|---|---|---|
| 模型来源 | HuggingFace | ModelScope |
| 国内可达性 | 实测 HF 直连约 395 B/s，镜像 0 B/s，**实际不可用** | 约 18 MB/s |
| 中文表现 | 通用模型 | 中文专用，标点与时间戳原生输出 |
| 依赖 | CTranslate2 | PyTorch |

模型下载通道的可达性是硬约束，不是偏好问题。

## 决策 4：归一化必须设增益上限

录播教室麦克风增益普遍偏低，实测原始音频：

- float 值域仅 ±0.008（对应 int16 的 ±260）
- 直接送 VAD 会被判定为静音，转写返回空文本

但归一化本身有风险：**对真正无声的音频做大幅放大，会把底噪抬成"伪语音"**，
ASR 会输出大量重复幻觉文本（实测得到整段"个个个个…"）。

因此：

- `max_gain` 默认 4.0，不设更高
- 转写前先判断原始峰值，低于 `silence_peak_threshold` 直接报错，不做无谓放大

## 决策 5：转写前先做"体检"

不同讲次的录播质量差异可能极大。实测两门课的同一周：

| 课程 | 峰值 | 判定 |
|---|---|---|
| 课程 A | 3400–6900 | 正常 |
| 课程 B | ~200 | 全程无语音 |

课程 B 属于录播设备未采到声音，任何 ASR 都无法恢复。
因此 `probe` 子命令与 `check_media` 会在转写前采样多个时间点，先判断是否值得处理。

## 决策 6：ASR 后端做成可插拔

工具的使用者硬件条件差异很大：有人有 4090，有人只有轻薄本。
把转写绑定在单一后端上，等于把一半用户挡在门外。

因此 ASR 层抽象为 `ASRBackend` 协议，只要求实现一个方法：

```python
def transcribe(self, wav_path, audio_sec) -> TranscriptResult
```

两个实现：

| 实现 | 文件 | 依赖 | 适用 |
|---|---|---|---|
| `LocalFunASR` | `src/asr/local.py` | funasr + torch + GPU | 有显卡 |
| `OpenAICompatibleASR` | `src/asr/cloud.py` | requests + API key | 无显卡 |

`create_backend(cfg)` 按 `config.asr_backend` 返回实例，上层 `pipeline` 不感知具体实现。

**云端后端的两个实现细节**（`src/asr/cloud.py`）：

1. **必须切片**。服务商普遍限制单文件 25 MB，而 2 小时 16k 单声道音频约 230 MB，
   直传会 413。默认按 10 分钟切片（约 19 MB），切完立即清理临时文件。
2. **时间戳降级**。先请求 `response_format=verbose_json` 拿句级 segments；
   若服务商不支持（返回 400/415），退化为按切片起点估算，精度为切片粒度。
   这条降级路径是必要的——多数国产服务只返回纯文本。

## 决策 7：取播放地址的鉴权限制

播放地址接口需要 `Authorization: Bearer <token>`，token 存于浏览器 cookie `_token`。

已知的失败尝试（不建议重复）：

- 伪造 Referer / Origin / User-Agent → 403
- 视频目录遍历 → nginx 403
- Chrome cookie 文件直接读取 → 被浏览器独占锁（Win32 共享模式、SQLite immutable 均失败）
- 地址栏 `javascript:` 注入 → 被浏览器拦截
- 截图 OCR 读取 32 位哈希 → 漏字符导致 404

**结论**：token 必须由使用者显式提供（控制台复制），这是设计约束而非缺陷。

## 已知限制

- 术语识别错误：专业词汇（如 DBSCAN、AutoEncoder、ARIMA）易被误识，需靠 `hotwords` 改善。
- 单讲音频需完整落盘后才能转写；长课占用临时空间约 100 MB/小时。
- 未做多进程并行；GPU 显存允许时可改造为队列消费以提升吞吐。
