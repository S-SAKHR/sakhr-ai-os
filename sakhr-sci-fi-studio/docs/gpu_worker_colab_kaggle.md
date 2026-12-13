# Portable External GPU Worker Guide (Colab / Kaggle)

`workers/gpu_runner.py` lets `sakhr-sci-fi-studio` offload heavy keyframe and video generation to ephemeral free-tier GPU notebooks (Google Colab T4/L4 or Kaggle T4x2/P100) while keeping orchestration, SQLite/PostgreSQL persistence, and QA on the lightweight local ARM64 host.

## Supported Models & VRAM Bounds

| Model ID | Modality | Minimum VRAM (No Offload) | With `enable_model_cpu_offload=True` | License Note |
| :--- | :--- | :--- | :--- | :--- |
| `flux-1-schnell` | `keyframe_image` | 12 GB | ~8–12 GB | Apache-2.0 |
| `framepack` | `progressive_video` | 12 GB | ~8–12 GB | Apache-2.0 code; verify base weights |
| `ltx-2.5` | `video_i2v` | 16 GB | ~12–16 GB | Check Lightricks license terms |
| `wan-2.2` | `video_t2v` | 24 GB | ~16 GB | Apache-2.0 (verify repo card) |
| `hunyuanvideo-1.5` | `video_t2v` | 24 GB | ~16 GB | Community license (non-commercial blocked when `commercial_required=True`) |

## Session Timeout Checkpointing & Ephemeral Storage Sync
- `GPUWorkerExecutor` writes `<packet_id>.worker_checkpoint.json` atomically (`os.replace`) after every completed shot.
- If a Colab/Kaggle session disconnects before completion, mount Drive/output volume, re-run the exact same CLI command, and completed shots with existing clips are automatically skipped.
- Sync only the output directory (`clips/`, `frames/`, `<packet_id>.worker_result.json`) back to the studio host—never store `.env` or API secrets inside worker packets.

## CLI Invocation

### Offline CPU Dry-Run (Local / CI)
```bash
python -m workers.gpu_runner \
  --packet ./exports/gpupkt_123.worker_packet.json \
  --output-dir ./worker_outputs \
  --mode dry-run
```

### External CUDA GPU Notebook (`diffusers` mode)
```bash
python -m workers.gpu_runner \
  --packet ./exports/gpupkt_123.worker_packet.json \
  --output-dir /content/drive/MyDrive/sakhr_outputs \
  --mode diffusers \
  --vram-gb 16
```
