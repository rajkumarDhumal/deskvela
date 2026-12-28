# Local model benchmarks

Measured on 25 December 2026 with `tools/benchmark.py`, one configuration at a time, on mains power,
with Brave and VS Code open. Ollama 0.40.26, text-only variants,
thinking off, automatic GPU offload. Speed is the median of three 160-token replies.

| Model (Q4_K_M) | Context | KV cache | Load | First text | Speed | Long prompt: first text / speed | GPU part | RAM added (peak) |
|---|---|---|---|---|---|---|---|---|
| 4B | 4096 | f16 | 9.6 s | 0.42 s | 22.1 tok/s | 1.6 s / 19.1 | 2.1 of 3.2 GB | 2.1 GB |
| **4B (default)** | **8192** | **f16** | 15.0 s | 0.42 s | **21.5 tok/s** | 3.0 s / 17.1 | 2.1 of 3.4 GB | 2.2 GB |
| 9B | 4096 | f16 | 15.8 s | 1.51 s | 5.0 tok/s | 3.8 s / 6.1 | 2.1 of 5.6 GB | 4.3 GB |
| 9B | 8192 | f16 | 16.8 s | 1.55 s | 5.5 tok/s | 6.8 s / 5.4 | 2.1 of 5.7 GB | 4.4 GB |
| 9B | 4096 | q8_0 | 17.4 s | 1.57 s | 5.8 tok/s | 3.8 s / 7.6 | 2.1 of 5.5 GB | 4.4 GB |

Average load while generating was 66-72% CPU and 44-54% GPU. Peak VRAM was 3.5-3.7 of 4.0 GB.

## Conclusions
- 9B stays below the agreed 6 tokens/s, so 4B is the default. 9B can be selected in the app.
- 8K context costs 4B almost nothing.
- The vision part of the model takes several hundred MB of VRAM. With it, 14 of 33 layers of 4B fit
  on the GPU; without it, 24 do.

## Not measured, or unexplained
- The very first 4B run took 110 s to load and 90 s for the first text. That was with the vision
  part, during the 9B download and a disk clean-up. The cause is not confirmed.
- One trial run dropped to 5 tokens/s on the long prompt while the GPU clock fell to 210 MHz. It did
  not happen again.
- Not tested: Brave closed, battery power, thinking on, answer quality of 4B against 9B, and manual
  layer counts (about 0.4 GB of VRAM stayed free).
