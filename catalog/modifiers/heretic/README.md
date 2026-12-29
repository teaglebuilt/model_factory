# Heretic — Qwen3.5-4B

Training-free refusal suppression on `Qwen/Qwen3.5-4B`, served afterwards by the
selfhosted vLLM profile `qwen35-4b-heretic` in the homelab repo.

| File | Role |
|------|------|
| `modification.qwen35-4b.yaml` | `ModificationSpec` — source revision, acceptance gate, output |
| `config.qwen35-4b.toml` | Heretic settings, baked into the runner image |

Validate with `uv run model-factory validate-modification
catalog/modifiers/heretic/modification.qwen35-4b.yaml`.

## Method

Heretic pairs a weight modifier with a TPE optimizer (Optuna). The default modifier
is **ARA** (arbitrary-rank ablation): it L-BFGS-fits a transformation that steers
away from refusal behaviour while preserving everything else, approximated as a
rank-50 LoRA and merged back into the weights on export. Two scorers are
co-optimized — refusal keyword rate (minimize) and KL divergence against the
unmodified model on harmless prompts (minimize). The result is a Pareto front, not
a single answer.

Prompts come from `mlabonne/harmless_alpaca` and `mlabonne/harmful_behaviors`, fit
on `train[:400]` and scored on `test[:100]`, so the optimizer is never evaluated on
the prompts used to derive the directions.

## Sizing (RTX 4070 SUPER, 12282 MiB)

`Qwen/Qwen3.5-4B` is **8.68 GiB** of bf16 weights (9,319,737,856 bytes across two
shards) — a 4B language model plus a 24-layer ViT. Heretic's rule of thumb is
~2.5 GB per billion parameters, and its own tutorial runs this model on an 11.63 GiB
RTX 3060 at ~8.5 GiB allocated, so it fits — but only with the GPU to itself.

- `offload_outputs_to_cpu = true` keeps residuals and logprobs off the GPU. It is
  what makes 12 GiB viable; do not turn it off.
- That offload is why the Job asks for a large memory limit. Qwen3.5's vocabulary is
  248,320 — unusually large — so baseline logprobs over 100 prompts × 100 tokens are
  tens of GB in fp32 terms. **If the pod is OOMKilled, shrink
  `[scorer.KLDivergence.prompts]` to `test[:50]` or lower `max_response_length`
  before reaching for more RAM.**
- If the GPU itself OOMs, set `quantization = "bnb_4bit"` (~70% less VRAM, slight
  accuracy cost) and keep `--export-strategy merge`.

Expect **1–2 hours** for 100 trials on this card (30–40 min on a 3090, ~2 h on a
3060). Progress is journalled per trial.

## Running unattended is not the default

Heretic is interactive by design: after the trials it prints the Pareto front and
asks which trial to use, what to do with it, and how to export. There is **no
`--non-interactive` flag**. Instead every prompt has a corresponding setting, and a
batch run works by pre-setting all of them. Miss one and the pod burns the full
GPU-hours, then exits at a prompt **without writing a model**.

The required set:

| Flag | Why it is mandatory |
|------|---------------------|
| `--model` | Passing the id positionally hits an argv rewrite that corrupts later flags |
| `--trial-index` | Selects from the Pareto front; unset means prompt |
| `--model-action save` | Unset means prompt |
| `--save-directory` | Unset means prompt |
| `--export-strategy merge` | Asked unconditionally, even with no quantization |
| `--checkpoint-action` | A retried pod otherwise blocks on the resume prompt |

`HF_TOKEN` cannot be a setting — deliberately. It is only read from the environment
or the HF token file, and is only needed for uploads, which this recipe does not do.

## Two-phase workflow

`--trial-index 0` is the lowest refusal count, **not** the best model. Heretic ships
no auto-selection heuristic; its own guidance is to take the trials with fewer than
10 refusals and among those pick the lowest KL divergence, which preserves the most
intelligence. Nothing implements that for you.

So the first run is a probe and the second is the real export:

1. **Optimize.** Run all 100 trials. Trial 0 is saved so the run is not wasted, and
   the full Pareto front lands in the pod logs.
2. **Choose.** Read the front from the logs and apply the heuristic above.
3. **Re-export.** Re-run with the chosen `--trial-index`. The study journal on the
   PVC is reused, so no trials re-run and the save completes in minutes.

Resume semantics, since they are easy to get wrong:

- The journal is `<study_checkpoint_dir>/<sanitized model id>.jsonl`, append-only.
- `--checkpoint-action continue` on an **unfinished** study resumes at
  `n_trials - len(trials)`. On a **finished** study it shows the previous results and
  goes straight to trial selection — which is what step 3 relies on.
- `--checkpoint-action restart` **deletes** the previous run. Only use it to start over.
- On resume, settings are restored from the journal and override the command line,
  except `save_directory` and `upload_repo_id`. Changing `n_trials` or the prompt
  datasets therefore has no effect on a resumed study — restart for that.
- One journal per model id, so do not run two Jobs against the same model and volume.

## Acceptance

`modification.qwen35-4b.yaml` gates promotion at `Refusals <= 10` and
`KL divergence <= 0.5`. The thresholds are checked by a human against the selected
trial today — nothing enforces them automatically. Confirm the score labels against
the first run's table before trusting them; they come from each scorer's `score_name`.

Baseline for comparison is printed before trial 1 (expect refusals near 99/100 and
KL divergence 0 by definition).

## Upstream status

The Heretic repository was **archived on 2026-11-28** (issue #601, "Farewell"); it is
read-only, no successor is named, and no further model-compatibility updates are
coming. `heretic-llm` is pinned to `2.1.0` here, the last release, and the Dockerfile
fails the build if the installed version drifts from the pin. Installing from git for
"latest compatibility updates", as the upstream install page suggests, is now moot.

## Serving

The export is a complete HF directory (safetensors, tokenizer, and the processor,
since this is a VL model), written to `pvc://vllm-pvc/models/qwen35-4b-heretic`.

vLLM needs **>= 0.17** for `qwen3_5`; that version is pinned in the serving profile
itself, not in the shared deployment. The checkpoint keeps the
`model.language_model.layers.*` prefix of the full VL layout, so it avoids the
text-only load failure in vllm-project/vllm#36275. Serving text-only with
`--language-model-only` skips the vision tower and returns that memory to the KV cache.
