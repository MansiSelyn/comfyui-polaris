"""Apply TEMPORARY ZLUDA/gfx803 workarounds without touching the ZLUDA runtime.

Run from the repo root:
    python scripts/patch_zluda_gfx803.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def apply(path, original, patched, prev_forms=()):
    text = path.read_text(encoding="utf-8")
    if patched in text:
        print(f"already patched: {path}")
        return
    for prev in prev_forms:
        if prev in text:
            path.write_text(text.replace(prev, patched), encoding="utf-8")
            print(f"upgraded patch: {path}")
            return
    if original not in text:
        raise SystemExit(f"pattern not found (file changed?): {path}")
    path.write_text(text.replace(original, patched), encoding="utf-8")
    print(f"patched: {path}")


def main():
    apply(
        ROOT / "comfy/model_sampling.py",
        original="""    def timestep(self, sigma):
        log_sigma = sigma.log()
        dists = log_sigma.to(self.log_sigmas.device) - self.log_sigmas[:, None]
        return dists.abs().argmin(dim=0).view(sigma.shape).to(sigma.device)

    def sigma(self, timestep):
        t = torch.clamp(timestep.float().to(self.log_sigmas.device), min=0, max=(len(self.sigmas) - 1))
        low_idx = t.floor().long()
        high_idx = t.ceil().long()
        w = t.frac()
        log_sigma = (1 - w) * self.log_sigmas[low_idx] + w * self.log_sigmas[high_idx]
        return log_sigma.exp().to(timestep.device)""",
        patched="""    def timestep(self, sigma):
        # TEMPORARY ZLUDA/gfx803 workaround: keep tiny sigma math on CPU to avoid fake async "CUDA OOM" on ZLUDA.
        # Remove when ZLUDA/HIP no longer misreports this op on gfx803.
        log_sigmas = self.log_sigmas.detach().cpu()
        log_sigma = sigma.detach().cpu().log()
        dists = log_sigma - log_sigmas[:, None]
        return dists.abs().argmin(dim=0).view(sigma.shape).to(sigma.device)

    def sigma(self, timestep):
        # TEMPORARY ZLUDA/gfx803 workaround: keep tiny sigma math on CPU to avoid fake async "CUDA OOM" on ZLUDA.
        # Remove when ZLUDA/HIP no longer misreports this op on gfx803.
        t = torch.clamp(timestep.detach().float().cpu(), min=0, max=(len(self.sigmas) - 1))
        low_idx = t.floor().long()
        high_idx = t.ceil().long()
        w = t.frac()
        log_sigmas = self.log_sigmas.detach().cpu()
        log_sigma = (1 - w) * log_sigmas[low_idx] + w * log_sigmas[high_idx]
        return log_sigma.exp().to(timestep.device)""",
        prev_forms=["""    def timestep(self, sigma):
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
        return log_sigma.exp()"""],
    )

    apply(
        ROOT / "comfy/samplers.py",
        original="""def normal_scheduler(model_sampling, steps, sgm=False, floor=False):
    s = model_sampling
    start = s.timestep(s.sigma_max)
    end = s.timestep(s.sigma_min)

    append_zero = True
    if sgm:
        timesteps = torch.linspace(start, end, steps + 1)[:-1]
    else:
        if math.isclose(float(s.sigma(end)), 0, abs_tol=0.00001):
            steps += 1
            append_zero = False
        timesteps = torch.linspace(start, end, steps)

    sigs = []
    for x in range(len(timesteps)):
        ts = timesteps[x]
        sigs.append(float(s.sigma(ts)))

    if append_zero:
        sigs += [0.0]

    return torch.FloatTensor(sigs)""",
        patched="""def normal_scheduler(model_sampling, steps, sgm=False, floor=False):
    # TEMPORARY ZLUDA/gfx803 workaround: keep scheduler endpoints on CPU to avoid fake async "CUDA OOM" on ZLUDA.
    s = model_sampling
    start = float(s.timestep(s.sigma_max))
    end = float(s.timestep(s.sigma_min))

    append_zero = True
    if sgm:
        timesteps = torch.linspace(start, end, steps + 1)[:-1]
    else:
        if math.isclose(float(s.sigma(torch.tensor(end))), 0, abs_tol=0.00001):
            steps += 1
            append_zero = False
        timesteps = torch.linspace(start, end, steps)

    sigs = []
    for x in range(len(timesteps)):
        ts = timesteps[x]
        sigs.append(float(s.sigma(ts)))

    if append_zero:
        sigs += [0.0]

    return torch.FloatTensor(sigs)""",
    )


if __name__ == "__main__":
    main()
