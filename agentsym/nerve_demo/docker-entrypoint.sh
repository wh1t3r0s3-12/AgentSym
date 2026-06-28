#!/bin/sh
set -eu

cd /nerve

rm -f /root/.nerve/nerve.pid
mkdir -p /root/.nerve /root/nerve-workspace

nerve init --if-needed --non-interactive
exec nerve start -f
