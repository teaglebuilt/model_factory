# Heretic runner. Build context is the repo root:
#   docker build -f containers/heretic.Dockerfile .
# The recipe is baked in, so homelab only pins an image tag.
FROM python:3.12-slim

ARG HERETIC_VERSION=2.1.0
ARG TORCH_INDEX=https://download.pytorch.org/whl/cu130

ENV PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1 \
    HERETIC_CONFIG_FILE=/etc/heretic/config.toml \
    HF_HUB_DISABLE_TELEMETRY=1

# torch first and from the CUDA index: heretic-llm depends on torch unpinned, so a
# plain resolve would take the default PyPI wheel. These wheels vendor their own CUDA
# runtime; the driver arrives via runtimeClassName: nvidia.
RUN pip install --index-url "${TORCH_INDEX}" torch torchvision

# Everything else comes from heretic-llm's own pins, transformers[kernels]~=5.18 and
# bitsandbytes~=0.50 included. Do not add them here; a looser spec fights those pins.
RUN pip install "heretic-llm==${HERETIC_VERSION}"

COPY catalog/modifiers/heretic/config.qwen35-4b.toml /etc/heretic/config.toml

# Fail the build if the pinned tool and the recipe's declared version drift apart,
# and if torch lost its CUDA build during dependency resolution.
RUN installed="$(python -c 'import importlib.metadata as m; print(m.version("heretic-llm"))')" \
    && [ "${installed}" = "${HERETIC_VERSION}" ] \
    || { echo "heretic-llm ${installed} != pinned ${HERETIC_VERSION}" >&2; exit 1; }
RUN python -c "import torch, sys; v=torch.version.cuda; print('torch', torch.__version__, 'cuda', v); sys.exit(0 if v else 1)"

RUN useradd --create-home --uid 65532 heretic
USER 65532
WORKDIR /home/heretic

ENTRYPOINT ["heretic"]
