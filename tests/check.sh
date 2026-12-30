#!/usr/bin/env bash
# 在临时目录安装锁定的 provider，所有 Terraform 测试均使用模拟服务。
set -euo pipefail
cd "$(dirname "$0")/.."
export CHECKPOINT_DISABLE=1 PYTHONDONTWRITEBYTECODE=1
bash tests/offline.sh
python3 -B tests/delivery_test.py
python3 -B tests/link.py
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
cp infrastructure/*.tf infrastructure/.terraform.lock.hcl "$scratch/"
cp -R infrastructure/tests "$scratch/"
cd "$scratch"
terraform fmt -check -recursive
terraform init -input=false -backend=false -lockfile=readonly
terraform validate
terraform test
