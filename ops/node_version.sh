#!/bin/sh
# Версия Node проекта (T14): единственная запись — строка FROM node:N-alpine в ops/Dockerfile.web.
# CI ставит эту версию; разработчик ставит её у себя. Пустой ответ — ошибка.
version=$(sed -n 's/^FROM node:\([0-9][0-9]*\)-alpine.*/\1/p' "$(dirname "$0")/Dockerfile.web")
if [ -z "$version" ]; then
  echo "node_version: нет строки FROM node:N-alpine в ops/Dockerfile.web" >&2
  exit 1
fi
echo "$version"
