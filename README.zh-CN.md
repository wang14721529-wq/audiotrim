# audiotrim

[![CI](https://github.com/wang14721529-wq/audiotrim/actions/workflows/ci.yml/badge.svg)](https://github.com/wang14721529-wq/audiotrim/actions)
[![PyPI](https://img.shields.io/pypi/v/audiotrim.svg)](https://pypi.org/project/audiotrim/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[English](README.md) | **简体中文**

批量裁掉音频**开头和结尾**的无用部分,并把所有曲目统一到**同一响度**(EBU R128)。
只依赖 `ffmpeg`,无 Python 第三方依赖。

## 为什么要自己做

网上常见的写法是 `silenceremove=...stop_periods=-1`。它会把**整首曲子里所有的静音**都删掉,
不只是结尾:乐句之间的休止符消失、音符被强行拼在一起,拼接点还会有咔哒声。

`audiotrim` 的做法:

1. 解码后按 10ms 计算 RMS 包络;
2. 找到第一个和最后一个真正的声音(默认头 −40dB、尾 −45dB);
3. 用精确的 `atrim` **只裁两端**,保留 0.15 秒起音余量和 0.3 秒自然衰减;
4. 切点加短淡入淡出,避免爆音;
5. **在裁剪之后**做两遍 `loudnorm`(裁剪会改变响度),命中目标响度。

原文件永不修改,结果输出到单独目录。

## 安装

需要 Python 3.9+ 和 PATH 中的 `ffmpeg`(也可 `--ffmpeg 路径` 或环境变量 `FFMPEG`)。**不需要 ffprobe**。

```bash
pip install audiotrim
# 或从源码安装
pip install .
```

## 用法

```bash
audiotrim analyze 音乐目录                         # 只看会怎么裁,不写文件
audiotrim inspect-noise 音乐目录 --json            # 只读诊断首尾噪声 RMS dB 与频谱平坦度 (SFM)
audiotrim process 音乐目录 -o 处理后 --workers 4    # 裁剪 + 统一到 -16 LUFS（支持多线程并发）
audiotrim process 音乐目录 -o out --no-trim --format flac   # 只统一响度
audiotrim process in -o out --head-db -50 --tail-db -55     # 安静的钢琴曲,放低阈值
```

建议先 `analyze`,抽几首试听,确认边界合适后再批量处理。MP3 无法保存 24-bit,需要 24-bit 请用 WAV/FLAC。

### `inspect-noise` 频谱平坦度（SFM）参考阈值

| 录音场景 | 常见首尾 RMS | 频谱平坦度（SFM） | 建议阈值策略 |
| --- | --- | --- | --- |
| 棚录 / 播客干净人声 | `< -50 dB` | `< 0.25` | 默认 `--head-db -40 --tail-db -45` 即可 |
| 现场房间 / 空调底噪 | `-48 … -35 dB` | `0.25 … 0.50` | 适当抬高阈值（如 `-35 / -38`）避免底噪误留 |
| 掌声 / 明显嘶声 | `> -35 dB` | `> 0.50` | 先用 `analyze` 核对起止点再批量 `process` |

## 开发

```bash
pip install -e .[dev]
pytest      # 没有 ffmpeg 时端到端测试会自动跳过
```

## 路线图（Roadmap）

对应追踪于 [GitHub Issues](https://github.com/wang14721529-wq/audiotrim/issues)：

- [#1](https://github.com/wang14721529-wq/audiotrim/issues/1) — 新增只读 `audiotrim inspect-noise` 子命令，输出首尾 RMS dB 与频谱平坦度（SFM）
- [#2](https://github.com/wang14721529-wq/audiotrim/issues/2) — 新增 `--workers N` 并发批量处理支持

## 许可证

MIT
