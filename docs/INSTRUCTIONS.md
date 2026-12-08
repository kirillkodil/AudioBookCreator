# AudioBookCreator - Manual Instructions

How to build the engine and convert text files to audio manually.

**All commands below assume the current folder is the project root** (the
folder containing `src\`, `tools\`, `bin\`):

```bat
cd /d %~dp0        :: inside any .bat of this project
cd /d "<path-to-AudioBookCreator>"   :: once per session, or open cmd already in the project folder
```

User-specific locations use standard environment variables, never
hardcoded usernames: `%USERPROFILE%` (home), `%ProgramFiles(x86)%`,
`%HF_HOME%` / `%HUGGINGFACE_HUB_CACHE%` (Hugging Face cache). See the
README section "Environment variables".

## 0. Prerequisites

| Component | Location (via environment variables) |
|---|---|
| VoxCPM2 backbone GGUF | `%USERPROFILE%\.cache\huggingface\hub\models--ggml-org--VoxCPM2-GGUF\snapshots\<hash>\VoxCPM2-Q8_0.gguf` (hash auto-detected) |
| VoxCPM2 mmproj GGUF   | same folder, `mmproj-VoxCPM2-BF16.gguf` |
| llama.cpp source with VoxCPM2 support | `%LLAMA_CPP_SRC%` if set, else `%USERPROFILE%\.unsloth\llama.cpp` |
| MSVC + CMake + Ninja  | `%ProgramFiles(x86)%\Microsoft Visual Studio\*\BuildTools` (auto-detected via `vswhere`) |
| Python 3              | any system Python (`py -3` works) |

If the Hugging Face cache lives elsewhere, point the converter at it with
the framework's own variables (see README "Environment variables").

## 1. Build llama-tts.exe (one time, 5-20 minutes)

Run in a normal Command Prompt:

```bat
tools\build_llama_tts.bat
```

The script:
1. initializes the MSVC x64 environment (and re-sets `PROCESSOR_ARCHITECTURE`
   if the shell stripped it - without this CMake builds a slow generic CPU bin),
2. configures llama.cpp with CMake/Ninja (Release, CPU, AVX-512 detected),
3. builds only the `llama-tts` target,
4. copies `llama-tts.exe` to `bin\`.

Stop when you see `BUILD_OK`. If it fails, check `build.log`
(created by `tools\run_build_silent.bat`) or run the .bat directly to see errors.

For the **GPU build** (dynamic CUDA backend, recommended) run instead:

```bat
tools\build_gpu_runtime.bat
```

which produces `bin\cuda\llama-tts.exe` plus the CUDA runtime DLLs
(`ggml-cuda.dll`, `cublas64_13.dll`, `cublasLt64_13.dll`).

## 2. Raw manual conversion (one text at a time)

```bat
rem resolve the model folder automatically (any snapshot hash)
for /d %%D in ("%USERPROFILE%\.cache\huggingface\hub\models--ggml-org--VoxCPM2-GGUF\snapshots\*") do set "MODEL=%%~fD"

bin\llama-tts.exe -m "%MODEL%\VoxCPM2-Q8_0.gguf" --mmproj "%MODEL%\mmproj-VoxCPM2-BF16.gguf" -p "Привет! Это проверка синтеза речи." --tts-lang ru -o output\test.wav
```

GPU variant (all layers on the NVIDIA card):

```bat
bin\cuda\llama-tts.exe -m "%MODEL%\VoxCPM2-Q8_0.gguf" --mmproj "%MODEL%\mmproj-VoxCPM2-BF16.gguf" -p "Текст" --tts-lang ru -o output\test.wav -ngl 99
```

Useful options of `llama-tts`:

| Option | Meaning |
|---|---|
| `-p "text"` | text to speak (required) |
| `-o file.wav` | output WAV (required) |
| `--mmproj` | audio encoder/vocoder GGUF (required) |
| `--tts-lang ru` | language hint (`ru`, `en`, ...) |
| `--tts-speaker-file ref.wav` | reference voice clip for voice cloning (recommended; VoxCPM2 ignores its transcript) |
| `-ngl 99` | offload all layers to the GPU (GPU build only) |
| `-n 2000` | safety cap on generated frames |
| `-t 12` | CPU threads |
| `-t`/`--top-k`/`--top-p`/`--seed` | sampling control |

Notes:
* Without `--tts-speaker-file` the model still speaks, but quality may degrade.
  Put any clean 5-15 s recording of the desired voice into `samples\` and pass it.
* Generation stops automatically at the end of the text (EOS token); there is
  no fixed frame limit for VoxCPM2.
* Keep single calls to a few thousand characters - the batch converter below
  handles chunking for you.

## 3. Batch conversion of a whole book (recommended)

`src\tts_converter.py` splits the text into sentence-bounded chunks
(default 3000 chars, well within the model's 8192-token context), calls
`llama-tts` per chunk, inserts a short pause between chunks, concatenates
everything into one WAV, and can resume an interrupted run.

```bat
:: easiest - the wrapper script (GPU by default, resumable, WAV + MP3)
run_convert.bat "%USERPROFILE%\Downloads\mybook.txt"
:: WAV only:
run_convert.bat "%USERPROFILE%\Downloads\mybook.txt" --no-mp3

:: quick test - first 1000 characters only
python src\tts_converter.py "%USERPROFILE%\Downloads\mybook.txt" --limit 1000

:: full book with a cloned voice
python src\tts_converter.py "%USERPROFILE%\Downloads\mybook.txt" -o output\mybook.wav --speaker samples\my_voice.wav

:: English text
python src\tts_converter.py article_en.txt --lang en
```

Main options:

| Option | Default | Meaning |
|---|---|---|
| `-o PATH` | `output\<name>.wav` | output file |
| `--speaker PATH` | none | reference voice WAV for cloning |
| `--lang CODE` | `ru` | language hint |
| `--limit N` | 0 (all) | convert only first N characters |
| `--chunk-size N` | 3000 | max chars per synthesis call |
| `--pause-ms N` | 350 | silence between chunks |
| `--speed F` | 1.0 | 0.9 = 10% slower (pitch preserved) |
| `--gpu` | off | use the NVIDIA GPU build |
| `--no-resume` | resume on | redo all chunks from scratch |
| `--seed N` | 1234 | RNG seed for reproducible synthesis (0–4294967295) |
| `--random-seed` | off | use a random seed each run (voices differ) |
| `--top-k N` | 40 | top-k sampling (higher = more focused, lower = more varied) |
| `--top-p F` | 0.95 | nucleus sampling (1.0 = disabled) |
| `-t N` | all cores | CPU threads |

Input encoding is auto-detected: UTF-8 (with/without BOM) or Windows-1251.

## 4. Converting the result to MP3

`tools\wav_to_mp3.py` (uses the bundled `tools\ffmpeg.exe`, no install
needed) accepts either a single WAV **or a folder of chunk parts**, which it
combines in name order with a short silence between chunks (default 350 ms,
same as the converter) and encodes to MP3 in one pass.

```bat
:: from the final WAV (10% slower speech, ID3 tags, audiobook bitrate)
python tools\wav_to_mp3.py output\mybook.wav --speed 0.9 --title "My Book" --author "Author Name"

:: straight from the per-chunk parts folder (converter must keep parts: --keep-parts)
python tools\wav_to_mp3.py output\mybook_parts --speed 0.9 -o output\mybook.mp3
```

Options: `--bitrate` (default 64k mono = audiobook standard, ~28 MB/hour;
32k smaller / 128k higher quality), `--speed` (0.9 = 10% slower, pitch
preserved - NOTE: only use this when encoding an UNSTRETCHED WAV; if the
converter already applied --speed, the WAV is stretched and you must NOT
pass --speed again), `--pause-ms` (silence between combined parts, 0 = none),
`--save-wav PATH` (also write the combined WAV), `--title` / `--author` (ID3
tags), `-o` (output path; for a parts folder the default drops the `_parts`
suffix).

Any ffmpeg works too:

```bat
ffmpeg -i output\book.wav -codec:a libmp3lame -qscale:a 4 output\book.mp3
```

## 5. Voice consistency tips

For long books, voice drift between chunks is the #1 complaint. The converter
now defaults to deterministic sampling (`--seed 1234`), but you can improve
consistency further:

* **Always use a speaker reference.** Drop a clean 5–15 s recording into
  `samples\my_voice.wav` and the converter picks it up automatically, or pass
  `--speaker path\to\clip.wav` explicitly. VoxCPM2 is designed around voice
  cloning; without a reference it falls back to a less stable default voice.
* **Keep the seed fixed** (the default). Only change it if you want a
  completely different take; `--random-seed` is for experimenting, not for
  production audiobooks.
* **If chunks still drift**, try lowering `--top-k` (e.g. 20) — paradoxically,
  a *smaller* candidate set can reduce drift because the model has fewer
  options to wander into.
* **Re-synthesize bad chunks only.** Delete the offending `part_NNNNN.wav`
  from `output\<name>_parts\` and re-run the same command; only that chunk
  is regenerated, the rest are cached.

## 6. Troubleshooting

* **"model GGUF not found"** - the hub cache moved or the model was
  re-downloaded. The snapshot hash is auto-detected; if even that fails,
  set `HUGGINGFACE_HUB_CACHE` / `HF_HOME`, or pass `--model` / `--mmproj`
  explicitly.
* **"no mmproj provided"** - you forgot `--mmproj`.
* **"mmproj does not support audio generation"** - wrong/old mmproj file.
* **Slow generic CPU build** - `PROCESSOR_ARCHITECTURE` was stripped from the
  shell; the build .bat fixes this automatically. Re-run the .bat if you see
  `GGML_SYSTEM_ARCH: UNKNOWN` in the configure log.
* **llama.cpp source not found** - set `LLAMA_CPP_SRC` to your source tree:
  `set LLAMA_CPP_SRC=D:\src\llama.cpp`.
* **Crash/garbage on very long text** - reduce `--chunk-size`.
* **Robotic/low-quality voice** - provide `--speaker` with a clean reference clip.
* **Interrupted conversion** - just run the same command again; finished
  chunks in `output\<name>_parts\` are skipped (resume is on by default).
