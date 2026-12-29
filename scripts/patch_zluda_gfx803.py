"""Apply small ZLUDA/gfx803 workarounds without touching the ZLUDA runtime.

Run from the repo root:
    python scripts/patch_zluda_gfx803.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ORIGINAL = """    def timestep(self, sigma):
        log_sigma = sigma.log()
        dists = log_sigma.to(self.log_sigmas.device) - self.log_sigmas[:, None]
        return dists.abs().argmin(dim=0).view(sigma.shape).to(sigma.device)

    def sigma(self, timestep):
        t = torch.clamp(timestep.float().to(self.log_sigmas.device), min=0, max=(len(self.sigmas) - 1))
        low_idx = t.floor().long()
        high_idx = t.ceil().long()
        w = t.frac()
        log_sigma = (1 - w) * self.log_sigmas[low_idx] + w * self.log_sigmas[high_idx]
        return log_sigma.exp().to(timestep.device)"""

PATCHED = """    def timestep(self, sigma):
        # TEMPORARY ZLUDA/gfx803 workaround: keep tiny sigma math on CPU to avoid fake async "CUDA OOM" on ZLUDA.
        # Remove when ZLUDA/HIP no longer misreports this op on gfx803.
        log_sigmas = self.log_sigmas.detach().cpu()
        log_sigma = sigma.detach().cpu().log()
        dists = log_sigma - log_sigmas[:, None]
        return dists.abs().argmin(dim=0).view(sigma.shape)

    def sigma(self, timestep):
        # TEMPORARY ZLUDA/gfx803 workaround: keep tiny sigma math on CPU to avoid fake async "CUDA OOM" on ZLUDA.
        # Remove when ZLUDA/HIP no longer misreports this op on gfx803.
        t = torch.clamp(timestep.detach().float().cpu(), min=0, max=(len(self.sigmas) - 1))
        low_idx = t.floor().long()
        high_idx = t.ceil().long()
        w = t.frac()
        log_sigmas = self.log_sigmas.detach().cpu()
        log_sigma = (1 - w) * log_sigmas[low_idx] + w * log_sigmas[high_idx]
        return log_sigma.exp()"""

# Previous temporary form (returned to input device) -> upgrade to CPU-returning form.
PREV = """    def timestep(self, sigma):
        # TEMPORARY ZLUDA/gfx803 workaround: keep tiny sigma math on CPU to avoid a fake async "CUDA OOM" on ZLUDA.
        # Remove when ZLUDA/HIP no longer misreports this op on gfx803.
        log_sigmas = self.log_sigmas.detach().cpu()
        log_sigma = sigma.detach().cpu().log()
        dists = log_sigma - log_sigmas[:, None]
        return dists.abs().argmin(dim=0).view(sigma.shape).to(sigma.device)

    def sigma(self, timestep):
        # TEMPORARY ZLUDA/gfx803 workaround: keep tiny sigma math on CPU to avoid a fake async "CUDA OOM" on ZLUDA.
        # Remove when ZLUDA/HIP no longer misreports this op on gfx803.
        t = torch.clamp(timestep.detach().float().cpu(), min=0, max=(len(self.sigmas) - 1))
        low_idx = t.floor().long()
        high_idx = t.ceil().long()
        w = t.frac()
        log_sigmas = self.log_sigmas.detach().cpu()
        log_sigma = (1 - w) * log_sigmas[low_idx] + w * log_sigmas[high_idx]
        return log_sigma.exp().to(timestep.device)"""


def main():
    path = ROOT / "comfy/model_sampling.py"
    text = path.read_text(encoding="utf-8")
    if PATCHED in text:
        print(f"already patched: {path}")
        return
    if PREV in text:
        path.write_text(text.replace(PREV, PATCHED), encoding="utf-8")
        print(f"upgraded patch: {path}")
        return
    if ORIGINAL not in text:
        raise SystemExit(f"pattern not found (file changed?): {path}")
    path.write_text(text.replace(ORIGINAL, PATCHED), encoding="utf-8")
    print(f"patched: {path}")


if __name__ == "__main__":
    main()
