# ADR 0005: Homelab-only compute, GPU time-shared with serving, operator parked

Status: proposed

## Context

ADR 0001 assumes a shared Dagster deployment that runs training as Kubernetes Jobs on the
cluster's GPU. In practice:

- There is no Dagster deployment in the homelab yet.
- The only GPU is one 12 GB RTX 4070 SUPER on `mlops-work-00`. It serves vLLM for
  OpenWebUI, kagent, and OpenWebUI's background tasks (homelab ADR-0008). It has no MIG,
  and vLLM reserves most of its memory, so training and serving can't run at the same time.
- A second GPU is on the roadmap.
- Training, models, datasets, and artifacts stay in the homelab. No rented compute, and no
  data leaves the LAN. Only `n8n.teaglebuilt.tech` is publicly reachable, and that doesn't
  change (homelab public-exposure ADR).
- ADR 0003 names TorchTitan for pretraining. Pretraining isn't practical on this hardware.

## Decision

1. **Scope v0 to fine-tuning and training-free modification.** In scope:
   - QLoRA/LoRA supervised fine-tuning with TRL or Unsloth: 4B or smaller by default,
     8B at most.
   - Weight modification such as heretic abliteration, 4B or smaller in bf16.
   - The binding limit is measured peak VRAM of 11 GiB or less. Parameter count only
     approximates it.
   - Pretraining is out of scope until there's dedicated hardware.
2. **Keep Dagster as the orchestrator.** Run it locally with `dagster dev` first, and
   deploy it to `mlops` once a run succeeds end to end.
3. **Launch GPU steps as plain Kubernetes Jobs through dagster-k8s Pipes.** A
   `PipesK8sClient` launches the Job manifests in `kubernetes/jobs/` and streams logs and
   metadata back to Dagster. SkyPilot isn't used: with one cluster and one GPU it would add
   an API server and a second job model and buy nothing. With this change ADR 0001 applies
   as written again.
4. **Give the GPU to one workload at a time, in declared training windows.** A window runs
   in this order:
   1. Scale `vllm-selfhosted` to 0 and wait for its pod to exit.
   2. Run the Job.
   3. Run the eval in the same window.
   4. Scale vLLM back to 1. A `finally` handler always does this, whether the run
      succeeded or not.

   The Dagster asset owns this sequence. `task heretic:run` stays for manual runs and gets
   the same restore guarantee from `wait` plus a `trap`.

   Other settings:
   - No time-slicing, because it doesn't divide memory.
   - Taint `mlops-work-00` with `nvidia.com/gpu=present:NoSchedule`. vLLM and training
     Jobs tolerate the taint and keep their nodeSelector.
   - Training Jobs use a PriorityClass below serving.
   - Kueue waits for the second GPU, which then gets its own ResourceFlavor and training
     queue.
5. **Keep all data in SeaweedFS, with a PVC for the base-model cache.**
   - Hugging Face base weights live on a PVC. Revisions are pinned, and Jobs set
     `HF_HUB_OFFLINE=1`.
   - Everything else lives in one `model-factory` bucket:
     - `datasets/<name>/<version>/`
     - `runs/<run_id>/{checkpoints,adapters,eval,logs}/`
     - `releases/<model>/<version>/`
     - optionally `base/<model>@<rev>/` as a mirror of the cache
   - Each run gets S3 credentials scoped to its own `runs/<run_id>/` prefix.
   - SeaweedFS is the source of truth. PVC copies are caches.
   - Every artifact records its source model revision, config hash, and run or trial id.
6. **Releases come in two kinds.**
   - **Adapters** must be trained on the exact base revision vLLM serves. A promoted
     adapter is copied to `releases/` and loaded by vLLM (`--enable-lora`, with
     `--max-lora-rank` at least the trained rank) under a new model name. It's routed
     through `ai-gateway`, so it appears in OpenWebUI's model picker and as a kagent
     ModelConfig. The `vllm-selfhosted` base alias stays stable.
   - **Full weights**, from heretic or a merged fine-tune, are a new vLLM profile, not an
     adapter. With one GPU only one base can be loaded at a time. Promoting full weights
     swaps the served base, and every adapter trained on the old base stops matching.
     Adapters can be trained on modified weights, but they are then tied to that base.
7. **Park the Go operator.** The `ai.teaglebuilt.io` CRDs and controllers stay in the
   repo but aren't deployed. Dagster owns run state. The operator comes back later as a
   declarative layer that launches Dagster runs and mirrors status, never as a second
   state machine (ADR 0001).

## Run guardrails

These replace the rented-compute guardrails (autostop and dollar caps).

**Run limits**
- Every Job sets `activeDeadlineSeconds`: the measured run time plus 50%, or 6 h for
  heretic.
- Every Job sets `backoffLimit` to 2 or less, so a crash loop can't hold the GPU.
- Training checkpoints every N steps to `runs/<id>/checkpoints` and resumes from there
  when retried.

**Restoring serving**
- A CronJob scales vLLM back to 1 whenever no `component=model-factory` Job is active.
  Restoring chat therefore doesn't depend on the launching client staying up.
- If GitOps self-heal manages vLLM's replica count, the window pauses sync or ignores
  `replicas`. Otherwise sync would undo the scale-down and kill the run.

**Data and promotion**
- Data stays on the LAN, but trained weights memorize data and are served to OpenWebUI
  and kagent. Datasets are still scrubbed for secrets and PII, and their licenses are
  still checked.
- Only allowed data sources are used: public permissively licensed data and code you
  wrote.
- Factory trajectories, OpenWebUI chats, and Claude Code traces are excluded until the
  provider-terms decision is made. That question is about terms of use, not where the
  data lives.
- Promotion requires a passed eval gate and a human approval. The eval runs on the
  precision that will be served. For modified weights, the gate includes a small
  capability check (for example an MMLU or GSM8K subset) in addition to refusal and KL
  metrics.
- Baseline scores are cached, so each window only scores the candidate.
- Decensored models are kept out of kagent tool use by default.

## Consequences

- Every training window takes chat and kagent down for the length of the run plus vLLM's
  restart time. Runs are serialized.
- No compute cost and no external dependencies. Data never leaves the homelab.
- Fine-tuning is QLoRA-bound: about 4B comfortably, 8B tight. Qwen3.5's 248k vocabulary
  needs fused or chunked cross-entropy (Unsloth, Liger, or cut-CE).
- Adapters must be trained on the exact base model vLLM serves. Choosing a new base,
  including promoting modified weights, means retraining every adapter.
- The second GPU removes the downtime. Kueue arrives with it, and serving and training
  each get a dedicated card.
- Heretic is archived (2.1.0 is the last release), so it is pinned as a frozen dependency.

## To verify before implementation

**Platform**
- Whether GitOps self-heal touches vLLM's replica count.
- How long vLLM takes to start cold. This is how long chat is down after each window.
- `vllm-pvc` access mode and free space for a shared HF cache.
- Free node RAM against the Job's 28Gi limit, for full-precision merge and export.
- SeaweedFS: whether it supports policies scoped to one prefix, and its throughput for
  multi-GB weights.

**Training stack**
- TRL, PEFT, and Unsloth support for `qwen3_5`, including flash-linear-attention
  (GatedDeltaNet) kernels on sm_89.
- bitsandbytes and QLoRA on the cu130 image.

**vLLM**
- vLLM serves LoRA on `Qwen3_5ForConditionalGeneration` (with `--language-model-only`),
  including on an AWQ-quantized base if the "AWQ 7–8B" plan goes ahead.
- Runtime adapter loading (`VLLM_ALLOW_RUNTIME_LORA_UPDATING`), so promotion doesn't
  require a pod restart.

**Dagster and datasets**
- Whether a Pipes-launched Job keeps `generateName`.
- Pin the revisions of heretic's prompt datasets, which it downloads from HF at runtime,
  or mirror them to `datasets/`.

## Also fix

- The project specs use `model-factory.teaglebuilt.io/v1alpha1 kind: Project`, while the
  operator serves `ai.teaglebuilt.io/v1alpha1 kind: ModelProject`. Pick one.
- `projects/world-building/project.yaml` is named `solaris`. Rename the directory or the
  project.
- Rename `projects/*/expirements` to `experiments`.
- Fill in the empty experiment, model, and eval specs for `typesafe-ai` before the first run.
- `kubernetes/jobs/heretic-qwen35-4b.yaml` needs the GPU toleration.
- `outputs.uri` in `catalog/modifiers/heretic/modification.qwen35-4b.yaml` should point at
  SeaweedFS `releases/`, not `pvc://vllm-pvc`.
- `task heretic:run` exits without waiting. Add `wait` plus a `trap` that restores vLLM.

## Supersedes

Narrows ADR 0003: no pretraining in v0. ADR 0001 is unchanged, since training runs as
on-cluster Kubernetes Jobs as it describes.
