#!/usr/bin/env python3
"""Inspect VIM 5 NPU skill readiness and print inference commands."""

from __future__ import annotations

import argparse
import glob
import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
from vim_5_skill_paths import lcd_helper_candidates as _lcd_helper_candidates


DEFAULT_CONDA_ENV = "amlnnlite_py310"
WHEEL_GLOB = "amlnn_edge_toolkit_lite-*-linux_aarch64.whl"

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = SKILL_ROOT / "scripts"
ASSET_ROOT = SKILL_ROOT / "assets"
BUNDLED_ADLA_MODEL = ASSET_ROOT / "yolov8n" / "model" / "yolov8n_rawhead_w8a8_a311y3.adla"
BUNDLED_IMAGE_DIR = ASSET_ROOT / "yolov8n" / "input"
BUNDLED_TEST_IMAGE = BUNDLED_IMAGE_DIR / "test_image.png"
CORE_MODULE = SCRIPT_DIR / "vim_5_yolov8n_core.py"
VIDEO_MODULE = SCRIPT_DIR / "vim_5_yolov8n_video.py"
SPI_LCD_MODULE = SCRIPT_DIR / "vim_5_yolov8n_spi_lcd.py"
IMAGE_SCRIPT = SCRIPT_DIR / "vim-5_yolov8n_image.py"
OCR_SCRIPT = SCRIPT_DIR / "vim-5_ocr_image.py"
OCR_ROOT = ASSET_ROOT / "ppocr"
OCR_ASSETS = (
    ("ocr_script", OCR_SCRIPT),
    ("ocr_pipeline", SCRIPT_DIR / "vim_5_ppocr.py"),
    ("bundled_ocr_detector", OCR_ROOT / "model" / "ppocr_det_static_w8a8.adla"),
    ("bundled_ocr_recognizer", OCR_ROOT / "model" / "ppocr_rec_static_w8a16.adla"),
    ("bundled_ocr_dictionary", OCR_ROOT / "ppocr_keys_v1.txt"),
)
USB_CAMERA_SCRIPT = SCRIPT_DIR / "vim-5_yolov8n_usb_camera.py"
USB_CAMERA_SPI_LCD_SCRIPT = SCRIPT_DIR / "vim-5_yolov8n_usb_camera_spi_lcd.py"
WHISPER_SCRIPT = SCRIPT_DIR / "vim-5_whisper.py"
WHISPER_ASSET_ROOT = ASSET_ROOT / "whisper"
BUNDLED_WHISPER_DEMO = WHISPER_ASSET_ROOT / "bin" / "whisper_demo"
BUNDLED_WHISPER_DATA = WHISPER_ASSET_ROOT / "data_bin" / "data.bin"
BUNDLED_WHISPER_TOKENIZER_INFO = WHISPER_ASSET_ROOT / "data_bin" / "tokenizer_info.bin"
BUNDLED_WHISPER_ENCODER = (
    WHISPER_ASSET_ROOT / "model" / "whisper_encoder_static_sim_w8a16.adla"
)
BUNDLED_WHISPER_DECODER = (
    WHISPER_ASSET_ROOT / "model" / "whisper_decoder_static_sim_w8a16.adla"
)
BUNDLED_WHISPER_TOKENIZER = WHISPER_ASSET_ROOT / "tokenizer"
PDM_MIC_DEVICE = "hw:CARD=AMLAUGESOUND,DEV=3"
ANALOG_MIC_DEVICE = "hw:CARD=AMLAUGESOUND,DEV=1"
ANALOG_MIC_REQUIRED_OVERLAY = "ext-board-codec"
ANALOG_MIC_OVERLAY_CONFIG = Path("/boot/dtb/amlogic/kvim-5.dtb.overlay.env")
ANALOG_MIC_ROUTE_COMMAND = (
    "amixer -c AMLAUGESOUND cset name='TDMIN_B source select' 'tdmin_b'"
)

COMMON_CONDA_PATHS = (
    Path.home() / "miniforge3" / "bin" / "conda",
    Path.home() / "miniforge3" / "condabin" / "conda",
    Path.home() / "miniconda3" / "bin" / "conda",
    Path.home() / "miniconda3" / "condabin" / "conda",
    Path.home() / "anaconda3" / "bin" / "conda",
    Path.home() / "anaconda3" / "condabin" / "conda",
    Path("/opt/conda/bin/conda"),
)


@dataclass(frozen=True)
class PathCheck:
    name: str
    path: Path
    ready: bool


def q(value: object) -> str:
    return shlex.quote(str(value))


def command_exists(command: str) -> bool:
    if "/" in command:
        return os.access(command, os.X_OK)
    return shutil.which(command) is not None


def conda_command(args: argparse.Namespace) -> str:
    if getattr(args, "conda", ""):
        return args.conda

    path = shutil.which("conda")
    if path:
        return path

    for candidate in COMMON_CONDA_PATHS:
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)

    return "conda"


def conda_command_state(args: argparse.Namespace) -> str:
    command = conda_command(args)
    if command_exists(command):
        return f"present:{command}"
    return f"missing:{command}"


def conda_profile_script(args: argparse.Namespace) -> Path | None:
    command = conda_command(args)
    if "/" not in command:
        return None

    bin_dir = Path(command).resolve().parent
    root = bin_dir.parent if bin_dir.name in {"bin", "condabin"} else bin_dir
    profile = root / "etc" / "profile.d" / "conda.sh"
    return profile if profile.exists() else None


def run_check(args: list[str], timeout: float = 15.0) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            args,
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    output = (completed.stdout + completed.stderr).strip()
    return completed.returncode == 0, output


def compact_output(output: str) -> str:
    return " ".join(line.strip() for line in output.splitlines() if line.strip())


def target_python_args(args: argparse.Namespace) -> list[str]:
    if getattr(args, "python", ""):
        return shlex.split(args.python)
    return [conda_command(args), "run", "-n", args.conda_env, "python"]


def target_python_text(args: argparse.Namespace) -> str:
    return " ".join(q(part) for part in target_python_args(args))


def target_python_module_state(args: argparse.Namespace, module: str) -> str:
    ok, output = run_check(target_python_args(args) + ["-c", f"import {module}; print('present')"])
    if ok:
        return "present"
    output = compact_output(output)
    return "missing" + (f":{output}" if output else "")


def target_python_executable(args: argparse.Namespace) -> str:
    ok, output = run_check(target_python_args(args) + ["-c", "import sys; print(sys.executable)"])
    if ok and output:
        return output.splitlines()[-1]
    output = compact_output(output)
    return "missing" + (f":{output}" if output else "")


def npu_runtime_probe(args: argparse.Namespace, model_path: Path) -> str:
    if not model_path.exists():
        return f"missing:model not found: {model_path}"

    code = f"""
from amlnnlite.api import AMLNNLite as AMLNN
amlnn = AMLNN()
runtime_ready = False
try:
    amlnn.init_runtime(mode="native", enable_perf=False)
    runtime_ready = True
    amlnn.load_model(path={str(model_path)!r})
    print("present")
finally:
    if runtime_ready:
        amlnn.uninit()
"""
    ok, output = run_check(target_python_args(args) + ["-c", code], timeout=30.0)
    if ok:
        return "present"
    output = compact_output(output)
    return "missing" + (f":{output}" if output else "")


def path_check(name: str, path: Path) -> PathCheck:
    return PathCheck(name=name, path=path, ready=path.exists())


def image_files(image_dir: Path) -> list[Path]:
    patterns = ("*.jpg", "*.jpeg", "*.png", "*.bmp", "*.JPG", "*.JPEG", "*.PNG", "*.BMP")
    files: list[Path] = []
    if image_dir.exists():
        for pattern in patterns:
            files.extend(image_dir.glob(pattern))
    return sorted(path for path in files if path.is_file())


def video_devices() -> list[str]:
    return sorted(glob.glob("/dev/video*"))


def adla_device_nodes() -> list[str]:
    return sorted(glob.glob("/dev/adla*"))


def adla_sysfs_devices() -> list[str]:
    return sorted(glob.glob("/sys/class/adla/adla*"))


def overlay_state(config: Path, required_overlay: str) -> str:
    if not config.is_file():
        return f"missing:config not found: {config}"

    try:
        lines = config.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        return f"missing:cannot read config: {error}"

    overlays: list[str] = []
    for raw_line in lines:
        line = raw_line.split("#", 1)[0].strip()
        if not line.startswith("fdt_overlays="):
            continue
        value = line.split("=", 1)[1].strip().strip('"\'').replace(",", " ")
        overlays.extend(value.split())

    if required_overlay in overlays:
        return "present"
    return f"missing:{required_overlay} is not configured"


def spi_lcd_helper_candidates() -> list[Path]:
    return _lcd_helper_candidates(SKILL_ROOT)


def ready_path(paths: list[Path]) -> Path | None:
    for path in paths:
        if path.exists():
            return path
    return None


def requirement_files(setup_dir: Path) -> list[Path]:
    return sorted(setup_dir.rglob("requirements.txt")) if setup_dir.exists() else []


def toolkit_wheels(setup_dir: Path) -> list[Path]:
    return sorted(setup_dir.rglob(WHEEL_GLOB)) if setup_dir.exists() else []


def joined_paths(paths: list[Path]) -> str:
    return " ".join(str(path) for path in paths) if paths else "none"


def selected_model_path(args: argparse.Namespace) -> Path:
    return args.model_path or BUNDLED_ADLA_MODEL


def selected_image_dir(args: argparse.Namespace) -> Path:
    return args.image_dir or BUNDLED_IMAGE_DIR


def selected_whisper_encoder(args: argparse.Namespace) -> Path:
    return args.whisper_encoder or BUNDLED_WHISPER_ENCODER


def selected_whisper_decoder(args: argparse.Namespace) -> Path:
    return args.whisper_decoder or BUNDLED_WHISPER_DECODER


def selected_whisper_tokenizer(args: argparse.Namespace) -> Path:
    return args.whisper_tokenizer or BUNDLED_WHISPER_TOKENIZER


def setup_command_lines(args: argparse.Namespace) -> list[str]:
    setup_dir = args.setup_dir or Path(".")
    requirements = args.requirements or setup_dir / "requirements.txt"
    wheel_pattern = args.wheel or setup_dir / WHEEL_GLOB
    lines = []
    profile = conda_profile_script(args)
    if profile is not None:
        lines.append(f"source {q(profile)}")
    lines.extend(
        [
            f"{q(conda_command(args))} create -n {q(args.conda_env)} python=3.10 -y",
            f"conda activate {q(args.conda_env)}",
            f"cd {q(setup_dir)}",
            f"for req in $(cat {q(requirements)}); do pip install $req; done",
            "pip install transformers librosa",
            f"pip install opencv-python {wheel_pattern}",
        ]
    )
    return lines


def cmd_setup_commands(args: argparse.Namespace) -> int:
    for line in setup_command_lines(args):
        print(line)
    return 0


def cmd_image(args: argparse.Namespace) -> str:
    parts = [
        target_python_text(args),
        q(IMAGE_SCRIPT),
        "--model-path",
        q(selected_model_path(args)),
        "--image-dir",
        q(selected_image_dir(args)),
        "--output-dir",
        q(args.output_dir),
        "--conf",
        q(args.conf),
        "--nms",
        q(args.nms),
    ]
    if args.perf_visualize:
        parts.append("--perf-visualize")
    return " ".join(parts)


def cmd_usb(args: argparse.Namespace) -> str:
    parts = [
        target_python_text(args),
        q(USB_CAMERA_SCRIPT),
        "--model-path",
        q(selected_model_path(args)),
        "--camera",
        q(args.camera),
        "--width",
        q(args.width),
        "--height",
        q(args.height),
        "--fps",
        q(args.fps),
        "--fourcc",
        q(args.fourcc),
        "--conf",
        q(args.conf),
        "--nms",
        q(args.nms),
        "--display",
        q(args.display),
    ]
    if args.max_frames > 0:
        parts.extend(["--max-frames", q(args.max_frames)])
    if args.output:
        parts.extend(["--output", q(args.output)])
    return " ".join(parts)


def cmd_usb_camera_spi_lcd(args: argparse.Namespace) -> str:
    parts = [
        target_python_text(args),
        q(USB_CAMERA_SPI_LCD_SCRIPT),
        "--model-path",
        q(selected_model_path(args)),
        "--camera",
        q(args.camera),
        "--width",
        q(args.width),
        "--height",
        q(args.height),
        "--fps",
        q(args.fps),
        "--fourcc",
        q(args.fourcc),
        "--conf",
        q(args.conf),
        "--nms",
        q(args.nms),
        "--display",
        q(args.display),
        "--lcd",
        q(args.lcd),
        "--lcd-max-items",
        q(args.lcd_max_items),
        "--lcd-refresh",
        q(args.lcd_refresh),
        "--spi",
        q(args.spi),
        "--reset-line",
        q(args.reset_line),
        "--dc-line",
        q(args.dc_line),
        "--gpio-mode",
        q(args.gpio_mode),
        "--speed-hz",
        q(args.speed_hz),
    ]
    if args.max_frames > 0:
        parts.extend(["--max-frames", q(args.max_frames)])
    if args.output:
        parts.extend(["--output", q(args.output)])
    if args.perf_log_interval > 0:
        parts.extend(["--perf-log-interval", q(args.perf_log_interval)])
    if args.log:
        parts.append("--log")
    return " ".join(parts)


def whisper_command_prefix(args: argparse.Namespace) -> list[str]:
    return [
        target_python_text(args),
        q(WHISPER_SCRIPT),
        "--enc",
        q(selected_whisper_encoder(args)),
        "--dec",
        q(selected_whisper_decoder(args)),
        "--tokenizer",
        q(selected_whisper_tokenizer(args)),
    ]


def cmd_whisper_file(args: argparse.Namespace) -> str:
    parts = whisper_command_prefix(args)
    parts.extend(
        [
            "--audio-file",
            q(args.audio_file),
            "--language",
            q(args.language),
        ]
    )
    return " ".join(parts)


def cmd_whisper_microphone(args: argparse.Namespace) -> str:
    analog = args.device in (ANALOG_MIC_DEVICE, "hw:AMLAUGESOUND,1", "hw:0,1",
                            "plughw:CARD=AMLAUGESOUND,DEV=1", "plughw:AMLAUGESOUND,1")
    rate = args.capture_rate if args.capture_rate is not None else (44100 if analog else 48000)
    channels = args.capture_channels if args.capture_channels is not None else (2 if analog else 6)
    parts = whisper_command_prefix(args)
    parts.extend(
        [
            "--microphone",
            "--device",
            q(args.device),
            "--capture-rate",
            q(rate),
            "--capture-channels",
            q(channels),
            "--mic-channel",
            q(args.mic_channel),
            "--language",
            q(args.language),
            "--silence-ms",
            q(args.silence_ms),
            "--max-utterance-seconds",
            q(args.max_utterance_seconds),
        ]
    )
    if args.energy_threshold > 0:
        parts.extend(["--energy-threshold", q(args.energy_threshold)])
    command = " ".join(parts)
    if analog and args.device != "hw:0,1":
        return f"{ANALOG_MIC_ROUTE_COMMAND} && {command}"
    if args.device == "hw:0,1":
        # Preserve the explicit legacy numeric address and its matching mixer.
        return f"{ANALOG_MIC_ROUTE_COMMAND.replace('-c AMLAUGESOUND', '-c 0')} && {command}"
    return command


def print_path_checks() -> None:
    checks = [
        path_check("skill_root", SKILL_ROOT),
        path_check("core_module", CORE_MODULE),
        path_check("video_module", VIDEO_MODULE),
        path_check("spi_lcd_module", SPI_LCD_MODULE),
        path_check("image_script", IMAGE_SCRIPT),
        path_check("usb_camera_script", USB_CAMERA_SCRIPT),
        path_check("usb_camera_spi_lcd_script", USB_CAMERA_SPI_LCD_SCRIPT),
        path_check("whisper_script", WHISPER_SCRIPT),
        path_check("bundled_whisper_demo", BUNDLED_WHISPER_DEMO),
        path_check("bundled_whisper_data", BUNDLED_WHISPER_DATA),
        path_check("bundled_whisper_tokenizer_info", BUNDLED_WHISPER_TOKENIZER_INFO),
        path_check("bundled_adla_model", BUNDLED_ADLA_MODEL),
        path_check("bundled_image_dir", BUNDLED_IMAGE_DIR),
        path_check("bundled_test_image", BUNDLED_TEST_IMAGE),
        path_check("bundled_whisper_encoder", BUNDLED_WHISPER_ENCODER),
        path_check("bundled_whisper_decoder", BUNDLED_WHISPER_DECODER),
        path_check("bundled_whisper_tokenizer", BUNDLED_WHISPER_TOKENIZER),
    ]
    for check in checks:
        print(f"{check.name}={'ready' if check.ready else 'missing'}:{check.path}")
    for name, path in OCR_ASSETS:
        print(f"{name}={'ready' if path.is_file() else 'missing'}:{path}")


def print_ocr_status(args: argparse.Namespace, adla_nodes: list[str]) -> None:
    python = [str(args.ocr_python)] if args.ocr_python else target_python_args(args)
    ok, output = run_check(
        python + ["-c", "import cv2, numpy, pyclipper; from amlnn.api import AMLNN"],
        timeout=30.0,
    )
    print("ocr_python_dependencies=" + ("present" if ok else f"missing:{compact_output(output)}"))
    device_ready = any(os.access(node, os.R_OK | os.W_OK) for node in adla_nodes)
    assets_ready = all(path.is_file() for _, path in OCR_ASSETS)
    print(f"ocr_image_ready={'yes' if ok and device_ready and assets_ready else 'no'}")


def cmd_status(args: argparse.Namespace) -> int:
    print("board=Khadas VIM 5")
    print("npu=8_TOPS")
    print(f"checker_python_executable={sys.executable}")
    print("conda_command=" + conda_command_state(args))
    print(f"target_conda_env={args.conda_env}")
    print("target_python_command=" + target_python_text(args))
    print("target_python_executable=" + target_python_executable(args))

    runtime_state = target_python_module_state(args, "amlnnlite")
    cv2_state = target_python_module_state(args, "cv2")
    numpy_state = target_python_module_state(args, "numpy")
    transformers_state = target_python_module_state(args, "transformers")
    librosa_state = target_python_module_state(args, "librosa")
    spidev_state = target_python_module_state(args, "spidev")
    gpiod_state = target_python_module_state(args, "gpiod")
    print("runtime_module_amlnnlite=" + runtime_state)
    print("module_cv2=" + cv2_state)
    print("module_numpy=" + numpy_state)
    print("module_transformers=" + transformers_state)
    print("module_librosa=" + librosa_state)
    print("module_spidev=" + spidev_state)
    print("module_gpiod=" + gpiod_state)

    print_path_checks()
    model_path = selected_model_path(args)
    image_dir = selected_image_dir(args)
    files = image_files(image_dir)
    probe_state = npu_runtime_probe(args, model_path)
    print(f"selected_model_path={model_path}")
    print(f"selected_image_dir={image_dir}")
    print("selected_images=" + joined_paths(files))
    print("npu_runtime_probe=" + probe_state)
    whisper_encoder = selected_whisper_encoder(args)
    whisper_decoder = selected_whisper_decoder(args)
    whisper_tokenizer = selected_whisper_tokenizer(args)
    print(f"selected_whisper_encoder={whisper_encoder}")
    print(f"selected_whisper_decoder={whisper_decoder}")
    print(f"selected_whisper_tokenizer={whisper_tokenizer}")

    setup_dir = args.setup_dir or Path(".")
    requirements = requirement_files(setup_dir)
    wheels = toolkit_wheels(setup_dir)
    print(f"setup_dir={setup_dir}")
    print("requirements_files=" + joined_paths(requirements))
    print("amlnn_lite_wheels=" + joined_paths(wheels))

    devices = video_devices()
    adla_nodes = adla_device_nodes()
    adla_sysfs = adla_sysfs_devices()
    print("video_devices=" + (" ".join(devices) if devices else "none"))
    print("adla_device_nodes=" + (" ".join(adla_nodes) if adla_nodes else "none"))
    print_ocr_status(args, adla_nodes)
    print("adla_sysfs_devices=" + (" ".join(adla_sysfs) if adla_sysfs else "none"))
    spi_lcd_helpers = spi_lcd_helper_candidates()
    spi_lcd_helper = ready_path(spi_lcd_helpers)
    spi_node = Path(args.spi)
    gpioset = shutil.which("gpioset")
    arecord = shutil.which("arecord")
    amixer = shutil.which("amixer")
    analog_overlay_state = overlay_state(
        ANALOG_MIC_OVERLAY_CONFIG,
        ANALOG_MIC_REQUIRED_OVERLAY,
    )
    print("spi_lcd_helper_candidates=" + joined_paths(spi_lcd_helpers))
    print("spi_lcd_helper=" + (f"ready:{spi_lcd_helper}" if spi_lcd_helper else "missing"))
    print(f"spi_device={args.spi}")
    print(f"spi_device_node={'present' if spi_node.exists() else 'missing'}")
    print(f"spi_lcd_reset_line={args.reset_line}")
    print(f"spi_lcd_dc_line={args.dc_line}")
    print("command_gpioset=" + (f"present:{gpioset}" if gpioset else "missing"))
    print("command_arecord=" + (f"present:{arecord}" if arecord else "missing"))
    print("command_amixer=" + (f"present:{amixer}" if amixer else "missing"))
    print(f"analog_mic_device={ANALOG_MIC_DEVICE}")
    print(f"analog_mic_required_overlay={ANALOG_MIC_REQUIRED_OVERLAY}")
    print(f"analog_mic_overlay_config={ANALOG_MIC_OVERLAY_CONFIG}")
    print(f"analog_mic_overlay_state={analog_overlay_state}")
    print(f"analog_mic_route_command={ANALOG_MIC_ROUTE_COMMAND}")

    deps_ready = runtime_state == "present" and cv2_state == "present" and numpy_state == "present"
    npu_ready = probe_state == "present"
    model_ready = model_path.exists()
    image_ready = bool(files)
    image_script_ready = IMAGE_SCRIPT.exists()
    usb_camera_script_ready = USB_CAMERA_SCRIPT.exists()
    usb_camera_spi_lcd_script_ready = USB_CAMERA_SPI_LCD_SCRIPT.exists()
    camera_ready = bool(devices)
    whisper_deps_ready = (
        runtime_state == "present"
        and numpy_state == "present"
        and transformers_state == "present"
        and librosa_state == "present"
    )
    whisper_assets_ready = (
        WHISPER_SCRIPT.exists()
        and whisper_encoder.is_file()
        and whisper_decoder.is_file()
        and whisper_tokenizer.is_dir()
    )
    picoclaw_local_voice_ready = (
        os.access(BUNDLED_WHISPER_DEMO, os.X_OK)
        and BUNDLED_WHISPER_DATA.is_file()
        and BUNDLED_WHISPER_TOKENIZER_INFO.is_file()
        and BUNDLED_WHISPER_ENCODER.is_file()
        and BUNDLED_WHISPER_DECODER.is_file()
        and arecord is not None
    )
    spi_lcd_ready = (
        SPI_LCD_MODULE.exists()
        and spi_lcd_helper is not None
        and spi_node.exists()
        and spidev_state == "present"
        and (gpiod_state == "present" or gpioset is not None)
    )
    print(f"yolov8n_image_ready={'yes' if deps_ready and npu_ready and model_ready and image_ready and image_script_ready else 'no'}")
    print(f"yolov8n_usb_camera_ready={'yes' if deps_ready and npu_ready and model_ready and usb_camera_script_ready and camera_ready else 'no'}")
    print(
        "yolov8n_usb_camera_spi_lcd_ready="
        + (
            "yes"
            if deps_ready
            and npu_ready
            and model_ready
            and camera_ready
            and usb_camera_spi_lcd_script_ready
            and spi_lcd_ready
            else "no"
        )
    )
    print(
        "whisper_file_ready="
        + ("yes" if whisper_deps_ready and npu_ready and whisper_assets_ready else "no")
    )
    print(
        "whisper_microphone_ready="
        + (
            "yes"
            if whisper_deps_ready and npu_ready and whisper_assets_ready and arecord is not None
            else "no"
        )
    )
    print(
        "whisper_analog_microphone_ready="
        + (
            "yes"
            if whisper_deps_ready
            and npu_ready
            and whisper_assets_ready
            and arecord is not None
            and amixer is not None
            and analog_overlay_state == "present"
            else "no"
        )
    )
    print(f"picoclaw_local_voice_ready={'yes' if picoclaw_local_voice_ready else 'no'}")

    if runtime_state.startswith("missing"):
        print(f"missing_runtime_note=create/activate conda env {args.conda_env} and install amlnn_edge_toolkit_lite wheel")
    if cv2_state.startswith("missing"):
        print(f"missing_cv2_note=install opencv-python inside conda env {args.conda_env}")
    if transformers_state.startswith("missing") or librosa_state.startswith("missing"):
        print(
            f"missing_whisper_python_note=install transformers and librosa inside conda env "
            f"{args.conda_env}"
        )
    if spidev_state.startswith("missing"):
        print(
            f"missing_spidev_note=install spidev into the Python used for inference, for example: "
            f"{conda_command(args)} run -n {args.conda_env} pip install spidev"
        )
    if gpiod_state.startswith("missing") and gpioset is None:
        print("missing_gpio_note=install with: sudo apt install gpiod python3-libgpiod")
    if not model_ready:
        print(f"missing_model_note=expected bundled or user-provided ADLA model at {model_path}")
    if not npu_ready:
        print("missing_npu_runtime_note=AMLNNLite could not initialize the ADLA runtime and load the model")
    if not adla_nodes:
        print("missing_adla_device_note=no /dev/adla* device node is visible in this execution environment")
    if adla_sysfs and not adla_nodes:
        print("adla_device_visibility_note=sysfs reports ADLA, but /dev/adla* is not visible; rerun status from a shell that has hardware device access")
    if not image_ready:
        print(f"missing_image_note=expected at least one image under {image_dir}")
    if not image_script_ready:
        print(f"missing_image_script_note=expected bundled image script at {IMAGE_SCRIPT}")
    if not usb_camera_script_ready:
        print(f"missing_usb_camera_script_note=expected bundled USB camera script at {USB_CAMERA_SCRIPT}")
    if not usb_camera_spi_lcd_script_ready:
        print(f"missing_usb_camera_spi_lcd_script_note=expected bundled USB camera + SPI LCD script at {USB_CAMERA_SPI_LCD_SCRIPT}")
    if not SPI_LCD_MODULE.exists():
        print(f"missing_spi_lcd_module_note=expected bundled SPI LCD renderer at {SPI_LCD_MODULE}")
    if spi_lcd_helper is None:
        print("missing_spi_lcd_helper_note=install or keep the VIM 5 hardware-control skill so spi_lcd_st7735.py is available")
    if not spi_node.exists():
        print("missing_spi_lcd_node_note=enable spi1-lcd in fdt_overlays and reboot so /dev/spidev1.0 is present")
    if not requirements:
        print("missing_requirements_note=no requirements.txt found under setup dir; pass --setup-dir or --requirements for the SDK/package directory")
    if not wheels:
        print("missing_wheel_note=no amlnn_edge_toolkit_lite wheel found under setup dir; pass --setup-dir or --wheel for the SDK/package directory")
    if not camera_ready:
        print("missing_camera_note=no /dev/video* devices found")
    if not WHISPER_SCRIPT.exists():
        print(f"missing_whisper_script_note=expected bundled Whisper script at {WHISPER_SCRIPT}")
    if not whisper_encoder.is_file():
        print(f"missing_whisper_encoder_note=expected Whisper encoder at {whisper_encoder}")
    if not whisper_decoder.is_file():
        print(f"missing_whisper_decoder_note=expected Whisper decoder at {whisper_decoder}")
    if not whisper_tokenizer.is_dir():
        print(f"missing_whisper_tokenizer_note=expected Whisper tokenizer at {whisper_tokenizer}")
    if not os.access(BUNDLED_WHISPER_DEMO, os.X_OK):
        print(f"missing_whisper_demo_note=expected executable VIM 5 ARM64 runtime at {BUNDLED_WHISPER_DEMO}")
    if not BUNDLED_WHISPER_DATA.is_file() or not BUNDLED_WHISPER_TOKENIZER_INFO.is_file():
        print(f"missing_whisper_data_bin_note=expected C++ runtime data under {BUNDLED_WHISPER_DATA.parent}")
    if arecord is None:
        print("missing_arecord_note=install alsa-utils for real-time microphone capture")
    if amixer is None:
        print("missing_amixer_note=install alsa-utils for analog MIC route setup")
    if analog_overlay_state != "present":
        print(
            "missing_analog_mic_overlay_note=set fdt_overlays=ext-board-codec in "
            f"{ANALOG_MIC_OVERLAY_CONFIG} and reboot before using {ANALOG_MIC_DEVICE}"
        )
    return 0


def cmd_commands(args: argparse.Namespace) -> int:
    print("setup_commands_begin")
    for line in setup_command_lines(args):
        print(line)
    print("setup_commands_end")
    print("image_command=" + cmd_image(args))
    print("usb_camera_command=" + cmd_usb(args))
    print("usb_camera_spi_lcd_command=" + cmd_usb_camera_spi_lcd(args))
    print("whisper_microphone_command=" + cmd_whisper_microphone(args))
    return 0


def add_runtime_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--conda-env", default=DEFAULT_CONDA_ENV)
    parser.add_argument("--conda", default="", help="Override conda executable; default auto-detects common installs")
    parser.add_argument("--python", default="", help="Override Python command; default uses conda run")


def add_setup_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--setup-dir", type=Path, default=None)
    parser.add_argument("--requirements", type=Path, default=None)
    parser.add_argument("--wheel", type=Path, default=None)


def add_inference_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--model-path", type=Path, default=None)
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--nms", type=float, default=0.4)


def add_image_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--image-dir", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=Path("yolov8n_result"))
    parser.add_argument("--perf-visualize", action="store_true")


def add_usb_args(parser: argparse.ArgumentParser, display_default: str = "auto") -> None:
    parser.add_argument("--camera", default="/dev/video0")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--fps", type=float, default=30.0)
    parser.add_argument("--fourcc", default="MJPG")
    parser.add_argument("--display", choices=("auto", "on", "off"), default=display_default)
    parser.add_argument("--max-frames", type=int, default=0)
    parser.add_argument("--output", default="")


def add_spi_lcd_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--lcd", choices=("on", "off"), default="on")
    parser.add_argument("--lcd-max-items", type=int, choices=range(1, 6), default=5, metavar="1-5")
    parser.add_argument("--lcd-refresh", type=float, default=0.5)
    parser.add_argument("--spi", default="/dev/spidev1.0")
    parser.add_argument("--reset-line", default="GPIOD_5")
    parser.add_argument("--dc-line", default="GPIOM_1")
    parser.add_argument("--gpio-mode", choices=("auto", "gpiod", "gpioset"), default="auto")
    parser.add_argument("--speed-hz", type=int, default=8_000_000)
    parser.add_argument("--perf-log-interval", type=float, default=0.0)
    parser.add_argument("--log", action="store_true")


def add_whisper_asset_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--whisper-encoder", type=Path, default=None)
    parser.add_argument("--whisper-decoder", type=Path, default=None)
    parser.add_argument("--whisper-tokenizer", type=Path, default=None)


def add_whisper_language_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--language", default="auto")


def add_whisper_microphone_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--device", default=PDM_MIC_DEVICE)
    parser.add_argument("--capture-rate", type=int, default=None)
    parser.add_argument("--capture-channels", type=int, default=None)
    parser.add_argument("--mic-channel", default="0")
    parser.add_argument("--silence-ms", type=int, default=1000)
    parser.add_argument("--max-utterance-seconds", type=float, default=15.0)
    parser.add_argument("--energy-threshold", type=float, default=0.0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    status = subparsers.add_parser("status", help="print VIM 5 NPU skill status")
    add_runtime_args(status)
    add_setup_args(status)
    add_inference_args(status)
    add_image_args(status)
    add_spi_lcd_args(status)
    add_whisper_asset_args(status)
    status.add_argument("--ocr-python", type=Path, help="Python executable in the separate AMLNN OCR environment")
    status.set_defaults(func=cmd_status)

    setup = subparsers.add_parser("setup-commands", help="print conda setup commands for the VIM 5 NPU Python environment")
    add_runtime_args(setup)
    add_setup_args(setup)
    setup.set_defaults(func=cmd_setup_commands)

    commands = subparsers.add_parser("commands", help="print setup, image, and USB camera commands")
    add_runtime_args(commands)
    add_setup_args(commands)
    add_inference_args(commands)
    add_image_args(commands)
    add_usb_args(commands)
    add_spi_lcd_args(commands)
    add_whisper_asset_args(commands)
    add_whisper_language_arg(commands)
    add_whisper_microphone_args(commands)
    commands.set_defaults(func=cmd_commands)

    image = subparsers.add_parser("image-command", help="print the bundled YOLOv8n image inference command")
    add_runtime_args(image)
    add_inference_args(image)
    add_image_args(image)
    image.set_defaults(func=lambda args: print(cmd_image(args)) or 0)

    usb = subparsers.add_parser("usb-camera-command", help="print the bundled YOLOv8n USB camera command")
    add_runtime_args(usb)
    add_inference_args(usb)
    add_usb_args(usb)
    usb.set_defaults(func=lambda args: print(cmd_usb(args)) or 0)

    usb_camera_spi_lcd = subparsers.add_parser(
        "usb-camera-spi-lcd-command",
        help="print the bundled YOLOv8n USB camera + SPI LCD command",
    )
    add_runtime_args(usb_camera_spi_lcd)
    add_inference_args(usb_camera_spi_lcd)
    add_usb_args(usb_camera_spi_lcd, display_default="off")
    add_spi_lcd_args(usb_camera_spi_lcd)
    usb_camera_spi_lcd.set_defaults(func=lambda args: print(cmd_usb_camera_spi_lcd(args)) or 0)

    whisper_file = subparsers.add_parser(
        "whisper-file-command",
        help="print the bundled Whisper audio-file inference command",
    )
    add_runtime_args(whisper_file)
    add_whisper_asset_args(whisper_file)
    add_whisper_language_arg(whisper_file)
    whisper_file.add_argument("--audio-file", type=Path, required=True)
    whisper_file.set_defaults(func=lambda args: print(cmd_whisper_file(args)) or 0)

    whisper_microphone = subparsers.add_parser(
        "whisper-microphone-command",
        help="print the bundled Whisper real-time microphone command",
    )
    add_runtime_args(whisper_microphone)
    add_whisper_asset_args(whisper_microphone)
    add_whisper_language_arg(whisper_microphone)
    add_whisper_microphone_args(whisper_microphone)
    whisper_microphone.set_defaults(func=lambda args: print(cmd_whisper_microphone(args)) or 0)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
