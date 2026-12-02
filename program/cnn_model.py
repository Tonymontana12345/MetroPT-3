"""MetroPT four-sensor CNN and inference on a single completed window."""
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import pairwise_distances_argmin_min
from threadpoolctl import threadpool_limits
from torch import nn

MODEL_FILE = Path(__file__).resolve().parents[1] / "Model" / "metropt_cnn_3layer_v1.pt"


class FourSensorAutoencoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Conv1d(4, 32, 5, padding=2), nn.ReLU(),
            nn.Conv1d(32, 16, 3, padding=1), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(16, 8, 3, padding=1), nn.ReLU())
        self.decoder = nn.Sequential(
            nn.ConvTranspose1d(8, 16, 2, stride=2), nn.ReLU(),
            nn.Conv1d(16, 32, 3, padding=1), nn.ReLU(),
            nn.Conv1d(32, 4, 3, padding=1))

    def forward(self, x):
        return self.decoder(self.encoder(x))


class MetroPTScorer:
    """Load once per process. score() returns the CNN distance percentile, 0–100."""

    def __init__(self, path=MODEL_FILE):
        bundle = torch.load(path, map_location="cpu", weights_only=True)
        if bundle["version"] != 1:
            raise ValueError("지원하지 않는 모델 버전입니다.")
        self.channels = bundle["channels"]
        self.window_size = bundle["window_size"]
        self.stride = bundle["stride"]
        self.max_gap_seconds = bundle["max_gap_seconds"]
        self.mean = bundle["mean"].numpy()
        self.scale = bundle["scale"].numpy()
        self.centers = bundle["centers"].numpy()
        self.reference = bundle["reference_distances"].numpy()
        model = FourSensorAutoencoder()
        model.load_state_dict(bundle["state_dict"])
        self.encoder = model.encoder.eval()

    @torch.inference_mode()
    def score(self, window: pd.DataFrame) -> float:
        """Score consecutive sensor rows indexed by ascending timestamp."""
        if len(window) != self.window_size:
            raise ValueError(f"한 윈도우에 정확히 {self.window_size}개 관측이 필요합니다.")
        times = window.index
        if (not isinstance(times, pd.DatetimeIndex) or times.hasnans
                or not times.is_monotonic_increasing or not times.is_unique):
            raise ValueError("중복 없는 오름차순 DatetimeIndex가 필요합니다.")
        if (times[1:] - times[:-1]).max() > pd.Timedelta(seconds=self.max_gap_seconds):
            raise ValueError("수집 공백을 가로지르는 윈도우입니다.")
        values = window[self.channels].to_numpy(dtype=np.float64)
        if not np.isfinite(values).all():
            raise ValueError("유한한 센서값이 필요합니다.")
        return float(self.score_windows(values[None, :, :])[0])

    @torch.inference_mode()
    def score_windows(self, windows: np.ndarray) -> np.ndarray:
        """Score a batch of validated, gap-free windows in stored channel order."""
        scaled = ((windows - self.mean) / self.scale).astype(np.float32)
        inputs = torch.from_numpy(np.ascontiguousarray(scaled.transpose(0, 2, 1)))
        latent = self.encoder(inputs).flatten(1).numpy()
        with threadpool_limits(limits=1):
            _, distances = pairwise_distances_argmin_min(latent, self.centers)
        ranks = self.reference.searchsorted(distances, side="right")
        return 100 * ranks / len(self.reference)
