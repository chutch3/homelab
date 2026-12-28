#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
STACKS_DIR="${REPO_ROOT}/stacks/apps"
OUTPUT_DIR="${REPO_ROOT}/docs/services"
INFRA_STACKS=("${REPO_ROOT}/stacks/reverse-proxy" "${REPO_ROOT}/stacks/monitoring" "${REPO_ROOT}/stacks/dns")

mkdir -p "${OUTPUT_DIR}"

# dockumentor parses the compose file and draws the diagrams; the page layout is ours.
render() {
    uv run --quiet --frozen --project "${REPO_ROOT}" python "${REPO_ROOT}/tools/dev/render_stack_doc.py" "$1" "$2"
}


count=0

for compose in "${STACKS_DIR}"/*/docker-compose.yml; do
    stack_name="$(basename "$(dirname "${compose}")")"
    output_file="${OUTPUT_DIR}/${stack_name}.md"
    render "${compose}" "${output_file}"
    count=$((count + 1))
done

for infra_dir in "${INFRA_STACKS[@]}"; do
    compose="${infra_dir}/docker-compose.yml"
    if [[ -f "${compose}" ]]; then
        stack_name="$(basename "${infra_dir}")"
        output_file="${OUTPUT_DIR}/${stack_name}.md"
        render "${compose}" "${output_file}"
        count=$((count + 1))
    fi
done

echo "✅ Generated docs for ${count} stacks in ${OUTPUT_DIR}"
