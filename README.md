# 抖音短视频自动剪辑流水线

一套用 Python + FFmpeg 搭的「读文案配置 → 自动出竖屏短视频」脚本。

给它一个 `spec.json`（每条口播、每个镜头、配乐），它会：

1. 用 **edge-tts** 生成自然的中文神经语音配音（每种视频可换音色）
2. 按文案的节奏，**自动从素材视频里剪出对应的镜头**；图片也能生成缓慢推近/拉远/平移的镜头
3. 生成带描边的**中文字幕**（ASS 字幕），同时自动导出 **SRT 字幕文件**
4. 可选**裁剪掉素材里的旧字幕区域**（裁切放大）
5. 可选混入 **BGM**（音量、淡入淡出时长可配置）
6. 可选加 **品牌文字角标**、**片尾封面（结束卡）**
7. 拼成 **1080×1920 竖屏 30fps** 成片
8. **批量裂变**：`auto_mix.py` 按素材标签智能配镜头，自动换钩子、打乱素材，批量出多条

> 适合做带货短视频、口播视频的初剪/批量出片。需要自己准备素材、文案、BGM。

## 目录结构

```
douyin-video-pipeline/
├─ README.md
├─ LICENSE                 # MIT
├─ requirements.txt
├─ spec.example.json       # 配置示例（复制成 spec.json 再改）
├─ mix.example.json        # 批量裂变配置示例（复制成 mix.json 再改）
├─ scripts/
│  ├─ build_videos.py      # 主流程：配音→切镜头→字幕→混音→成片
│  ├─ auto_mix.py          # 批量裂变：按标签配镜头，自动换钩子出多条
│  └─ make_cover.py        # 可选：给一帧画面加标题，生成 3:4 封面
├─ input/                  # 放你自己的素材（默认不进 git）
└─ output/                 # 生成的成片（不进 git）
```

## 环境要求

- Python 3.10 及以上
- FFmpeg + ffprobe（需要 `libx264`、`aac`、`libass`、`zoompan`；普通完整版 ffmpeg 都带）
- 网络：edge-tts 需要连微软的语音服务
- 依赖：`pip install -r requirements.txt`（edge-tts、Pillow）

FFmpeg 不在 PATH 时，可以用环境变量指定：

```bat
set FFMPEG=C:\path\to\ffmpeg.exe
set FFPROBE=C:\path\to\ffprobe.exe
```

## 快速开始

```bat
:: 1. 装依赖
python -m pip install -r requirements.txt

:: 2. 把素材（视频或图片）放到 input/ 里，复制配置示例
copy spec.example.json spec.json

:: 3. 改 spec.json：文案、配音、每个镜头用哪条素材的第几秒
:: 4. 跑
python scripts\build_videos.py --spec spec.json
```

生成的成片在 `output/<name>.mp4`。

## spec.json 配置说明

顶层：

| 字段 | 说明 |
|---|---|
| `tts.voice` | edge-tts 音色，如 `zh-CN-XiaoxiaoNeural`（温柔女声）、`zh-CN-YunyangNeural`（沉稳男声）、`zh-CN-XiaoyiNeural`（活泼女声） |
| `tts.rate` | 语速，如 `+6%` |
| `tts.gap` | 每句之间的停顿秒数（默认 0.18） |
| `tts.tail` | 最后一句后面的留白（默认 0.5） |
| `crop` | 可选的裁切参数 `w:h:x:y`，用于裁掉素材上烧死的旧字幕（见下方说明）。不需要就删掉这个字段 |
| `videos` | 成片列表，每个元素是一条视频 |

每条视频（`videos[]`）：

| 字段 | 说明 |
|---|---|
| `name` | 输出文件名（不含扩展名） |
| `sources` | 素材池：`{"1": "input/xxx.mp4", ...}`，路径相对于 spec.json 所在目录；可以是视频（.mp4）或图片（.jpg/.jpeg/.png/.webp/.bmp） |
| `tag` | 可选，画面顶部的小标签文字（显示到正片结束） |
| `brand` | 可选，品牌文字角标：`{"text": "示例品牌", "position": "top_right", "size": 44, "opacity": 0.85, "color": "#FFFFFF"}`（详见下方） |
| `bgm` | 可选：`{"file": "bgm/xxx.mp3", "offset": 0, "volume": 0.12, "fade_in": 0.6, "fade_out": 1.0}`。文件不存在会自动跳过 |
| `end_card` | 可选，片尾封面：`{"image": "output/cover.jpg", "duration": 2.0, "motion": "none"}`（详见下方） |
| `beats` | 分句/分镜列表 |

每个 beat：

| 字段 | 说明 |
|---|---|
| `say` | 配音念的文字（可写「三零四」让语音读得自然） |
| `sub` | 画面上显示的字幕，`\n` 换行（可与 say 不同，如显示「304不锈钢」） |
| `source` | 用哪个素材（`sources` 的 key） |
| `start` | 从素材的第几秒开始剪（秒，可小数） |
| `motion` | 仅图片镜头：运镜 `in`（推近，默认）/ `out`（拉远）/ `left` / `right`（平移）/ `none`（静帧） |
| `fit` | 仅图片镜头：`cover` 铺满裁切（照片默认）/ `contain` 完整居中留背景（透明 PNG 默认） |
| `background` | 仅图片镜头：`contain` 时的背景色，默认 `#FFFFFF` |

镜头长度不是手填的：**自动等于这一句配音的时长 + gap**，所以字幕/画面/声音能对上。

字幕除了烧进视频，还会自动导出 `output/<name>.srt`（UTF-8，时间轴和烧录字幕一致，不含片尾封面段），可以直接拖进剪映等剪辑软件二次编辑。

## 裁掉素材旧字幕

如果素材本身已经烧了字幕，又不想露出来，可以用 `crop` 裁掉下方，再放大填满 1080×1920。
例如 1080×1920 的素材，旧字幕在下半部分，可以用：

```json
"crop": "708:1260:186:0"
```

意思是：从 (186, 0) 开始裁 708×1260 的矩形，然后脚本会把它放大到 1080×1920（9:16）。
裁切位置需要按你的素材字幕位置试一下。不需要裁切就去掉 `crop` 字段。

## 图片素材（图生视频运镜）

`sources` 里也可以放图片（.jpg / .jpeg / .png / .webp / .bmp）。图片镜头**不需要写 `start`**，镜头长度照样按这一句配音的时长自动算，并自动加一点缓慢运镜：

| 字段 | 说明 |
|---|---|
| `motion` | `in` 推近（默认）、`out` 拉远、`left` 向左平移、`right` 向右平移、`none` 静帧 |
| `fit` | `cover` 铺满裁切（照片默认）；`contain` 完整居中放好，留背景色（透明 PNG 默认） |
| `background` | `contain` 时的背景色，默认 `#FFFFFF`，也可写 `#EEF3FB` 或 `white` |

也可以在 `videos[]` 里用 `image_motion` / `image_fit` / `image_background` 设这条视频的默认值，beat 里的同名字段优先。

示例：透明底的产品 PNG 推近 → 照片铺满并左移 → 产品图拉远收尾：

```json
{
  "sources": {
    "product": "input/product.png",
    "photo": "input/scene.jpg"
  },
  "beats": [
    {"say": "先看产品。", "sub": "银色圆口眉夹", "source": "product", "motion": "in"},
    {"say": "再看使用场景。", "sub": "平时就这么用", "source": "photo", "motion": "left", "fit": "cover"},
    {"say": "最后拉远收尾。", "sub": "点左下角看看", "source": "product", "motion": "out", "background": "#EEF3FB"}
  ]
}
```

注意：`crop` 只对视频素材生效；图片用 `fit` 控制铺放方式。图片运镜只是缓慢推拉/平移，不是 AI 动画。

## 品牌角标与片尾封面（可选）

### 品牌文字角标

在 `videos[]` 里加 `brand`：

```json
"brand": {"text": "示例品牌", "position": "top_right", "size": 44, "opacity": 0.85, "color": "#FFFFFF"}
```

| 字段 | 说明 |
|---|---|
| `text` | 角标文字（也可以直接写 `"brand": "示例品牌"` 作为简写） |
| `position` | `top_left` / `top_right`（默认）/ `bottom_left` / `bottom_right` |
| `size` | 字号，默认 44 |
| `opacity` | 不透明度 0–1，默认 0.85 |
| `color` | 颜色 `#RRGGBB`，默认 `#FFFFFF` |

角标默认显示到正片结束；片尾封面默认不叠（想保留就设 `end_card.keep_overlays = true`）。这是文字角标，不是图片 logo。

### 片尾封面（结束卡）

可以先用 `scripts/make_cover.py` 生成封面，再在 `videos[]` 里加：

```json
"end_card": {"image": "output/cover.jpg", "duration": 2.0, "motion": "none"}
```

- `image`（必填）：封面图片路径（视频素材/图片都支持的类型，但这里通常用 jpg/png）
- `duration`：片尾停留秒数，默认 2.0
- `motion`：可选 `in` / `out` / `left` / `right` / `none`（默认 `none`，静止）
- 也可以用 `fit`（默认 `cover` 铺满）、`background`（`contain` 时的背景色）
- 片尾接在正片配音结束之后，**正片字幕不会盖到片尾**；`tag` / `brand` 默认也到正片结束就停，不会和封面自带的文字打架。想让它们继续显示，加 `"keep_overlays": true`。音轨是静音。
- 成片总时长 = 正片时长 + 片尾时长。

## 批量裂变：auto_mix.py（按标签智能配镜头）

`build_videos.py` 是「一条一条写配置」；`auto_mix.py` 是上层的批量裂变器：**给一堆带标签的素材 + 钩子库，它自动换钩子、按标签配镜头、打乱素材，批量出多条。**

### 1）素材按标签分类

推荐在 `input/materials/` 下按「画面类型」建子文件夹：

```
input/materials/
├─ hook/      开头钩子镜头
├─ detail/    产品特写、细节
├─ demo/      使用 / 手法演示
└─ cta/       结尾定格
```

- 子文件夹名 = 标签；`materials` 也可以显式写成 `{"hook": "input/xxx", ...}`（路径可以是文件、文件夹或数组）
- 视频会用 FFmpeg 场景检测自动拆成镜头块（短于 `min_shot` 的碎片丢掉）；图片当作一条候选镜头
- 某句的标签找不到可用镜头时，默认降到任意标签并打印警告；设 `"strict_tags": true` 就直接报错

### 2）写 `mix.json`（完整例子见 `mix.example.json`）

| 字段 | 说明 |
|---|---|
| `name` | 输出前缀（生成 `<name>_01.mp4`…） |
| `count` | 要几条（命令行 `--count` 可覆盖） |
| `seed` | 随机种子，同种子结果可复现 |
| `materials` | 素材标签池：文件夹 或 `{"hook": "...", "detail": "..."}` |
| `hooks` | 钩子库 `[{"say": "...", "sub": "...", "tag": "hook"}, ...]`，每条视频轮换抽一个 |
| `body` | 正文句子，每句带 `tag`（对照素材标签）；默认按原顺序 |
| `cta` | 结尾句 `{say, sub, tag}` |
| `shuffle_body` | `true` 时正文句序也会被打乱（默认 false） |
| `scene_threshold` | 场景切换阈值，默认 0.32（越大切得越少） |
| `min_shot` | 最小可用镜头秒数，默认 1.0 |
| `crop` / `tts` / `video` | 同 `spec.json`；`video` 里可放 `brand` / `bgm` / `end_card` 等 |

> `hooks` / `body` / `cta` 里的 `tag` 要和素材标签对得上。这里的标签来自你的素材文件夹名 / `materials` 配置，不是从画面像素自动识别出来的。

### 3）运行

```bat
python scripts\auto_mix.py --config mix.json
python scripts\auto_mix.py --config mix.json --count 10
python scripts\auto_mix.py --config mix.json --dry-run
```

- 输出：`output/<name>_01.mp4`、`output/<name>_01.srt`…，以及 `output/<name>_variants.csv`（每条用了哪个钩子、哪些镜头、起点）
- 生成的完整 spec 在 `work/auto_mix/<name>/generated_spec.json`，想手工改某条可以改它再用 `build_videos.py` 跑
- 选镜头规则：只在对应标签的候选池里挑；同一条里尽量不重复同一个镜头块、尽量不连续用同一个文件；视频在镜头块内随机取起点；钩子轮换时尽量不连续重复
- 重复的句子会走 `work/_tts_cache/` 的 TTS 缓存，同音色 / 同语速 / 同文字只合成一次

**已知限制**：它不会「看懂」画面内容，标签来自你的素材文件夹名 / `materials` 配置；它做的是标签匹配 + 随机组合，不是 AI 语义理解。

## BGM 与版权

- 配置：`"bgm": {"file": "bgm/xxx.mp3", "offset": 0, "volume": 0.12, "fade_in": 0.6, "fade_out": 1.0}`
  - `volume`：BGM 音量 0–1（默认 0.12，相对口播）
  - `fade_in` / `fade_out`：淡入/淡出秒数（默认 0.6 / 1.0，写 0 关闭）
- BGM 文件不存在时会自动跳过
- 请用你有权使用的音乐；**不要把有版权的 mp3 直接提交进仓库**
- 示例里提到的音乐只作参考（不随仓库分发），比如 Kevin MacLeod 的曲子来自 incompetech.com，CC BY 4.0，使用时需要署名
- 在 README 或视频简介里保留音乐署名

## 封面（可选）

```bat
python scripts\make_cover.py --bg input\frame.png --out output\cover.jpg ^
  --title "第一行大标题" --title2 "第二行副标题" --pill "品牌名" --tag "底部小字"
```

生成 1080×1440（3:4）的封面，字体默认用 Windows 自带的微软雅黑粗体（`C:\Windows\Fonts\msyhbd.ttc`，可用 `--font` 指定别的）。

## 已知限制

- 视频生成靠的是**真实素材剪辑 + 静态图运镜**，不是 AI 视频生成模型；AI 人像/场景需自己另备
- edge-tts 的语音是合成音，不是真人录音
- 自动切镜头是简单的「按时间切 + 拼接」，没有智能转场、没有画面理解
- 成片是 H.264 + AAC 的 MP4，字幕用 ASS 烧进画面，同时导出 SRT 文件

## 许可证

MIT，详见 [LICENSE](LICENSE)。随便用、改、商用，保留版权声明即可。

## 致谢

- [edge-tts](https://github.com/rany2/edge-tts) —— 微软 Edge 的在线语音合成
- [FFmpeg](https://ffmpeg.org/) —— 音视频处理
- 字体：Microsoft YaHei（系统自带）

## 参与贡献

欢迎提 Issue 或 Pull Request！

- 提问题 / 提需求：开一个 Issue，说清你的环境（Python、FFmpeg、系统版本）和遇到的问题
- 想改代码：先 **Fork** → 建分支 → 提交 → 发起 **Pull Request** → 等 Review → Merge
- 详细步骤和提交约定见 [CONTRIBUTING.md](CONTRIBUTING.md)

> 注意：不要提交 API key、账号、客户数据或公司素材；素材/音乐/字体请自备。

## 更新日志

- **2026-12-18** — 新增 `auto_mix.py` 批量裂变（按标签智能配镜头、轮换钩子、随机起点、批量出多条 + 变体清单）；新增 `mix.example.json`；重复文案走 TTS 缓存
- **2026-12-18** — 修复片尾封面默认叠加 `tag` / `brand` 可能与封面文字重叠的问题：现在默认到正片结束即停，需要时用 `end_card.keep_overlays: true` 保留
- **2026-12-18** — 新增 SRT 字幕自动导出；可选 `brand` 品牌文字角标、`end_card` 片尾封面；BGM 支持 `fade_in` / `fade_out` 配置
- **2026-12-18** — 新增图片素材支持：`sources` 可放图片，`motion` / `fit` / `background` 控制推近/拉远/平移、铺满/留边与背景色；透明 PNG 默认自动居中不裁切
- **2026-12-18** — 初始公开版本：`build_videos.py`（配音、切镜头、字幕、BGM）、`make_cover.py`（封面），新增贡献指南
