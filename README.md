# AudioBookCreator

Convert text files (books, articles) to audiobook audio (WAV/MP3) using the
**VoxCPM2** text-to-speech model (openbmb/VoxCPM2) running locally through
**llama.cpp** (`llama-tts` tool, GGUF quantization by ggml-org).

* Model backbone: `VoxCPM2-Q8_0.gguf` (1.5B parameters, ~1.6 GB)
* Audio encoder / vocoder: `mmproj-VoxCPM2-BF16.gguf` (~2 GB, required)
* Languages include Russian, English, and 28 others
* Runs fully offline, CPU-only (AVX2/AVX-512 accelerated)

## Project layout

```
AudioBookCreator\
├── run_convert.bat          universal run script (text -> WAV [+ MP3])
├── bin\llama-tts.exe        built TTS engine (see tools\build_llama_tts.bat)
├── src\tts_converter.py     main conversion tool (text -> WAV)
├── docs\INSTRUCTIONS.md     detailed manual run instructions
├── output\                  generated audio goes here by default
├── samples\                 put reference voice clips (.wav) here
└── tools\
    ├── build_llama_tts.bat  one-time build of llama-tts.exe (CPU)
    ├── build_gpu_runtime.bat one-time build with NVIDIA GPU support
    ├── wav_to_mp3.py        combine WAV parts / encode MP3 (uses tools\ffmpeg.exe)
    ├── ffmpeg.exe           bundled static ffmpeg
    └── run_*_silent.bat     wrappers that log builds/conversions
```

## Quick start

1. **Build the engine (once):** double-click `tools\build_llama_tts.bat`
   and wait for `BUILD_OK`.
2. **Or just run the converter script** (GPU by default, resumable):
   ```bat
   run_convert.bat "%USERPROFILE%\Downloads\book.txt"   -> output\book.wav + output\book.mp3 (64k mono)
   run_convert.bat "%USERPROFILE%\Downloads\book.txt" --no-mp3   -> WAV only
   ```
   Extra flags pass through: `--speed 0.9`, `--lang en`, `--speaker voice.wav`, `--limit 5000` (test), `--cpu`.
3. **Quick test:**
   ```bat
   python src\tts_converter.py "%USERPROFILE%\Downloads\book.txt" --limit 1000
   ```
4. **Full conversion:**
   ```bat
   python src\tts_converter.py "%USERPROFILE%\Downloads\book.txt" -o output\book.wav
   ```
5. **Full conversion to mp3 with speaker voice clonning:**
   ```bat
   run_convert.bat "book.txt" --speed 0.8 --mp3 --chunk-size 1000    --speaker voice2.wav

Full step-by-step guide (including raw `llama-tts` commands and voice
cloning): see **docs\INSTRUCTIONS.md**.

## Examples

Real-world scenarios, all run from the project folder.

### Example 1 — Convert a book on the GPU, then make an MP3

```bat
:: full conversion, GPU (default), resumable - produces WAV *and* MP3
run_convert.bat "%USERPROFILE%\Downloads\war_and_peace.txt"

:: WAV only (skip the MP3 step)
run_convert.bat "%USERPROFILE%\Downloads\war_and_peace.txt" --no-mp3
```

Result: `output\war_and_peace.wav` (~5 GB for 10 h) and
`output\war_and_peace.mp3` (~280 MB for 10 h).

### Example 2 — Quick test first, then the real run

```bat
:: hear the voice/tempo using only the first 2000 characters (~2 min)
run_convert.bat "%USERPROFILE%\Downloads\book.txt" --limit 2000 -o output\test.wav

:: happy with it? run the whole book (parts from the test are not reused
:: because the output name differs; use the same -o to resume instead)
run_convert.bat "%USERPROFILE%\Downloads\book.txt"
```

### Example 3 — Audiobook with a cloned voice and slower tempo

```bat
:: put a clean 5-15 s recording of the target voice into samples\ first
run_convert.bat "%USERPROFILE%\Downloads\dune.txt" --speaker samples\narrator.wav --speed 0.9
```

### Example 4 — English text

```bat
run_convert.bat article_en.txt --lang en -o output\article.wav
```

### Example 5 — Interrupted conversion (resume)

```bat
run_convert.bat big_book.txt
:: ... power outage / Ctrl+C at chunk 137 of 900 ...
run_convert.bat big_book.txt          :: same command -> continues at chunk 137
```

### Example 6 — CPU-only machine

```bat
run_convert.bat book.txt --cpu
```

### Example 7 — Re-encode or combine chunk parts after the fact

```bat
:: keep the per-chunk WAVs during conversion ...
run_convert.bat book.txt --keep-parts

:: ... then combine + encode later, with a different tempo or bitrate
python tools\wav_to_mp3.py output\book_parts --speed 0.85 --bitrate 32k -o output\book_small.mp3
```

### Example 8 — Raw engine call (no Python), for debugging

```bat
for /d %%D in ("%USERPROFILE%\.cache\huggingface\hub\models--ggml-org--VoxCPM2-GGUF\snapshots\*") do set "MODEL=%%~fD"

bin\cuda\llama-tts.exe -m "%MODEL%\VoxCPM2-Q8_0.gguf" --mmproj "%MODEL%\mmproj-VoxCPM2-BF16.gguf" ^
    -p "Привет! Это проверка синтеза речи." --tts-lang ru -ngl 99 -o output\test.wav
```

### Example 9 — Rebuilding the engine after moving the project or changing the source tree

```bat
set LLAMA_CPP_SRC=D:\src\llama.cpp
tools\build_gpu_runtime.bat
:: wait for BUILD_GPU_OK, then bin\cuda\llama-tts.exe is refreshed in place
```

## Sampling and voice consistency

Synthesis is **deterministic by default**: a fixed `--seed` (1234) plus explicit
`--top-k` and `--top-p` make every run produce (near-)identical audio, which is
essential for long audiobooks where voice consistency across chunks matters.

### Default behavior

```bat
run_convert.bat book.txt
:: uses seed=1234, top-k=40, top-p=0.95 -> reproducible voice
```

The converter also auto-detects `samples\my_voice.wav` as the voice reference
when no `--speaker` is given. Place any clean 5–15 s recording of the desired
voice there once, and every conversion will use it.

### Customizing the voice

```bat
:: explicit voice reference (overrides auto-detection)
run_convert.bat book.txt --speaker samples\other_voice.wav

:: different but still reproducible voice (different seed)
run_convert.bat book.txt --seed 9999

:: random voice each run (not recommended for full books)
run_convert.bat book.txt --random-seed

:: lower top-k for more varied but less consistent output
run_convert.bat book.txt --top-k 20

:: disable top-p (pure top-k sampling)
run_convert.bat book.txt --top-p 1.0
```

### Why this matters

* **Without a seed**, every chunk and every run picks different audio tokens,
  so prosody, intonation and even timbre shift — especially noticeable between
  chapters.
* **Without a speaker reference**, VoxCPM2 falls back to an internal/default
  voice, which varies more. A reference clip anchors the voice to that recording.
* **With both** (fixed seed + speaker reference), the same text produces the
  same audio every time, and different texts sound like the same person reading.

* **Timing report:** every run ends with how long conversion took —
  `tts_converter.py` prints `time spent` (synthesis vs. I/O/concat/stretch)
  and `TOTAL TIME`, `wav_to_mp3.py` prints `encode time`, and
  `run_convert.bat` finishes with `TOTAL RUN TIME: Xh YYm ZZs` for the
  whole WAV+MP3 pipeline.

## Environment variables (variable declarations)

No absolute usernames or drive letters are hardcoded anywhere: scripts
resolve everything from the script's own location (`%~dp0`) and from
standard environment variables that the frameworks themselves use.

| Variable | Used by | Meaning / default |
|---|---|---|
| `%~dp0` | all `.bat` scripts | the folder of the running script — the project root is `%~dp0..` for scripts in `tools\`, so nothing breaks if the project is moved |
| `%USERPROFILE%` | converter, build scripts, docs | Windows home directory; base for the Hugging Face cache, LM Studio folder and example input files |
| `%HUGGINGFACE_HUB_CACHE%` | `src\tts_converter.py` | explicit hub-cache folder (standard `huggingface_hub` variable) — checked **first** |
| `%HF_HOME%` | `src\tts_converter.py` | Hugging Face root; the hub cache is `$HF_HOME\hub` (standard `huggingface_hub` variable) — checked **second** |
| (default) `%USERPROFILE%\.cache\huggingface\hub` | `src\tts_converter.py` | where `huggingface_hub`/`hf download` put models by default — checked **third**; the snapshot hash folder inside `models--ggml-org--VoxCPM2-GGUF\snapshots\` is auto-detected |
| `%LLAMA_CPP_SRC%` | `tools\build_llama_tts.bat`, `tools\build_gpu_runtime.bat` | llama.cpp source tree with VoxCPM2 support; default `%USERPROFILE%\.unsloth\llama.cpp` |
| `%VSROOT%` | build scripts | Visual Studio install root; auto-detected via `%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe` |
| `%LMSTUDIO_DIR%` | `tools\build_gpu_runtime.bat` | LM Studio folder containing the vendored cuBLAS 13 DLLs; default `%USERPROFILE%\.lmstudio` |
| `%CUDA_PATH%` | optional | CUDA Toolkit root (only needed if you build `ggml-cuda.dll` yourself with `-DGGML_CUDA=ON`) |
| `%SYSTEMDRIVE%` / `%USERNAME%` | converter fallback | last-resort scan `C:\Users\*\.cache\huggingface\hub` if the variables above are unset |

Precedence for locating the model (first hit wins):

```
%HUGGINGFACE_HUB_CACHE%  ->  %HF_HOME%\hub  ->  %USERPROFILE%\.cache\huggingface\hub  ->  C:\Users\*\... scan
```

Declare/override them in a command session (temporary) or via
*System Properties -> Environment Variables* (permanent):

```bat
:: examples — only needed if you moved things around
set HF_HOME=D:\ai\models
set LLAMA_CPP_SRC=D:\src\llama.cpp
set LMSTUDIO_DIR=D:\LMStudio
:: check what is active
set HF
set LLAMA_CPP_SRC
```

## Usage tips

* **Long books are safe to interrupt.** Finished chunks are stored in
  `output\<name>_parts\`; re-running the exact same command resumes where it
  stopped. Use `--no-resume` only when you want to redo everything.
* **Test before committing hours of synthesis.** Add `--limit 2000` to
  convert only the first 2000 characters — it takes a couple of minutes and
  lets you hear the voice, language and tempo before the full run.
* **A reference clip improves quality a lot.** Drop any clean 5–15 s
  recording of the desired voice into `samples\` and pass
  `--speaker samples\voice.wav`. Without it the model uses a default voice.
* **Slow speech?** `--speed 0.9` (10% slower) or `0.8` — pitch is preserved.
  Applies to WAV chunks and can also be applied at MP3 encoding time.
* **Chunk size:** the default `--chunk-size 3000` is already near the
  model's 8192-token limit. Only *decrease* it (e.g. 2000) if you hear
  glitches or cut-off sentences; increasing it can produce garbage.
* **Pause between chunks:** `--pause-ms 500` gives more breathing room
  between paragraphs; `0` removes pauses.
* **GPU vs CPU:** `run_convert.bat` uses the GPU (`-ngl 99`) by default —
  roughly 5–10x faster than CPU. Pass `--cpu` if the GPU is busy or the
  CUDA DLLs are missing.
* **MP3 for storage, WAV for editing.** `run_convert.bat` now produces both
  automatically (`--no-mp3` to skip the MP3 step). A 10-hour book is ~5 GB
  as WAV but ~280 MB as 64k mono MP3. Keep `--keep-parts` if you want to
  re-encode parts later with `tools\wav_to_mp3.py`.
* **`--speed` is applied exactly once** — while writing the WAV. The MP3
  step never re-stretches, so you never accidentally get 0.8 x 0.8 = 0.64x
  audio. When re-encoding an existing stretched WAV manually, do NOT pass
  `--speed` to `wav_to_mp3.py` again.
* **Mixed-language books:** set `--lang` to the dominant language; VoxCPM2
  handles code-switching reasonably but the hint helps.
* **Windows-1251 files just work** — encoding (UTF-8 with/without BOM or
  Windows-1251) is auto-detected; no conversion step needed.
* **Disk space:** budget ~2x the final WAV size for the parts folder during
  a conversion (parts are deleted automatically on success).
* **Keep the project folder intact.** Scripts locate `bin\`, `src\` and
  `tools\` relative to themselves (`%~dp0`), so you can move the whole
  folder anywhere — just don't move the subfolders apart.

## Libraries, frameworks and how to install them manually

### 1. Runtime — what the ready-made project already contains

Everything needed to run conversions is already inside the project
(`bin\`, `tools\`). You only need to install things manually if you want to
rebuild the engine or reproduce the setup on another machine.

| Component | Version used | Where it lives | Required? |
|---|---|---|---|
| `llama-tts.exe` + `llama.dll`, `ggml.dll`, `mtmd.dll`, `llama-common.dll` | llama.cpp (unsloth fork), shared libs build | `bin\cuda\` | yes |
| `ggml-cuda.dll` (NVIDIA backend, dynamic loading) | prebuilt, from llama.cpp `build\bin\Release` | `bin\cuda\` | only for GPU |
| `cublas64_13.dll`, `cublasLt64_13.dll` | CUDA 13 runtime (vendor copies from LM Studio `win-llama-cuda13-vendor-v1`) | `bin\cuda\` | only for GPU |
| ffmpeg | static binary (imageio-ffmpeg v9.0.2 build) | `tools\ffmpeg.exe` | only for MP3 output |
| Python | 3.13.x (standard library only — no pip packages required) | system Python | yes |
| VoxCPM2 model GGUFs | `VoxCPM2-Q8_0.gguf` (~1.6 GB) + `mmproj-VoxCPM2-BF16.gguf` (~2 GB) | `%USERPROFILE%\.cache\huggingface\hub\models--ggml-org--VoxCPM2-GGUF` (or `%HF_HOME%`, see below) | yes |

> The Python converter (`src\tts_converter.py`) uses **only the Python
> standard library** (`subprocess`, `wave`, `argparse`, `shutil`, `tempfile`,
> `re`, `time`). It never imports torch, transformers or llama-cpp-python —
> it drives `llama-tts.exe` as a subprocess. `pip install` is therefore
> **not needed** to run conversions.

### 2. Rebuilding the TTS engine from source (optional)

Tools to install (versions used on this machine):

1. **Git** — to get the source:
   ```bat
   git clone https://github.com/ggml-org/llama.cpp
   ```
   (on this machine the unsloth mirror at `%USERPROFILE%\.unsloth\llama.cpp`
   is used — point `LLAMA_CPP_SRC` at it or at any other checkout)
2. **Visual Studio Build Tools 2026 (v18)** with the "Desktop development
   with C++" workload — provides the MSVC compiler:
   ```bat
   winget install Microsoft.VisualStudio.2026.BuildTools
   ```
   Installed under `%ProgramFiles(x86)%\Microsoft Visual Studio\<ver>\BuildTools`
   (the build scripts find it automatically via `vswhere`).
3. **CMake** >= 3.14 (4.2.3 used). The easiest way is the copy bundled with
   VS Build Tools (`...\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin`),
   or standalone:
   ```bat
   winget install Kitware.CMake
   ```
4. **Ninja** (optional generator; MSBuild works too):
   ```bat
   winget install Ninja-build.Ninja
   ```

Build commands (exactly what `tools\build_gpu_runtime.bat` runs):

```bat
:: x64 developer environment (VSROOT auto-detected by the build scripts)
call "%ProgramFiles(x86)%\Microsoft Visual Studio\<ver>\BuildTools\VC\Auxiliary\Build\vcvars64.bat"

cmake -S "%LLAMA_CPP_SRC%" -B build ^
  -G Ninja -DCMAKE_BUILD_TYPE=Release ^
  -DGGML_CUDA=OFF -DBUILD_SHARED_LIBS=ON -DGGML_BACKEND_DL=ON ^
  -DGGML_CPU_ALL_VARIANTS=ON -DLLAMA_BUILD_SERVER=OFF ^
  -DLLAMA_BUILD_TESTS=OFF -DGGML_RPC=OFF -DLLAMA_CONNECT=OFF

cmake --build build --target llama-tts -j
```

Key flags explained:

* `GGML_BACKEND_DL=ON` — backends load at runtime from `*.dll` next to the
  exe, which is how the NVIDIA backend can be swapped in/out.
* `BUILD_SHARED_LIBS=ON` — produces `llama.dll`, `ggml.dll`, `mtmd.dll`
  instead of static linking (smaller rebuilds, easier backend swap).
* `GGML_CPU_ALL_VARIANTS=ON` — ships per-ISA CPU kernels (`ggml-cpu-*.dll`
  for haswell/skylakex/icelake/...), so one binary runs on any x64 CPU.

### 3. GPU (NVIDIA CUDA) setup

* **NVIDIA driver** (any modern driver works; CUDA 13 runtime is shipped
  as DLLs, no CUDA Toolkit install needed):
  ```bat
  winget install Nvidia.GeForceDriver   :: or download from nvidia.com
  ```
* **`ggml-cuda.dll`** — either build it (`cmake` with `-DGGML_CUDA=ON`,
  requires the full **CUDA Toolkit 13**: `winget install Nvidia.CUDA`) or
  copy the prebuilt one from any llama.cpp `build\bin\Release` folder into
  `bin\cuda\` (what this project does).
* **cuBLAS 13 DLLs** (`cublas64_13.dll`, `cublasLt64_13.dll`) — come with
  the CUDA Toolkit, or copy from LM Studio's vendor backend folder
  (`%USERPROFILE%\.lmstudio\extensions\backends\vendor\win-llama-cuda13-vendor-v1`).
  Put all three DLLs in the same folder as `llama-tts.exe` and run with
  `-ngl 99` to put all model layers on the GPU.

### 4. Optional Python extras

Only needed if you delete `tools\ffmpeg.exe` and want MP3 export:

```bat
pip install imageio-ffmpeg        :: 0.8.2 used — wheel bundles a static ffmpeg
:: or a system-wide ffmpeg:
winget install Gyan.FFmpeg
```

The converter looks for ffmpeg in this order: `PATH` -> `tools\ffmpeg.exe`
-> the `imageio-ffmpeg` wheel. If none is found, WAV output still works;
only MP3 conversion is skipped.

### 5. Downloading the model manually

If the GGUF files are missing, fetch them from Hugging Face:

```bat
pip install "huggingface_hub[cli]"
hf download ggml-org/VoxCPM2-GGUF VoxCPM2-Q8_0.gguf mmproj-VoxCPM2-BF16.gguf --local-dir models
```

(or download the two files from
`https://huggingface.co/ggml-org/VoxCPM2-GGUF` in a browser and point
`tts_converter.py` at them with `--model` / `--mmproj`).
