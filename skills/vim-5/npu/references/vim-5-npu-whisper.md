# VIM 5 NPU Whisper Reference

## Target and bundled files

- Board: Khadas VIM 5 (A311Y3)
- Runtime: bundled ARM64 `whisper_demo` or Amlogic AMLNNLite in a Python 3.10 environment
- NPU model format: ADLA, quantized `w8a16`
- Whisper feature rate: mono 16 kHz; the script resamples file and microphone input
- Decoder limit: 48 token positions per inference segment

```text
scripts/vim-5_whisper.py
assets/whisper/bin/whisper_demo
assets/whisper/data_bin/data.bin
assets/whisper/data_bin/tokenizer_info.bin
assets/whisper/model/whisper_encoder_static_sim_w8a16.adla
assets/whisper/model/whisper_decoder_static_sim_w8a16.adla
assets/whisper/tokenizer/
assets/whisper/LICENSE.openai.txt
```

The script first tries `amlnnlite.api.AMLNNLite` and falls back to
`amlnn.api.AMLNN`. It loads the local tokenizer with
`local_files_only=True`, so normal inference does not require network access.
The ARM64 `whisper_demo` binary and `data_bin` files provide the machine-readable
JSONL producer used by Picoclaw's `local_voice` channel. Run it with
`assets/whisper/` as its working directory so no source checkout path is needed.

## C++ runtime dependencies

For WAV transcription and Picoclaw `local_voice`, `whisper_demo` requires
access to `/dev/adla0`, a compatible `libnnsdk.so`, and `libopencc.so.1.1`.
The binary links OpenCC at startup, including for English and raw output.
On Ubuntu or Debian images that provide `libopencc1.1`, install the OpenCC
library and dictionaries along with the ALSA tools for microphone capture.

```bash
sudo apt-get install alsa-utils libopencc1.1 libopencc-data
```

From the installed `khadas-vim-5-npu` directory, verify device visibility and
check that `ldd` reports a path for every library.

```bash
ls -l /dev/adla0
ldd assets/whisper/bin/whisper_demo
```

If model initialization fails with `parse input mean/std failed` and
`amlnn_init failed, ret=-5`, check the SDK version. On the tested VIM 5,
NNSDK2 v1.1.0 (2026.09) rejected the bundled Whisper encoder, and NNSDK2
v1.0.1 (2026.08) from the Amlogic ARM64 Linux SDK loaded both models and
transcribed a WAV. To use a compatible `libnnsdk.so` for Whisper alone, point
`LD_LIBRARY_PATH` at the directory containing that library in the
[WAV verification command](#verify-c-wav-inference) below.

Add `--chinese-script simplified` to C++ commands to convert decoded `zh`/`yue`
text with OpenCC `t2s.json`; `--chinese-script raw` is the standalone CLI default.
Both text and JSONL, file and microphone input are supported. Vibe's voice
configuration defaults to simplified. `--language zh` alone does not select a
writing system. Conversion changes script only; it cannot fix homophones or
other ASR mistakes. The Python example retains the model's raw output.

### Verify C++ WAV inference

From the installed `khadas-vim-5-npu` directory, run a short mono 16 kHz PCM
WAV through the bundled models. A successful run emits a `transcription` JSON
event.

```bash
cd assets/whisper
./bin/whisper_demo \
  --enc ./model/whisper_encoder_static_sim_w8a16.adla \
  --dec ./model/whisper_decoder_static_sim_w8a16.adla \
  --data-bin-dir ./data_bin \
  --audio-file /path/to/audio.wav \
  --language auto --output-format jsonl
```

For a compatible SDK in a separate directory, put
`LD_LIBRARY_PATH="/path/to/sdk/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"`
on the same line immediately before `./bin/whisper_demo`. Use the actual SDK
library directory on your board. This sets the library path for that command.

## Python runtime dependencies

Check the target environment rather than system Python:

```bash
conda run -n amlnnlite_py310 python -c \
  'import amlnnlite, librosa, numpy, transformers; print("ready")'
command -v arecord
ls -l /dev/adla*
```

Install missing Python preprocessing dependencies into the same environment as
AMLNNLite:

```bash
conda run -n amlnnlite_py310 pip install librosa transformers
```

Use the platform-specific AMLNNLite wheel from the Amlogic SDK and run the
Python script in the environment where the wheel is installed.

If the board already provides a Python 3.10 environment such as `amlnn_runtime`,
use that environment after verifying all four imports. Substitute its name in
the `conda run -n` commands and pass `--conda-env amlnn_runtime` to the status
and command helpers. For a new environment, follow the [Python environment setup](../SKILL.md#python-environment).

## Status and generated commands

Run from the installed `khadas-vim-5-npu` skill directory:

```bash
scripts/vim-5_npu_status.py status
scripts/vim-5_npu_status.py whisper-microphone-command
scripts/vim-5_npu_status.py whisper-microphone-command \
  --device hw:CARD=AMLAUGESOUND,DEV=1 --capture-rate 44100 --capture-channels 2
scripts/vim-5_npu_status.py whisper-file-command --audio-file /path/to/audio.wav
```

The helper emits a `conda run` command with absolute paths to the installed
script, models, and tokenizer. For `hw:CARD=AMLAUGESOUND,DEV=1`, it prefixes the command with the
required `amixer` route setup joined by `&&`, so Whisper does not start if route
configuration fails. Execute the printed command on the VIM 5 host.

## Audio-file inference

```bash
conda run -n amlnnlite_py310 python scripts/vim-5_whisper.py \
  --enc assets/whisper/model/whisper_encoder_static_sim_w8a16.adla \
  --dec assets/whisper/model/whisper_decoder_static_sim_w8a16.adla \
  --tokenizer assets/whisper/tokenizer \
  --audio-file /path/to/audio.wav \
  --language auto
```

Files longer than 30 seconds are split into overlapping segments and merged.
Automatic language detection runs once per segment. A fixed language avoids
that extra decoder call and is usually more stable for short utterances.

## Real-time PDM Mic Array

Use `hw:CARD=AMLAUGESOUND,DEV=3` for the PDM array. `AMLAUGESOUND` is the
ALSA card ID from `/proc/asound/cards`, not the display name `AML-AUGESOUND`.
USB cameras may change the numeric `hw:0,3` address to `hw:1,3` on reboot;
the named address continues to select the board's PDM device.

The VIM 5 Mic Array exposes six interleaved channels and must be opened with its
hardware parameters:

```bash
arecord -D hw:CARD=AMLAUGESOUND,DEV=3 -r 48000 -f S16_LE -c 6 -d 5 /tmp/pdm-6ch.wav
```

Real-time automatic-language transcription:

```bash
conda run -n amlnnlite_py310 python scripts/vim-5_whisper.py \
  --enc assets/whisper/model/whisper_encoder_static_sim_w8a16.adla \
  --dec assets/whisper/model/whisper_decoder_static_sim_w8a16.adla \
  --tokenizer assets/whisper/tokenizer \
  --microphone \
  --device hw:CARD=AMLAUGESOUND,DEV=3 \
  --capture-rate 48000 \
  --capture-channels 6 \
  --mic-channel 0 \
  --language auto
```

Channels `0` through `5` can be selected independently. `--mic-channel mix`
averages them, which can improve stationary noise but may reduce speech level if
the microphones contain phase differences. Start with channel 0, inspect all
channel levels when recognition is poor, then select the cleanest channel.

## Real-time analog MIC

`-f cd` is ALSA shorthand for S16_LE, 44100 Hz, stereo:

Analog capture has mandatory hardware prerequisites:

1. Connect the VIM 5 expansion board.
2. Set `fdt_overlays=ext-board-codec` in
   `/boot/dtb/amlogic/kvim-5.dtb.overlay.env`.
3. Reboot after changing the Overlay configuration.
4. Before recording, set the capture route and stop if it fails:

```bash
amixer -c AMLAUGESOUND cset name='TDMIN_B source select' 'tdmin_b'
```

Do not start Whisper against `hw:CARD=AMLAUGESOUND,DEV=1` until the Overlay is active after reboot
and the route command succeeds. The `ext-board-codec` Overlay shares pins with
I2S and SPI functions; avoid conflicting Overlays unless the mux configuration
has been confirmed.

Verify standalone recording before Whisper:

```bash
arecord -D hw:CARD=AMLAUGESOUND,DEV=1 -f cd -c 2 -d 5 /tmp/analog-mic.wav
```

Use matching parameters for real-time recognition:

```bash
conda run -n amlnnlite_py310 python scripts/vim-5_whisper.py \
  --enc assets/whisper/model/whisper_encoder_static_sim_w8a16.adla \
  --dec assets/whisper/model/whisper_decoder_static_sim_w8a16.adla \
  --tokenizer assets/whisper/tokenizer \
  --microphone \
  --device hw:CARD=AMLAUGESOUND,DEV=1 \
  --capture-rate 44100 \
  --capture-channels 2 \
  --mic-channel 0 \
  --language auto
```

Use channel 1 or `mix` if channel 0 is silent or noisy.

## Endpointing and VAD tuning

At startup the script measures ambient RMS for 1.5 seconds. Keep quiet during
that interval. The automatic speech threshold is the larger of:

- ambient RMS multiplied by `--vad-ratio` (default 3.0)
- `--min-energy-threshold` (default 0.003)

Relevant options:

| Option | Default | Effect |
| --- | ---: | --- |
| `--chunk-ms` | 100 | Capture and VAD resolution. |
| `--pre-roll-ms` | 300 | Preserves audio immediately before speech detection. |
| `--min-speech-ms` | 300 | Rejects short impulses. |
| `--silence-ms` | 1000 | Quiet time before finalizing an utterance. |
| `--max-utterance-seconds` | 15 | Forces a result during continuous speech; maximum 30. |
| `--energy-threshold` | 0 | Zero uses calibration; a positive value fixes the RMS threshold. |

For lower latency, try `--silence-ms 700`. For missed speech, first check the
selected channel and calibration conditions, then lower the threshold. For
false triggers, raise it. Avoid calibrating while speaking.

## Output and language handling

Automatic detection includes the detected language and confidence:

```text
[001 | 2.6s | zh 96%] 你好，你现在好吗
[002 | 3.1s | en 94%] Hello, how are you?
```

Use `--language zh`, `--language en`, or another tokenizer-supported language
when all utterances use one known language. Very short or code-switched speech
can produce unstable automatic detection.

## Validation sequence

1. Run `scripts/vim-5_npu_status.py status` and resolve missing Whisper modules,
   assets, `arecord`, or ADLA device access.
2. Run file inference with a known WAV file and confirm text output.
3. Run `arecord -l` and a short recording with the exact device parameters.
4. For `hw:CARD=AMLAUGESOUND,DEV=1`, verify `ext-board-codec` is active after reboot and run the
   required `amixer` route command before the short recording.
5. Start real-time inference, remain quiet during calibration, speak a sentence,
   then pause for at least `--silence-ms`.
6. If no text appears, inspect channel RMS or try another `--mic-channel` before
   changing VAD thresholds.

The runtime keeps the models loaded between utterances. Initial startup is
therefore slower than subsequent phrase recognition. Recording is buffered by a
reader thread during NPU inference so short following utterances are not lost.
