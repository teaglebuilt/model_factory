# ADR 0005: Rented GPU compute via SkyPilot, R2 for data exchange, operator parked

Status: proposed

## Context

ADR 0001 assumes a shared Dagster deployment that runs training as Kubernetes Jobs on the
cluster's GPU. In practice:

- There is no Dagster deployment in the homelab yet.
- The only GPU is one 12 GB RTX 4070 SUPER on `mlops-work-00`, and it serves vLLM for
  OpenWebUI, kagent, and OpenWebUI's background tasks (homelab ADR-0008). Training on it
  means taking chat down.
- A second GPU is on the roadmap. Until it arrives, training runs on rented GPUs.
- Rented machines can't reach the homelab's internal storage. Only `n8n.teaglebuilt.tech`
  is publicly reachable, by design (homelab public-exposure ADR).
- ADR 0003 names TorchTitan for pretraining. Pretraining isn't practical at this scale.

## Decision

1. **Scope v0 to fine-tuning.** LoRA/QLoRA supervised fine-tuning of a base model of 8B
   parameters or fewer, with TRL or Unsloth. Pretraining is out of scope until there's
   dedicated hardware for it.
2. **Keep Dagster as the orchestrator.** Run it locally with `dagster dev` first, and
   deploy it to `mlops` once a run succeeds end to end.
3. **Launch GPU steps through SkyPilot.** The Dagster training step hands a job spec to
   SkyPilot, which runs it on the rented provider. When the second GPU arrives, the same
   spec targets the cluster through SkyPilot's Kubernetes support. Only the target changes.
4. **Exchange data through a Cloudflare R2 bucket.** Datasets go up and adapters,
   checkpoints, and eval reports come back through one `model-factory` bucket. Each run
   gets short-lived credentials scoped to its own prefix. SeaweedFS mirrors released
   artifacts. Nothing on the LAN becomes publicly reachable.
5. **Releases are LoRA adapters on the served base model.** A promoted adapter is copied
   to SeaweedFS, loaded by the existing vLLM under a new model name, and routed through
   `ai-gateway`, so it appears in OpenWebUI's model picker and as a kagent ModelConfig.
   The `vllm-selfhosted` base alias stays stable.
6. **Park the Go operator.** The `ai.teaglebuilt.io` CRDs and controllers stay in the
   repo but aren't deployed. Dagster owns run state. The operator comes back later as a
   declarative layer that launches Dagster runs and mirrors status, never as a second
   state machine (ADR 0001).

## Run guardrails

- Every rented run sets autostop and a dollar cap. Prefer spot instances.
- Datasets are scrubbed for secrets and PII before upload to R2.
- Only allowed data sources are uploaded: public permissively licensed data and code you
  wrote. Factory trajectories, OpenWebUI chats, and Claude Code traces are excluded until
  the provider-terms decision is made.
- Promotion requires a passed eval gate and a human approval.

## Consequences

- Training no longer competes with serving for the local GPU.
- Training data leaves the homelab, so what's allowed in a dataset becomes a hard gate.
- Adapters must be trained on the exact base model vLLM serves. Choosing a new base means
  retraining every adapter.
- Two new dependencies: SkyPilot and R2. Both are replaceable behind the training-backend
  protocol (ADR 0003).

## To verify before implementation

- SkyPilot supports the chosen rental provider, and its Kubernetes target works with the
  homelab's Talos clusters.
- vLLM can serve LoRA adapters on the chosen base, including on an AWQ-quantized base if
  the "AWQ 7–8B" plan in the homelab vLLM deployment goes ahead.
- vLLM runtime adapter loading, so promotion doesn't require a pod restart.

## Also fix

- The project specs use `model-factory.teaglebuilt.io/v1alpha1 kind: Project`, while the
  operator serves `ai.teaglebuilt.io/v1alpha1 kind: ModelProject`. Pick one.
- `projects/world-building/project.yaml` is named `solaris`. Rename the directory or the
  project.
- Rename `projects/*/expirements` to `experiments`.
- Fill in the empty experiment, model, and eval specs for `typesafe-ai` before the first run.

## Supersedes

Narrows ADR 0001 (training steps run off-cluster until the second GPU arrives) and ADR
0003 (no pretraining in v0).
