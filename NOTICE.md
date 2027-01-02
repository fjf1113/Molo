# Third-party Components & Attribution

Molo-MomentLog's integrated release is licensed for **noncommercial use only** (PolyForm Noncommercial 1.0.0 / CC BY-NC 4.0; see `LICENSE`).
It builds upon and acknowledges the following open-source projects — each upstream component retains its own license:

| Component | Where | Source | License |
|---|---|---|---|
| **Yuyin (余音)** (core inspiration; original iOS capture app, local server & ASR pipeline base) | `app/ios/`, `server/`, `asr/`, `firmware/` | https://github.com/leemingynng-create/yuyin | MIT |
| **Teletine** (enclosure ergonomics & physical switch inspiration) | referenced in `hardware/` | https://github.com/JeffreyJiaruiYang/teletine | PolyForm Noncommercial / CC BY-NC 4.0 |
| Omi "Friend" firmware v1.0.4 (base of `firmware/` patch) | `firmware/` | https://github.com/BasedHardware/omi | MIT |
| sherpa-onnx runtime | pip dependency | https://github.com/k2-fsa/sherpa-onnx | Apache-2.0 |
| Qwen3-ASR 0.6B (ONNX export) | downloaded by `scripts/models.sh` | https://github.com/QwenLM/Qwen3-ASR | see upstream |
| SenseVoice Small | downloaded | https://github.com/FunAudioLLM/SenseVoice | see upstream |
| Silero VAD | downloaded | https://github.com/snakers4/silero-vad | MIT |
| pyannote segmentation 3.0 | downloaded | https://huggingface.co/pyannote/segmentation-3.0 | MIT |
| 3D-Speaker ERes2Net (speaker embedding) | downloaded | https://github.com/modelscope/3D-Speaker | see upstream |
| Zipformer audio tagging (AudioSet) | downloaded | https://github.com/k2-fsa/sherpa-onnx/releases/tag/audio-tagging-models | see upstream |
| GTCRN speech enhancement | downloaded | https://github.com/Xiaobin-Rong/gtcrn | see upstream |
| FireRedASR (optional checker) | downloaded with `--with-checker` | https://github.com/FireRedTeam/FireRedASR | see upstream |
| wavesurfer.js 8.1.1 | `server/admin/vendor/` | https://github.com/katspaugh/wavesurfer.js | BSD-3-Clause |
| FullCalendar 6.1.22 | `server/admin/vendor/` | https://github.com/fullcalendar/fullcalendar | MIT |
| **Three.js r187** (Copyright © 2010–2026 three.js authors) | bundled in `app/ios/Molo/pendant3d.js` | https://github.com/mrdoob/three.js | MIT |
| **Ma Shan Zheng** (马善政毛笔楷书，Google Fonts) | bundled in `app/ios/Molo/Fonts/MaShanZheng-Regular.ttf` (`OFL-MaShanZheng.txt`) | https://github.com/google/fonts/tree/main/ofl/mashanzheng | SIL OFL 1.1 |
| **ZCOOL KuaiLe** (站酷快乐体，Google Fonts) | bundled in `app/ios/Molo/Fonts/ZCOOLKuaiLe-Regular.ttf` (`OFL-ZCOOLKuaiLe.txt`) | https://github.com/google/fonts/tree/main/ofl/zcoolkuaile | SIL OFL 1.1 |
