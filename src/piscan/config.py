"""Typed YAML configuration loader for PiScanQRCode."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
import os
from pathlib import Path
from typing import Any

import yaml


@dataclass
class DisplayConfig:
    width: int = 480
    height: int = 800
    fullscreen: bool = True
    mirror_mode: bool = True
    show_ai_boxes: bool = True
    window_title: str = "PiScan QR Prize Kiosk"


@dataclass
class CameraConfig:
    backend: str = "auto"
    sensor_size: tuple[int, int] = (1920, 1080)
    preview_rotation: int = 0
    hw_mirror: bool = False
    af_mode: str = "continuous"
    af_speed: str = "fast"
    fps: int = 30
    mock_source: str = ""


@dataclass
class HailoConfig:
    enabled: bool = True
    hef_path: str = "/usr/share/hailo-models/yolov8s.hef"
    confidence_threshold: float = 0.40
    target_classes: list[str] = field(default_factory=lambda: ["cell phone", "book", "laptop"])
    crop_padding_ratio: float = 0.15
    infer_every_n_frames: int = 2


@dataclass
class QRConfig:
    use_zxing: bool = True
    use_opencv_fallback: bool = True
    center_reticle_ratio: float = 0.65
    full_frame_every_n_frames: int = 5
    cooldown_seconds: float = 2.5


@dataclass
class StorageConfig:
    db_path: str = "data/scans.db"
    max_history_ui: int = 25


@dataclass
class ApiResponseMapping:
    success_field: str = "success"
    status_field: str = "status"
    winner_name_field: str = "winner_name"
    prize_name_field: str = "prize_name"
    message_field: str = "message"


@dataclass
class ApiConfig:
    enabled: bool = True
    url: str = "http://127.0.0.1:8080/api/prize/claim"
    method: str = "POST"
    headers: dict[str, str] = field(default_factory=dict)
    timeout_sec: float = 5.0
    device_id: str = "pi5-kiosk-01"
    payload_field: str = "qr_code"
    extra_fields: dict[str, Any] = field(default_factory=dict)
    retry_interval_sec: float = 15.0
    max_retries: int = 20
    response_mapping: ApiResponseMapping = field(default_factory=ApiResponseMapping)


@dataclass
class ActionsConfig:
    beep_enabled: bool = True
    gpio_enabled: bool = False
    gpio_pin_success: int = 17
    gpio_pulse_sec: float = 1.0


@dataclass
class AppConfig:
    display: DisplayConfig = field(default_factory=DisplayConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)
    hailo: HailoConfig = field(default_factory=HailoConfig)
    qr: QRConfig = field(default_factory=QRConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    api: ApiConfig = field(default_factory=ApiConfig)
    actions: ActionsConfig = field(default_factory=ActionsConfig)


def _merge_dataclass(cls: type[Any], data: dict[str, Any] | None) -> Any:
    if not data:
        return cls()
    valid_names = {f.name for f in fields(cls)}
    kwargs: dict[str, Any] = {}
    for key, value in data.items():
        if key not in valid_names:
            continue
        if cls is CameraConfig and key == "sensor_size" and isinstance(value, list):
            kwargs[key] = (int(value[0]), int(value[1]))
        elif cls is ApiConfig and key == "response_mapping" and isinstance(value, dict):
            kwargs[key] = _merge_dataclass(ApiResponseMapping, value)
        else:
            kwargs[key] = value
    return cls(**kwargs)


def _apply_env_overrides(cfg: AppConfig) -> AppConfig:
    """Override sensitive or deployment-specific fields from environment variables."""
    api_url = os.environ.get("PISCAN_API_URL", "").strip()
    if api_url:
        cfg.api.url = api_url

    api_token = os.environ.get("PISCAN_API_TOKEN", "").strip()
    if api_token:
        cfg.api.headers["Authorization"] = (
            api_token if api_token.lower().startswith("bearer ") else f"Bearer {api_token}"
        )

    api_key = os.environ.get("PISCAN_API_KEY", "").strip()
    if api_key:
        cfg.api.headers["X-API-Key"] = api_key

    device_id = os.environ.get("PISCAN_DEVICE_ID", "").strip()
    if device_id:
        cfg.api.device_id = device_id

    db_path = os.environ.get("PISCAN_DB_PATH", "").strip()
    if db_path:
        cfg.storage.db_path = db_path

    return cfg


def load_config(path: str | Path | None = None) -> AppConfig:
    """Load configuration from YAML (env PISCAN_CONFIG -> production.yaml -> default.yaml)."""
    if path is None:
        env_path = os.environ.get("PISCAN_CONFIG", "").strip()
        if env_path:
            path = Path(env_path)
        elif Path("config/production.yaml").exists():
            path = Path("config/production.yaml")
        elif Path("config/default.yaml").exists():
            path = Path("config/default.yaml")
        else:
            return _apply_env_overrides(AppConfig())

    cfg_path = Path(path)
    if not cfg_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {cfg_path}")

    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    cfg = AppConfig(
        display=_merge_dataclass(DisplayConfig, raw.get("display")),
        camera=_merge_dataclass(CameraConfig, raw.get("camera")),
        hailo=_merge_dataclass(HailoConfig, raw.get("hailo")),
        qr=_merge_dataclass(QRConfig, raw.get("qr")),
        storage=_merge_dataclass(StorageConfig, raw.get("storage")),
        api=_merge_dataclass(ApiConfig, raw.get("api")),
        actions=_merge_dataclass(ActionsConfig, raw.get("actions")),
    )
    return _apply_env_overrides(cfg)
