#!/bin/bash
# Copyright 2022-2026 The Ramble Authors
#
# Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
# https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
# <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
# option. This file may not be copied, modified, or distributed
# except according to those terms.

# Shared unit-test runner for Cloud Build triggers (ramble-pr-unit-tests.yaml
# and ramble-codecov-unit-tests.yaml).

. /workspace/share/ramble/cloud-build/setup-ci-env.sh

if [ -n "$PUSH_CODECOV" ]; then
  export UNIT_TEST_COVERAGE=true
fi

LONG=true /workspace/share/ramble/qa/run-unit-tests
unit_err=$?

coverage_err=0
if [ "$UNIT_TEST_COVERAGE" = "true" ]; then
  coverage report -m --fail-under=77
  coverage_err=$?
fi

error=0
if [ "$unit_err" -gt 0 ]; then
  echo "Unit error = $unit_err"
  echo " ***** Unit tests failed"
  error=1
fi

if [ "$coverage_err" -gt 0 ]; then
  python3 -c 'import sys; exit(0 if sys.version_info >= (3, 9) else 1)'
  py_version_check_err=$?
  if [ "$py_version_check_err" -eq 0 ]; then
    if [ "$coverage_err" -eq 2 ]; then
      echo "Code coverage dropped below the minimum level."
      echo " ***** Coverage decreased"
    else
      echo "Code coverage report generation failed."
      echo " ***** Coverage report generic error"
    fi

    error=1
  else
    echo "Skipping coverage check for python version < 3.9, as the coverage number is not accurate"
  fi
fi

exit "$error"
