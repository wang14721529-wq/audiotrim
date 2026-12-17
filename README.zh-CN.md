# audiotrim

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

需要 Python 3.8+ 和 PATH 中的 `ffmpeg`(也可 `--ffmpeg 路径` 或环境变量 `FFMPEG`)。**不需要 ffprobe**。

```bash
pip install .
```

## 用法

```bash
audiotrim analyze 音乐目录                         # 只看会怎么裁,不写文件
audiotrim process 音乐目录 -o 处理后                # 裁剪 + 统一到 -16 LUFS
audiotrim process 音乐目录 -o out --no-trim --format flac   # 只统一响度
audiotrim process in -o out --head-db -50 --tail-db -55     # 安静的钢琴曲,放低阈值
```

建议先 `analyze`,抽几首试听,确认边界合适后再批量处理。MP3 无法保存 24-bit,需要 24-bit 请用 WAV/FLAC。

## 开发

```bash
pip install -e .[dev]
pytest      # 没有 ffmpeg 时端到端测试会自动跳过
```

## 许可证

MIT
